# ADR-0003: Variants as versioned JSON patches on a base recipe

- **Status:** accepted
- **Date:** 2026-12-13

## Context

A variant (vegan sponge, chocolate sponge) is a named change to a base recipe (#27). It must follow
later edits to its base, so it cannot be a copy. Search and the cooking view read the *resolved*
recipe, so the stored form only has to be exact and stable, not queryable. Exports and backups
carry variants, and an export from an older version must still import (CLAUDE.md rule 6), so the
stored form is a compatibility contract that is hard to change once real variants exist.

## Decision

- A variant row (migration 0005) holds its base recipe, a name (unique per base by name key), a
  status (`ok` / `needs_review`), a `format_version` and `operations`: a JSON array.
- **A variant patches a base only, never another variant (#12).** It stores `base_recipe_id`. A
  later, nullable `base_variant_id` (exclusive with it) could allow chaining without changing any
  operation.
- `operations` is applied in order. Each item is an object whose `op` names its kind, and every
  target is a **stable id** (never a position), so reordering the base does not break a patch.
  Format v1 has these operations:

  | op | fields | effect |
  | --- | --- | --- |
  | `replace_line` | `line_id`, `line` | the line's fields are replaced whole; it keeps its id and position |
  | `add_line` | `line` (with the `id` the app minted), `after_line_id` (null = first) | |
  | `remove_line` | `line_id` | step inputs pointing at it are dropped |
  | `rescale_line` | `line_id`, `factor` (> 0) | quantity × factor; a range scales at both ends, as scaling does |
  | `switch_sub_variant` | `line_id`, `variant_id` (null = the sub-recipe itself) | sub-recipe lines only; the variant must be one of that sub-recipe's |
  | `replace_step` | `step_id`, `step` | the step's fields are replaced whole; it keeps its id and position |
  | `add_step` | `step` (with its minted `id`), `after_step_id` (null = first) | |
  | `remove_step` | `step_id` | later steps' inputs from it are dropped |
  | `add_tag` / `remove_tag` | `tag_id` | a manual tag; adding one the base has, or removing one it lacks, changes nothing |
  | `set_meta` | at least one of `work_time_s`, `total_time_s`, `complexity`, `photo` (null clears) | `photo` overrides the recipe photo; step photos go with their step |

  A `line` holds the fields a person enters (`group_label`, `quantity_text`, `quantity`, `unit`,
  `item_size`, `ingredient_id` or `sub_recipe_id`, `sub_recipe_variant_id`, `optional`,
  `prep_note`). Derived values (grams, ingredient name, sub-recipe yield) are left out and worked
  out at resolution, as for the base's own lines. A `step` holds `text`, `duration_s`,
  `temperature` with `temperature_unit`, and `input_line_ids` / `input_step_ids`.
- **Validation is strict.** A pydantic discriminated union per format version, in
  `recipeasy.domain.patch`. An unknown op or field, or a value of the wrong JSON type (`true` for a
  quantity, `"2"` for a factor), is refused, never ignored or coerced: an ignored field could be a
  misspelt target. Only the fields an operation was given are stored, so an explicit null (clear the
  photo, use the sub-recipe itself) stays distinct from "not given".
- **Upgrades.** Code writes `FORMAT_VERSION`. A stored patch of an older version is upgraded on
  read by pure functions, one per version step (`UPGRADES[n]` takes version *n* to *n + 1*), each
  with its own tests. A version newer than the code knows is refused. Exports will carry the version.
- **Applying** (`patch.apply`) is pure: no database access. An operation whose target is gone (the
  base no longer has the line or step, an added step's input is missing or not earlier, the tag or
  variant was deleted) is not applied. It is reported, so the variant can be marked `needs_review`
  (#29); the rest of the patch still applies.
- `patch.py` is the one domain module allowed to import pydantic. It does no I/O, and the format's
  validator belongs with the format. The other domain modules stay free of it, as the import guard
  test checks.

## Alternatives considered

- **Copy the recipe.** Simple to resolve, but a fix to the base (a typo, a better bake time) never
  reaches its variants, and "what makes this vegan" is lost among identical lines.
- **JSON Patch (RFC 6902).** A standard format, but it addresses by array position (`/lines/3`),
  which every reorder of the base breaks, and it cannot express "rescale" or "the variant must be one
  of this sub-recipe's".
- **Operations as rows** (a `variant_operation` table with typed columns). Queryable, and ids could
  have foreign keys. But each op kind has different fields, so the table is mostly nulls or splits
  into one table per op; ordering adds a position to maintain; and an export would need the same JSON
  form anyway. Nothing needs to query inside a patch: search reads the resolved recipe.
- **Variants of variants now (#12).** More reuse, but resolution would need cycle checks and
  stale-ness would cascade through chains. The format leaves room to add it.

## Consequences

The ids inside `operations` have no foreign keys, so a base edit can leave a patch pointing at
nothing. That is detected and surfaced as `needs_review` (#29), never silently dropped. The meaning
of a v1 operation is frozen: changing it, or adding a field, is a new format version with an upgrade
function. A base with variants cannot be deleted (409, naming them), nor a variant a recipe line
uses. A line's variant must belong to the line's sub-recipe. `ADD COLUMN` cannot add a composite
foreign key, so triggers in 0005 enforce this, and the repository checks it first to name the field.
