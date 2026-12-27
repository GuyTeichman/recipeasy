# Variants and composition

A variant is resolved by applying its patch to the base, then resolving each sub-recipe line with the variant that line names.

**Resolution**

1. Load the base recipe's lines and steps.
2. Apply the variant's patch operations in order.
3. For each sub-recipe line, resolve that recipe (and its chosen variant) the same way.
4. Compute derived tags, times, and searchable text from the result.
5. Save the result as a resolved recipe row.

**Rules**

- A sub-recipe line points at a recipe and optionally one of its variants, e.g. "2× pound cake (chocolate)".
- Wherever such a line is shown (the recipe page, a variant's page, the flow chart, a step's portion, the shopping list's "in …" and "Check" notes, an import's review) it names that variant after the recipe, "Ganache (Vegan ganache)" (#343), and on the page and the chart its link opens the variant. A page using a variant whose patch cannot be read is refused with that reason: it never falls back to the plain recipe. A variant a recipe's line uses cannot be deleted; an import's draft is not such a use, so one deleted meanwhile leaves the draft's line on the recipe itself, unsure and unchecked: the review asks about it, and nothing is saved until it is answered.
- The recipe page has one line for its variants, "Original · 3 variants", which opens into a list to switch between them. Each row says what it can truthfully: the diet and allergen tags that read *yes* for it and *no* for the base, the reverse as a fact ("contains tree nuts", "not vegetarian"), and how many changes it makes, the editor's own count (`derived_tags` and `change_count` in the variant list).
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

**Stale patches**

- If a base edit removes a line or step that a patch targets, the variant is marked "needs review".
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
- A variant whose patch this Recipeasy cannot read (a newer format version) is listed as unreadable;
  reading or editing it is refused, so it is never overwritten. It can be deleted even while other
  variants switch to it (they then need review), but not while a recipe line uses it.
- A variant in that state stays visible. Derived diet and allergen tags read the whole resolved tree,
  so they are hidden for any recipe or variant whose tree has a stale operation anywhere: its own
  patch, a sub-recipe variant it switches to, or one a line names
  (`ResolvedTree.derived_tags_hidden`, which whatever shows or indexes derived tags must check).

## From the glossary

The detail below moved here word for word from the [glossary](../../CONTEXT.md) (#373), which keeps a short definition of each term and links to its part here.

### Recipe

*Glossary: [Recipe](../../CONTEXT.md#recipe)*

Also called the *base*, or **base recipe**, when it has variants: the term for code, the API and docs.

### Variant

*Glossary: [Variant](../../CONTEXT.md#variant)*

Its name is unique among its base's variants. It may own a photo of the finished dish, outside its patch; without one it shows its base's, marked as such (#176). It may also have a **source** of its own, outside its patch too: who or where the variant comes from, credited beside its base's source (`Variant by: X · based on <base> (source: Y)`, #286). It goes by its own name: its page and the recipe list show that alone, with "Variant of" its base below (#283). A base that has variants cannot be deleted until they are, nor a variant a sub-recipe line or another variant's patch still uses, nor a recipe or ingredient a patch's line uses.

### Resolution

*Glossary: [Resolution](../../CONTEXT.md#resolution)*

Lines the patch adds or replaces get their derived values (grams, ingredient name) worked out as saving does. Follows the same cycle, depth and size limits as scaling.

### Resolved recipe

*Glossary: [Resolved recipe](../../CONTEXT.md#resolved-recipe)*

Rebuilt on change, in the same transaction as the save. Its times are the recipe's own, never summed from sub-recipes. One that cannot be resolved (an unreadable variant, a tree too deep) keeps its names only, derived tags hidden.

### Needs review

*Glossary: [Needs review](../../CONTEXT.md#needs-review)*

Set by the save that breaks the patch (a base edit, an ingredient weight change), cleared by a save after which it applies cleanly. Saving a variant refuses only operations it would newly break, so one that needs review can still be renamed or fixed bit by bit. Derived tags are hidden for every recipe whose resolved tree includes it, until it's fixed.

### Unreadable variant

*Glossary: [Unreadable variant](../../CONTEXT.md#unreadable-variant)*

It can still be deleted while other variants switch to it (they then need review), though not while a recipe line uses it. A base edit marks it needs review.
