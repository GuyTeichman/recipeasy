# Variants and composition

<a id="recipe"></a>A recipe that has variants is also called the *base*, or **base recipe**: the term for code, the API
and docs. A variant is resolved by applying its patch to the base, then resolving each sub-recipe line with the variant
that line names.

<a id="resolution"></a>**Resolution**

1. Load the base recipe's lines and steps.
2. Apply the variant's patch operations in order. Lines the patch adds or replaces get their derived values (grams,
   ingredient name) worked out as saving does.
3. For each sub-recipe line, resolve that recipe (and its chosen variant) the same way, within the same cycle, depth and
   size limits as scaling.
4. Compute derived tags, times, and searchable text from the result.
5. <a id="resolved-recipe"></a>Save the result as a resolved recipe row, in the same transaction as the save that
   changed it. Its times are the recipe's own, never summed from sub-recipes. One that cannot be resolved (an unreadable
   variant, a tree too deep) keeps its names only, derived tags hidden.

**Rules**

- <a id="variant"></a>A variant's name is unique among its base's variants, and it goes by it: its page and the recipe
  list show that alone, with "Variant of" its base below (#283). Its own photo of the finished dish (#176) and its own
  source (#286) are outside its patch ([Data model](03-data-model.md)).
- A sub-recipe line points at a recipe and optionally one of its variants, e.g. "2× pound cake (chocolate)".
- Wherever such a line is shown (the recipe page, a variant's page, the flow chart, a step's portion, the shopping
  list's "in …" and "Check" notes, an import's review) it names that variant after the recipe, "Ganache (Vegan ganache)"
  (#343), and on the page and the chart its link opens the variant. A page using a variant whose patch cannot be read is
  refused with that reason: it never falls back to the plain recipe. A variant a recipe's line uses cannot be deleted;
  an import's draft is not such a use, so one deleted meanwhile leaves the draft's line on the recipe itself, unsure and
  unchecked: the review asks about it, and nothing is saved until it is answered.
- The recipe page has one line for its variants, "Original · 3 variants", which opens into a list to switch between
  them. Each row says what it can truthfully: the diet and allergen tags that read *yes* for it and *no* for the base,
  the reverse as a fact ("contains tree nuts", "not vegetarian"), and how many changes it makes, the editor's own count
  (`derived_tags` and `change_count` in the variant list).
- A variant of the parent can switch sub-variants, so a vegan layer cake is the vegan sponge plus the vegan buttercream.
- Saving is refused if it would make a recipe contain itself, directly or through sub-recipes.
- Only named variants are resolved and indexed, not every possible combination.
- Variants patch a base only, not another variant, to keep resolution simple (decided in #12). A variant
  stores its base recipe's id; a later, nullable base-variant id could allow chaining without changing
  the patch operations.
- A line that names a sub-recipe's variant must name a variant of that sub-recipe.
- Deleting a base that has variants is refused, naming them, as is deleting a variant a recipe line
  uses, or a recipe or ingredient a variant's patch uses; delete or switch those first. Nothing is
  deleted along with it.
- A recipe is deleted from its edit page (#340): owners only, off while offline and while it would be
  refused, with the server's reason. The question names what goes with it, as `GET /api/recipes/{id}/deletion`
  counts it from the same lookup the delete uses: its photo, its step photos, and every import that recorded it
  (its own, and those of variants it once had), with their stored originals unless another import shares them. A
  recipe saved elsewhere since the page opened is not asked about: the page says so and shows it as it is now (an
  edit not saved is compared with it, as a refused save is). The delete sends the answer's `fingerprint`, a hash
  of the recipe's revision and of exactly the photos, imports and originals listed, those that stay included, so
  if any of them changed since, nothing is deleted (`deletion_changed`). When no answer to the delete comes, the
  page asks the server whether the recipe is still there before saying how it ended. A cook who has gone to
  another page is not asked and not moved: a delete already sent says there how it ended, each one on a line of its own
  at the top of the screen, however far the page is scrolled, until it is dismissed or yet another page is opened
  (#457). A local draft of it on the device stays.
- A line a patch adds or replaces obeys the same rules as a recipe's own lines, and cannot make the
  variant contain its own base. Saving is also refused if a recipe would contain itself through a variant
  a line chooses (what its patch adds or switches to).
- Rescaling a line in a patch works like scaling: a range ("2–3 eggs") scales at both ends.
- <a id="variant-details"></a>**A variant's own details** (patch format v2, #287, [ADR-0007](../adr/0007-patch-format-v2.md)).
  Its `set_meta` may set its own description, notes and tin size, each replacing the base's whole text, or clear the
  base's with null; one it leaves out is the base's. A detail it sets is a copy, by the cook's choice: it no longer
  follows the base's later edits. Its page, its resolved recipe and search read them (a word only in the variant's
  notes finds the variant, not the base). They have the recipe's caps, as a save rule, leaving alone a text the base
  or the stored patch already has. A save stores the patch in the lowest format version that holds it, so a variant
  using none of these is still format 1, readable by a Recipeasy from before v2. The variant editor and an import's
  variant proposal do not set them yet (*Decided, not built yet*).
- <a id="variant-yields"></a>**A variant's own yields** (v2 too). Its `set_meta` may set its main yield as a group
  (`yield_quantity`, `yield_unit` and `yield_label` given together: a quantity and unit, or a label, or all null) and
  then must give `extra_yields` as well (`[]` for none), so a new batch never keeps extra yields that described the
  base's (#257); extra yields may be given alone, keeping the base's main yield. On save the variant as resolved, its
  yields with its measured weight, obeys the recipe's yield rules (extra yields need a main yield, none in a
  multiple's word, each in its own measure, none by weight beside a measured weight), the error at the operation that
  sets the field; the unit and label have the recipe's caps. Every amount of the variant is taken against those
  yields: a line choosing it, a patch switching a line to it, its page scaled to a target yield, a shopping list
  ([Units and scaling](04-units-and-scaling.md)). Changing them is refused while it would strand such a line or change
  what it takes, naming it; a base edit that would break them is refused, naming the variant. A multiple's typed word
  ("1 batch", stored as unit "x") is read against the yields it meets when it is read: a recipe's line is settled when
  saved, against the variant it chooses then; a patch's line, or a stored line a patch switches, is read again at
  each resolution against the variant it ends up taking, by its word only where that variant sets its own yield unit.
  A variant's yield edit, or a retyped line, that would change such a reading is refused, naming the patch
  ([ADR-0007](../adr/0007-patch-format-v2.md), *Reading a typed multiple*).
- <a id="base-changed"></a>**The base's version changed since** (v2 too, #287 Q4). An own detail does not follow the
  base, but the cook is told when the base's value moves on. Each `set_meta` records in `base_was`, for each own
  detail it sets (description, notes, tin size, `main_yield` for the yield group, `extra_yields`), what the base said
  at that moment, as content, not a hash, so the warning can show both. The server writes it on every save and ignores
  one a client sends (dropped unread, never refused): a new detail records the base's value now; one already recorded
  keeps its record whether sent back unchanged or changed, so neither an unrelated save nor rewording one's own value
  silences the warning; a detail given back to the base drops its entry. Only
  the last `set_meta` setting a detail holds it, as only its value counts. The variant's view lists, worked out on
  read, each own detail whose base value differs from what was recorded (`base_changes`: the field, what the base said
  then and says now); nothing changes by itself. *Keep mine* (`POST …/variants/{id}/keep-own` with the details)
  records the base's value now, so the warning goes; *use the original's* is a save without the variant's own value.
  A detail stored with no record (test data from before it was recorded) never warns, and gets one only when it is
  changed or kept: a "was" is never invented. The record travels in the patch, so an export carries it as stored.
  The variant's page shows them in one banner under its title ("<Base> changed 2 details you set for this
  variant"), each detail opening to compare the variant's own value with the base's then and now, with *Keep mine*
  and *Use the original's*. The view sends each value as the page would show it, unscaled (`own_shown`, `then_shown`,
  `now_shown`: a yield rounded as the page rounds it, "1.5 l" for 1500 ml), and the banner says so on a scaled page.
  *Use the original's* saves the stored patch with that detail taken out and nothing else changed;
  the main and extra yields go back together while the variant sets its own main yield, since that needs its own
  extra yields.

**Stale patches**

- <a id="needs-review"></a>If a base edit removes a line or step that a patch targets, the variant is marked "needs
  review".
  Applying a patch skips any operation whose target is gone (a line, step, tag or sub-recipe variant,
  or an ingredient or sub-recipe a patched line names) and reports it; the rest of the patch still
  applies. Resolution reports stale operations per variant across the whole tree, sub-recipe variants
  included.
- The status is recorded in the same transaction as the save that can change it: a base edit
  re-checks that base's variants (marking, too, one whose patch cannot be read, rather than refusing
  the edit), an ingredient's weight change re-checks the variants that read it (a rescale can
  overflow), and saving a variant works its status out from its patch, so fixing the broken
  operations clears it. Deleting a variant another variant's patch switches to is refused instead.
  Only the status is stored; which operations broke (index, op, reason) is recomputed from the patch
  and base on read, so it cannot drift from them. Each variant's own patch decides its status; a
  sub-recipe variant it switches to has its own.
- Saving a variant through the API refuses an operation it would *newly* break: one whose target the
  base does not have now, or a `remove_tag` that could change nothing (a misspelt target must not
  become a silent no-op). Operations already broken in the stored version are kept, so a variant that
  needs review can be renamed, fixed one operation at a time, or sent back unchanged.
- <a id="unreadable-variant"></a>A variant whose patch this Recipeasy cannot read (a newer format version) is listed as
  unreadable;
  reading or editing it is refused, so it is never overwritten. It can be deleted even while other
  variants switch to it (they then need review), but not while a recipe line uses it.
- A variant in that state stays visible. Derived diet and allergen tags read the whole resolved tree,
  so they are hidden for any recipe or variant whose tree has a stale operation anywhere: its own
  patch, a sub-recipe variant it switches to, or one a line names
  (`ResolvedTree.derived_tags_hidden`, which whatever shows or indexes derived tags must check).
