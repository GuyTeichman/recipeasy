# ADR-0007: Patch format v2: a variant's own details and yields

- **Status:** accepted (texts, yields and the "changed since" record built; the editor, the import proposal and the
  page's warning to come)
- **Date:** 2026-12-28 (planned and decided on #287; the texts built in its first PR, the yields in its second)

## Context

Format v1's `set_meta` overrides only the times, the complexity, the servings and the measured weight
([ADR-0003](0003-variant-patch-format.md)). A variant always shows its base's description, notes, main yield, extra
yields and tin size, and nothing can say otherwise. An invented example: the base **Vanilla sponge** makes "2 layers"
in a "20 cm round" tin, with an extra yield "18 cupcakes (muffin tin)" and the note "Cool in the tin for 10 minutes."
Its variant **Vanilla cupcakes** bakes the same batter as 24 cupcakes for 18 minutes. Its page still says "Makes 2
layers (20 cm round)", its notes still say to cool in the round tin, and a recipe line asking for "12 cupcakes" of the
variant takes 12/18 of a batch, not the 12/24 it really is.

v1 is released, so a new field is a new version (ADR-0003, "v1 grew once before release").

## Decision

**Only `set_meta` changes.** Every other operation, and every v1 `set_meta`, means exactly what it did. Each new field
is "given" or "not given", as v1's are: an explicit null clears the base's value, a field left out keeps it.

| field(s) | rule |
| --- | --- |
| `description`, `notes` | a string, not blank, or null. Replaces the base's whole text. |
| `tin_size` | a string, not blank, or null. |
| `yield_quantity`, `yield_unit`, `yield_label` | **a group**: all three given together, as the servings pair is. A quantity and a unit with the label null, or a label with the other two null, or all three null to clear. |
| `extra_yields` | a list of `{quantity, unit, note?, tin?}` (strict, at most 5), `[]` for none. Replaces the base's list whole. **Given whenever the main yield group is**: a new main yield never silently keeps extra yields that described the base's batch (#257). May be given alone, keeping the base's main yield. |

```json
{"op": "set_meta", "yield_quantity": 24, "yield_unit": "cupcakes", "yield_label": null,
 "extra_yields": [], "tin_size": "muffin tin", "notes": "Bake 18 minutes; cool on a rack."}
```

The format refuses a yield group with only some of its keys, a quantity without a unit, a label beside a quantity, a
yield group without `extra_yields`, a blank text, and an unknown key in an extra yield. **Lengths are save rules, not
format rules**: the recipe's caps (#365: the description 5,000 characters, the notes 10,000, the tin size and a yield's
unit and label 200) are checked on save by `recipe_checks.check_patch_texts`, which leaves alone a text the base has or
the stored patch already has, as for step text. So a later cap never makes a stored patch unreadable. The recipe's
other yield rules (extra yields need a main yield, no multiple's word, each in its own measure, none by weight beside a
measured weight) are checked on save against the variant **as resolved**, its yields with its measured weight, with
`domain.recipe`'s own functions, errors at `operations.<i>.<field>`.

No new references: every new field is text or a number, and units are free text, not ids, so `patch.REFERENCES` and
its coverage test are unchanged.

**Versions.**

- `FORMAT_VERSION = 2`. `UPGRADES[1]` (v1 to v2) returns the operations unchanged, and refuses a v1 `set_meta` that
  carries a v2-only key: v1 never had it, so the data is damaged, and refusing keeps the version number meaningful.
  Read leniently (`parse_leniently`, for references), only that operation is unread.
- **A save writes the lowest version that holds its patch** (author's decision Q1): 1 unless an operation uses a v2
  field (`patch.version_needed`). The stored JSON is the same for both, so a library whose variants use nothing new
  stays readable by a Recipeasy from before v2: an export restored onto an older install, or a rollback. Every writer
  does this: a variant's save, a tag merge or delete rewriting a patch, and an export's import of a readable patch.
- **No migration rewrites stored patches** (Q2). v2 is a superset; a v1 patch is upgraded on read, as ADR-0003 says,
  and nothing about it changes meaning. No schema change either: `variant.format_version` already exists.
- **Exports**: the export document format stays 1. Each variant already carries its patch's own `format_version` and
  raw `operations`, and an import upgrades a readable patch as a save does, so `UPGRADES[1]` *is* the upgrade step an
  older export goes through. An export with a v2 patch imported into a Recipeasy from before v2 keeps the patch as
  stored and lists its variant as unreadable, never dropped (the existing rule for a newer patch).
- **A frozen fixture** (Q5): `backend/tests/fixtures/export/v1-patch-v2.zip`, export format 1 holding a v2 variant and
  a v1 one from an invented library, so any later patch format must keep importing v2 patches.
- **v2 may grow in place only until the first release that contains it**, as v1 did. The texts and the yields are
  built in separate PRs (#287) that must ship in the same release; anything else v2 should hold (see the warning
  below) must land before that release too, or wait for v3.
- **One exception, by the author's decision (2026-12-29):** v2 was first released in 0.10.0 without `base_was`, which
  landed after it and ships in 0.10.1, still as v2 rather than v3, because the author is the app's only user. A 0.10.0
  install meeting a `set_meta` with `base_was` (an export from 0.10.1 restored onto it) cannot read it: the variant is
  kept as stored and listed as unreadable, and a lenient read (`parse_leniently`, for references) leaves only that
  operation unread. **From here on the rule stands without exception: a released format changes only by a new
  version.**

**Yields and amounts.** A variant's yields are what any line choosing it, or switched to it, is taken against, by the
existing order (multiple, measured-weight rule, main yield, extra yields), with the variant's measured weight as today.
Scaling a variant to a target yield offers its own yields. Changing a variant's yields is checked against those lines
as a recipe's yield change is; a base's yield change no longer concerns a line whose chosen variant sets its own.

**Reading a typed multiple** (#287 review). "1 batch" of a recipe making 1 cake is one whole recipe, stored as a
multiple (unit "x") with the text kept; of a recipe making 2 batches it is half, a share of the yield. Which one a line
means depends on the yield unit it is read against, and two rules say when that is:

- *A recipe's own line* is settled when saved: normalised against the yields of the variant it chooses then (or of
  the recipe), and stored as "x" or as the word. It reads the same ever after, whatever either recipe's yields become.
- *A patch's line* (one it adds or puts in place) and *a stored line a patch switches* carry no unit settled against
  the variant they end up taking: a switch has no body, and a body is normalised against the base's yield unit. They
  are read at each resolution: a multiple's word that the target variant's **own** yield unit names is a share of it;
  against a variant setting no yield unit of its own, the line reads as stored, so no v1 patch reads differently.

So the same text can mean a whole recipe on a recipe's line saved before a variant had its own "batches", and half on
a patch's line switched to that variant. That difference is never introduced silently. What a patch's line reads can
change in three ways, and each is refused, naming the patch, where the reading (a multiple or a share) would change:

- *The target variant's own yields change* (checked as a yield change that rereads a line is). The line is read before
  the edit against the variant's yields then, and whether it set its own yield unit, and after it against the new
  ones. So a variant taking the base's own yield as its own (same yields, but now its own unit), or dropping its own
  yield back to an identical base one, is refused where a switched "1 batch" would halve or double.
- *The recipe's own line that a patch switches is retyped* with its stored unit unchanged ("1 x" retyped "1 batch",
  both a multiple of a recipe making cakes): refused where the patch's variant reads the two differently, one a
  multiple and the other a share. A changed unit, or another sub-recipe, is a new amount, which the switching patch
  takes as it is.
- *The patch itself is saved*: its lines are checked against the variant they end up taking, as resolution reads
  them, so what it reads is what the cook saved.

The sub-recipe's own yield edit never changes the reading: a variant's own yield unit is not the base's, and "x"
against no own unit stays a multiple. The refusal for a variant's yield change says how to type the amount so that it
reads the same either way ("1 x", or a share such as "½ batch").

Normalising a patch's lines at save against the target instead was considered and not taken: it cannot cover a stored
line a patch switches (the switch carries no amount to normalise), so the reading at resolution, with the guard, is
the one rule that holds for both.

**A variant's own main yield and the base's extra yields** (Q3): the format requires `extra_yields` with the main
yield group, and the variant editor clears the inherited ones when the cook changes the main yield, with a note
("These described the original's batch") and Undo.

**A base edit that would break a variant's own yield rules** (the risk on the plan; the author's decision): refused,
naming the variant, as a yield change that strands a line is refused today. For example, the base gains a measured
weight while a variant has its own extra yield by weight.

**An import's draft read as a variant** (Q6): a "complete" draft (#320) with no notes or description, while the base
has them, keeps the base's. Nothing is inferred from absence, as for the existing metadata fields; a field the reader
marked unsure is not set either.

**When the base changes a detail the variant set for itself** (Q4, the author's decision): the variant page **warns**
that the base's version changed since. The variant keeps its own value, and nothing changes by itself. The change has
to be noticed, not just visible.

### Detecting "the base's version changed since" (Q4: decided, content)

Nothing stored before could tell it: the base row keeps only its current values and a revision number, with no
history, and the variant's `updated_at` moves with every save of the variant. So **`set_meta` gains an optional
`base_was`** (a v2 element, added in 0.10.1 just after v2's first release, the one exception above; the author
approved storing the base's **content**, not a hash, on #287):

```json
{"op": "set_meta", "notes": "Bake 18 minutes; cool on a rack.", "tin_size": "muffin tin",
 "base_was": {"notes": "Cool in the tin for 10 minutes.", "tin_size": "20 cm round"}}
```

- **Shape** (strict): an object keyed by the own details the *same* `set_meta` sets: `description`, `notes` and
  `tin_size` (a string, or null when the base had none), `main_yield` for the yield group (`{quantity, unit, label}`,
  all three keys, null where unused; never null itself) and `extra_yields` (a list of `{quantity, unit, note?, tin?}`,
  `[]` for none). A key for a detail the operation does not set, an empty object, a null, or `base_was` alone is
  refused. Its texts are copies of what the base held, so no blank rule or cap applies to them. `version_needed`
  treats it as a v2 field, and `UPGRADES[1]` refuses it in a v1 `set_meta` (named after the cook's own v2 field when
  there is one). It is no override: resolution, `meta_overrides` and the change counts (backend and web) skip it.
- **The server writes it on every save** (`patch.record_base_was`, from `create_variant` and `update_variant`, so the
  import of a draft as a variant too); **a value a client sends is dropped unread** at the API (`SetMetaIn`), not
  refused, so a client that sends back what it read (the variant editor carries every stored `set_meta` field it does
  not edit), even with a detail since taken out or a malformed record, still saves. The strict shape applies to the
  stored and the imported form. For each own detail, on the last `set_meta` setting it (whose value counts; earlier
  ones lose theirs):
  - already recorded in the stored patch: that record is kept, whether the variant's own value is sent back unchanged
    or **changed**. An unrelated save never silences the warning, and nor does rewording one's own value: the cook has
    not said they saw the base's change, which has to be noticed (the author's Q4 decision; settled in the review of #573);
  - new (no record yet) or, for a detail stored with none, changed (compared by value): the base's value now;
  - named by **keep mine** (`POST /api/recipes/{id}/variants/{vid}/keep-own` with `{"details": [...]}`, a save of the
    stored variant with those details refreshed): the base's value now; a detail the variant does not set is a 422;
  - no longer set by the patch: no entry.
- **Keep mine records the base's value when it is saved**, not the value the page showed the cook: a base edit between
  the two would be taken as seen. Accepted: one user, and a variant's PUT has no concurrency guard either.
- **No record is invented.** A v2 patch stored without `base_was` (none was released; test data or the frozen fixtures
  may hold one) never warns, and an unchanged send-back records nothing for it; a detail of it gets a record (the
  base's value at that moment) only when the cook changes or keeps it. The frozen fixtures stay as they are, and still import.
- **The warning is worked out on read** (`patch.base_changes`): the variant's view (`GET …/view`) lists in
  `base_changes` each own detail whose record differs from the base's value now, as `{field, base_then, base_now}`.
  Only the last setter's record counts, as its value does.
- **Exports**: the record travels inside the operations as stored, so the export document format is unchanged and an
  import keeps it as it was (not re-recorded), warning the same in the new library.
- **What is left**: the variant page's warning with *keep mine* and *use the original's* (the latter is an ordinary
  save without the variant's own value), built with the variant editor once the author picks a mockup.

Alternatives considered for Q4:

- *A hash of the base's value* instead of a copy: smaller, but the page could not show what the base said before and
  says now, so the cook could not choose. The copy costs at most the notes' cap (10,000 characters) per detail.
- *Refusing a client's `base_was`*: would break a client sending back what it read; ignoring it costs nothing.
- *A changed own value records the base's value now*: simpler, but rewording one's own notes would silence a pending
  warning without the cook ever seeing what the base changed.
- *Comparing the base's `updated_at` or revision with the variant's*: any base edit (a step's typo) would warn about
  the notes, which teaches the cook to ignore it.
- *A table beside the variant* (`variant_id`, field, base value): a schema change and a new export field for the same
  information the patch can hold.

## Alternatives considered

- **An `append_notes` operation**: rejected by #287, which asks for a variant's own notes to replace the base's.
- **A separate `set_yield` operation**: more operations and the same checks; a group inside `set_meta` follows the
  servings pair's precedent.
- **Scaling inherited extra yields by the ratio of the new main yield to the old**: guessing (#257). The ratio need
  not hold ("2 layers" to "24 cupcakes" says nothing about cups of frosting).
- **Always writing version 2**: simpler by one small function, but every saved variant would become unreadable to a
  Recipeasy from before v2, even one that uses nothing new.
- **Rewriting stored v1 patches in a migration**: risk and an older reader blocked, for no change in meaning.

## Consequences

A variant's own text and yields no longer follow later base edits: they are a copy, by the cook's choice, and (once
the page shows the warning) the cook is told when the base's version moves on. Reading a variant's yields must go through
the variant everywhere amounts are taken (`sub_recipe_amounts`, stored lines). The resolved rows are rebuilt once
(`resolved.BUILD_VERSION`), since a variant's search text now holds its own description and notes. The variant
editor and the import proposal keep these fields locked, or "not expressed", until their own PRs.
