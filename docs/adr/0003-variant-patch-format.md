# ADR-0003: Variants as versioned JSON patches on a base recipe

- **Status:** accepted
- **Date:** 2026-12-13

## Context

A variant (vegan sponge, chocolate sponge) is a named change to a base recipe (#27). It must follow
later edits to its base, so it cannot be a copy. Search and the cooking view read the *resolved*
recipe, so the stored form only has to be exact and stable, not queryable. Exports and backups
carry variants, and an export from an older version must still import (AGENTS.md rule 6), so the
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
  | `replace_line` | `line_id`, `line` | the line's fields are replaced whole; it keeps its id and position, and its sub-recipe variant while `sub_recipe_id` is unchanged (cleared otherwise). Steps' amounts of it are converted to its new unit; if one cannot be (no quantity, or grams to ml), the op is stale (`amount_not_convertible`) |
  | `add_line` | `line` (with the `id` the app minted), `after_line_id` (null = first) | a sub-recipe line starts on the sub-recipe itself |
  | `remove_line` | `line_id` | step inputs pointing at it are dropped, with their portions |
  | `rescale_line` | `line_id`, `factor` (0.001 to 1000) | quantity × factor; a range scales at both ends, as scaling does, and steps' amounts of the line scale with it (stale `out_of_range` if one would be 0 or infinite) |
  | `switch_sub_variant` | `line_id`, `variant_id` (null = the sub-recipe itself) | sub-recipe lines only; the variant must be one of that sub-recipe's |
  | `replace_step` | `step_id`, `step` | the step's fields are replaced whole; it keeps its id and position |
  | `add_step` | `step` (with its minted `id`), `after_step_id` (null = first) | |
  | `remove_step` | `step_id` | later steps' inputs from it are dropped, with their portions |
  | `add_tag` / `remove_tag` | `tag_id` | a manual tag; adding one the base has, or removing one it lacks, changes nothing |
  | `set_meta` | at least one of `work_time_s`, `total_time_s`, `complexity`, `servings_low` + `servings_high`, `measured_weight_g` (null clears) | servings are set as a pair, both given (`servings_high` null for one number, both null to clear), with high at least low, so a variant's range never mixes its own end with its base's; step photos go with their step |

  A `line` holds the fields a person enters (`group_label`, `quantity_text`, `quantity`, `unit`,
  `item_size`, `ingredient_id` or `sub_recipe_id`, `optional`, `prep_note`). Derived values (grams,
  ingredient name, sub-recipe yield) are left out and worked out at resolution, as for the base's own
  lines. So is a sub-recipe variant: a patch chooses one only with `switch_sub_variant`, which checks
  that the variant belongs to the line's sub-recipe. That gives one place to check it, not two.
- **v1 grew once before release.** `set_meta`'s servings and measured weight (#75) were added to
  v1 in place, not as v2: no variant had been released, so no stored v1 patch can mean anything
  else. Every earlier v1 operation parses and dumps unchanged. From the first release on, a new
  field is a new version, as below.
  *(Note, 2026-12-28: format v2 (#287) lets `set_meta` set a variant's own description, notes, tin size and
  yields; see [ADR-0007](0007-patch-format-v2.md). The table above stays the record of v1, which v2 holds unchanged:
  `UPGRADES[1]` passes every v1 operation through, and a save still writes version 1 for a patch that uses nothing
  new.)*
- **A variant photo is not a patch operation (#176).** Format v1 cannot override the recipe photo, and
  still can't. The approved plan had `set_meta.photo`, but a variant pointing at a path it does not own
  would see that file swept as an orphan, or deleted with the recipe photo it shadows. So a variant's
  own photo is a column of its row (`variant.photo`, beside `name`), a file it owns as a recipe owns
  `recipe.photo`, and the patch format stays v1. A path inside `operations` would cost more for nothing
  it could express: the start-up sweep and backups would have to read every patch to find the files to
  keep, an import would rewrite names inside patch JSON, a repeated operation would orphan a file, and
  it would need a v2 with an upgrade step. Without its own photo, a variant shows its base's. Since the
  column never touches `operations`, a variant whose patch a newer Recipeasy wrote can still set or
  remove its photo. A `step` holds `text`, `duration_s`,
  `temperature` with `temperature_unit`, `input_line_ids` / `input_step_ids`, and optionally `portions`.
- **Step input portions (#76).** `portions` maps one of the step's input ids to how much of it the step
  uses: `{"kind": "fraction", "value": 0.5}` (above 0, at most 1; the same share at any scale; no unit) or
  `{"kind": "amount", "value": 120, "unit": "g"}` (a line input only, since a step's output has no amount;
  `"unit": null` for a bare count). An amount names its unit so that no later change to the line, in the
  base or in the patch, can make 120 g read as 120 ml: when the patch is applied it is converted to the
  line's unit, and an amount that cannot be (a density would be needed, or the line has no quantity)
  makes its `add_step` / `replace_step` stale (`amount_not_convertible`). The same holds the other way: a
  `replace_line` that changes the unit of a line some step takes an amount of converts that amount, or is
  stale. A converted or rescaled amount that would be infinite or 0 makes its op stale too
  (`out_of_range`). So no portion of a resolved recipe fails validation; this is a claim about portions
  only (a `rescale_line` already leaves a line's typed text behind its quantity, by design). An input not in it uses the whole,
  or whatever is left. Each key must be one of the step's inputs. It was added to v1 in place, because v1 had not been released: a step stored
  without it (every patch written before #76) parses exactly as before and is stored back unchanged, so
  no upgrade function is needed. Portions that add up to more than the whole are allowed and flagged
  where the recipe is shown, as in a recipe's own steps.
- **Validation is strict.** A pydantic discriminated union per format version, in
  `recipeasy.domain.patch`. An unknown op or field, or a value of the wrong JSON type (`true` for a
  quantity, `"2"` for a factor), is refused, never ignored or coerced: an ignored field could be a
  misspelt target. Only the fields an operation was given are stored, so an explicit null (clear a
  time, use the sub-recipe itself) stays distinct from "not given".
- **Line bodies obey the line rules on save.** Every `add_line` and `replace_line` body passes the
  rules a recipe's own line does, with the same code (`recipe.validate_line`, then the recipe
  repository's database checks):
  - typed text agrees with the quantity, and a sub-recipe line takes one number, not a range;
  - a sub-recipe number's text names no other unit;
  - the ingredient or sub-recipe exists, and the sub-recipe's yield can take the amount;
  - the sub-recipe is not the variant's base and does not contain it.

  The cycle check on save, for a recipe line or a patch, walks variants too. A line that chooses a
  variant also contains what that variant's patch adds and switches to. A variant contains what its
  base does, its patch's sub-recipes and its switch targets. A `switch_sub_variant` to a variant that
  contains this variant or its base is refused.

  The body is stored normalised: a quantity left out is read from the text, and a multiple's unit is
  stored as `x`. Errors point at `operations.<i>.line.<field>`.
- **Upgrades.** Code writes `FORMAT_VERSION`. A stored patch of an older version is upgraded on
  read by pure functions, one per version step (`UPGRADES[n]` takes version *n* to *n + 1*), each
  with its own tests. A version newer than the code knows is refused. Exports will carry the version.
  *(Note, 2026-12-18: built in #49. Each exported variant carries its patch's `format_version` beside
  its `operations`, as stored; an import upgrades an older patch as a variant save does, and keeps a
  patch it cannot read as it was, marking its variant as needing review. See
  [`docs/export-format.md`](../export-format.md).)*
- **Applying** (`patch.apply`) is pure (no database access) and never raises. Some operations are
  not applied:
  - its target is gone: the base no longer has the line or step, or the tag or variant was deleted;
  - an added step's input is missing or not earlier;
  - a rescale would pass the largest float.

  Each such operation is reported with a reason, so the variant can be marked `needs_review` (#29).
  The rest of the patch still applies.
- `patch.py` may import pydantic, as may the domain's other stored formats: the export format
  (`export_format.py`) and the import draft (`draft.py`). Pydantic does no I/O, and a format's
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
function. Some deletes are refused (409, naming what still uses the thing):
- a base that has variants;
- a variant a recipe line uses, or another variant's patch switches to (#29: its switch would go
  stale with no save to mark that variant);
- a recipe or ingredient that a variant's line body uses. That use is found with `json_each` over
  `operations`, so a new format version that moves these fields must update that query too.
  *(Note, 2026-12-27: since #367 no query reads the fields of a patch. `patch.patch_refs` is the one place that says where a
  patch names an ingredient, sub-recipe, variant or tag (`patch.REFERENCES`); the delete refusals, the cycle check,
  the sub-recipe amount checks and the tag repository load the patches and ask it. A test sorts every id field of
  every operation into a reference or a place in the base, so a new operation or format version is caught there.
  A stored patch is read for its references one operation at a time (`patch.parse_leniently`): one this version
  cannot read hides nothing of the rest, and every id in it counts as a use for a delete and as an edge for the cycle
  check. A yield, extra yield or measured weight change of a recipe or variant one of its ids names is refused
  (UnreadableError, as a tag merge is): whether its amount still converts cannot be told.)*

A sub-recipe's yield change that strands a patch's amount line is refused too, naming the variant, and so
is removing the measured weight such a line's amount relies on. A
malformed element never fails these checks (see the note above). A line's variant must belong to the line's sub-recipe. `ADD COLUMN` cannot add a composite
foreign key, so triggers in 0005 enforce this, and the repository checks it first to name the field.
