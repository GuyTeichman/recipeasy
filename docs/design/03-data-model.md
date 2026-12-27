# Data model

Recipes are stored once as a base; variants are stored as patches; a separate resolved table holds what search and the cooking view actually read.

| Entity | Key fields | Notes |
| --- | --- | --- |
| Recipe | Title (at most 50 characters, counted as code points: an emoji of one is one, and a combining mark, such as Hebrew niqqud, counts too), aliases (#268), description, yield (quantity + unit or label), extra yields (#257), servings (a number or a range), measured weight (g), work time, total time, complexity (1–10), tin size (free text, "23 cm round"), region (`us`, `eu` or unknown, and whether inferred), photo, source, notes, revision | Yield is what makes composition and scaling work; the measured weight lets a recipe with a counted yield be used by weight. The tin size is flagged when the recipe is scaled, never converted. The yield is the *main yield*; up to 5 *extra yields* (their own table, `recipe_extra_yield`, in order) state the same batch in other terms, each a quantity and unit with an optional note and tin ("6 cups"; "30 cupcakes", to frost; "18 cupcakes", muffin tin). The revision counts writes to the recipe: an edit made away from the server is uploaded only if the recipe is still at the revision it started from (#106) |
| Ingredient line | Quantity and unit as entered, normalised quantity (g or ml), ingredient *or* sub-recipe (+ optional variant), optional flag, prep note, group label | Each line has a stable id so patches and steps can point at it |
| Ingredient | Name, aliases, optional plural name (#124), density (g/ml) and its source, weight per item (per size, for every region or for one, each with its source), default item size, measured as (weigh, pour or count, #169), leavening, category, diet and allergen flags | Shared across recipes; the basis for conversion, display and derived tags. The default item size is the size a count with none takes; a leavening line is flagged when its recipe is scaled. A plural or alias another ingredient has as its name, alias or plural is refused, so matching never finds two |
| Ingredient category | Name, parent | Small hierarchy, e.g. dairy > butter, nuts > walnut. Managed at `/categories-and-tags` (#174): a move under itself or a category inside it is refused, and a category still holding ingredients or subcategories is deleted only once they are moved to another category or to none, in the same transaction |
| Step | Action text, inputs (ingredient lines and/or earlier steps, each with an optional portion), duration, temperature, up to 6 photos (each with an optional caption) | Inputs are optional; a plain-text step is valid. A portion says how much of an input the step uses ("½" of the filling, "½ cup" of the milk); none means the whole (#76). Photos belong to the step: they survive edits and reordering, and go when the step goes |
| Variant | Base recipe, name (at most 50 characters), patch format version, list of patch operations, status (ok / needs review), photo, source (at most 2,048 characters) | Never a copy of the base; name unique per base. Its photo of the finished dish is a file it owns, outside the patch (#176); without one, it shows its base's, marked as such. Deleting the variant deletes the file. Its source (#286) is outside the patch too, see below |
| Tag | Name, kind (type, cuisine, occasion, other), parents (type tags only, #272) | Manual tags attach to a recipe; a variant can add or remove them. Type tags form a hierarchy (`tag_parent`, below). Diet and allergen tags are derived, never stored as tags. A tag can be renamed or change kind (its id stays), merged into another (every recipe and patch use moves onto the kept tag), or deleted (it comes off every recipe, and its add/remove operations leave every patch), each in one transaction that rebuilds the resolved rows (#174) |
| Resolved recipe | One row per base and per named variant: final ingredient list, derived tags, searchable text, times | Rebuilt on change; the only thing search reads. Derived data: never exported, rebuilt at start-up when built by another version, and by `recipeasy-rebuild` |
| Import job | Source (URL or file), original artefact, extracted draft, status | Keeps the original for side-by-side review |
| Setting | Key, value | One row per app-wide setting: the kitniyot custom, the kitchen region, the shelf layout (#285) and whether a model translates imports (#294). Exported. Per-device choices (display units) are not settings: they stay in the browser |

**Lengths of free text** (#365, `domain/limits.py`). Besides the title and a variant's name (50), aliases (200) and an amount's text (200), a recipe's free text has caps set far past any real recipe: a step and the description 5,000 characters, the notes 10,000, a prep note 500, the yield unit, yield label, tin size, a line's unit and a group's name 200, and the source (a recipe's or a variant's) 2,048, as long as a web address may be. Characters are counted as code points, the spaces around the text aside. They are checked on what a save from the app types or changes (the recipe form, the variant editor, the import review), and the refusal names the field and the cap ("at most 5,000 characters for a step, and this is 5,012: shorten it"), shown beside the field (a device draft, saved offline, is checked by the server when it is uploaded, and its refusal is shown the same way). Nothing is ever cut to fit: an import's draft keeps a longer text whole, for the cook to shorten in the review. A value stored before the caps (from an older export or backup, which import it whole) is kept while an edit leaves it as it is (the spaces around it aside, which the form trims), even if the line or step moves; once changed, it must be within its cap to save. A variant's patch obeys the same caps on the lines and steps it puts in, but for text its base or its stored version already has. They are not schema constraints, so no migration and no change to the export or patch format.

**The type tag hierarchy** (#272, migration 0029). Type tags form a DAG through `tag_parent` (child tag, parent tag), so a recipe tagged *Swiss meringue buttercream* is also under *Meringue buttercreams*, *Buttercreams*, *Frostings* and *Meringues*. The rules (`domain/tag_hierarchy.py`), checked on every save and import:
- Only type tags have parents or are parents; cuisine, occasion and other tags stay flat. A tag that keeps a link cannot change kind.
- No self-link, no parent twice, at most 3 parents, no cycle, and at most 4 tags along any path from a top tag down.
- Deleting a tag puts its children under its parents, keeping the ones they have; refused (409) if a child would pass 3 parents. No path grows and no cycle can form.
- Merging A into B moves A's parents onto B and A's children under B, dropping, and returning as `dropped_links`, any link that would be B under itself (A and B were linked), a duplicate, a cycle, or on a B that is not a type tag; refused (409) if the result would pass a cap.
- Renaming keeps the links (they are by id).
- Wherever a tag is typed, the form suggests the existing ones with the top tags each is under (#316). A name equal to a tag's by name key is that tag and takes its kind. Any other text is no tag until the cook presses "Create tag" under the box ("Use tag" when the list was not just read from the server, as whether it is new is then not known): saving with such text, or pressing "Done" in a draft or an import's review, is an error on the box, and neither a local draft nor an import's kept progress has it (#383). A tag created so is marked new, but only against a tag list just read from the server. The tags an import read from its source are already on the form as tags, marked the same; a variant's save creates only those asked for, so its review offers "Create tag" for each of them (#448).

`GET /api/tags` gives each tag's `parents`, so one call holds the whole graph; `PUT /api/tags/{id}` sets them (left out, they are kept), with a 422 at `parents` (and the index) naming the rule a value breaks.

**Its screen** is `/categories-and-tags` (#317, reworked in #499): two tabs at their own addresses, Recipe tags (`/categories-and-tags`) and Ingredient categories (`/categories-and-tags/categories`), each a folded outline: only the top tags show until a row is opened (a disclosure button), each row with the recipes under it (carrying it or a tag inside it) and how many tags opening it shows, and no action buttons; going back from a tag's page puts focus on its row. A tag under several is listed under each with "also under …"; cuisine, occasion and other tags are flat lists. "Find a tag" keeps the matches and the tags above them, opened; the kind buttons (none pressed: every kind) and "Hide unused" (no recipe is under it, by the count the rows show; variants are counted on the tag's page) narrow it. The ingredients page opens the Ingredient categories tab. Each tag has its own page (`/categories-and-tags/tags/{id}`), beside the outline from 64rem and in its place on a phone, where the breadcrumb leads back: the path where the outline first lists it, its kind, its own use and the recipes with the tags inside, Rename, Change kind, Move… (what it sits under, shown as "Belongs to" (#388): the chosen tags as chips, each with ×, and a box that finds a type tag by typing, each match saying where it sits ("· in Fillings"), up to 3, leaving out itself and the tags under it; the other rules are the server's, its message shown on the page), Merge… (starting with no tag chosen and the button off, #388) and Delete (which say first what happens to the tags under it; afterwards the page goes to the kept tag, or to the tag it sat under), the tags inside it with "+ Add a tag inside" (a new type tag made and placed in two writes, the tag list read afresh first so an existing tag is never moved by it; a name a tag has already is refused with a pointer to Move…, as is a tag four levels down; if the server will not place the new tag, it is deleted again), and the recipes tagged with it. A category's page (`/categories-and-tags/categories/{id}`) has rename, move, delete with the rules above, the categories inside it and its ingredients. A new type tag has no parent, so it is a shelf of its own until it is placed; the recipe form says so. The recipe page shows beside each type tag the top tags it is under, and each tag links to its shelf page, `/shelves/<tag>` (#388).

**Ancestors are expanded at query time, never stored.** The resolved rows hold each row's own final tag set, as before; search's tag filters and the recipe matrix walk the links when they filter (a recursive CTE, as ingredient categories are walked). So a link change rebuilds nothing, and a variant comes along with the tags it inherits or changes. The search text holds the row's own tag names only: typing "frosting" does not find a recipe tagged only Swiss meringue buttercream; the filter does.

**The starter taxonomy** (#272, migration 0029): about 50 type tags for what a baker makes, already arranged (cakes, frostings, fillings, glazes and syrups, meringues, pastries, cookies, brownies and bars, pies and tarts, breads, sauces), kept as a reviewable data module (`recipeasy/starter_tags.py`) with fixed ids. Seeded beside the cook's tags, never over them: a starter tag whose name (by name key) any tag already has is skipped, never merged, renamed or retyped, and a link is made only between two starter tags the seed added, so none touches a tag of the cook's (a starter tag under one the cook already had is left without that parent: linking the cook's tag, which might be another kind or already full, would change a tag the cook made). The import's seed catch-up re-applies it, by the same rule, to an export from before 0029.

**Its second batch** (#497, migration 0033): 37 more type tags, the rest of the dessert table and the savory side. New top tags Confections, Fruit desserts, Puddings & spoon desserts, Frozen desserts, Plated desserts, Savory bakes, Mains, Soups, Salads, Starters & snacks, Sides, Condiments & preserves, Breakfast and Crêpes & pancakes sit beside Cakes and the rest (no Sweet/Savory split, which would cost a level of the four); Small cakes goes under Cakes, Fried doughs under Pastries, Savory pastries under Savory bakes and Pastries, Pizza & flatbreads under Savory bakes and Yeast breads, Jams under Condiments & preserves and Fruit fillings, and the first batch's Custards & pastry creams also under Puddings & spoon desserts. Seeded by 0029's rule, plus one for links that reach the first batch: such a link is made only while that starter tag is as seeded (its id, name and type kind; renamed, retyped or deleted, the new tag goes without it, at the top if it has no other parent) and only within the hierarchy's caps, which the cook's own links may have used up. Recipes are never retagged. Each batch has its own seed catch-up step, so an export from between the two gets the second only, and a first-batch tag the cook deleted stays deleted.

Not stored on the server, so no table: shopping lists (#66, the selection in the URL and the browser), the flow chart (#52, a view of the steps), the recipe matrix (`/matrix`, #97: recipes on a scatter of complexity against total or work time, with tag filters, read from the recipe list and, for the type tag hierarchy, the tag list), the offline copy and local drafts (on the device, below).

**Patch operations**

- Replace, add, remove, or rescale an ingredient line.
- Switch which variant of a sub-recipe a line uses.
- Edit, add, or remove a step. A step replaced or removed takes its photos with it.
- Add or remove a manual tag; override times, complexity, servings or measured weight (nothing else of the base's yet:
  see [Decided, not built yet](12-decided-not-built-yet.md)). A variant's own photo is not an operation: it
  is a column of the variant row, a file the variant owns (#176, ADR-0003).

**A variant's own source** (#286, migration 0031) is a column too: free text for who or where the variant comes from,
beside the source it has from its base, which it cannot change. It is stored without the spaces around it, and a blank
one is none; it has no length limit, as a recipe's has none.

- *Shown* under the variant's name, in place of `Variant of <base>`: `Variant by: X · based on <base> (source: Y)`,
  without the part in brackets when the base has no source. A web address (http or https) is a link; anything else
  stays text. With none, or when it is the base's own source, the page is as without one, so a source is said once.
- *Kept* by every write that does not name it: a `PUT` that leaves `source` out (an older client, or the editor when it
  was not touched), a photo change, a base edit, a tag merged or deleted. The editor refuses to save over one it
  has seen change elsewhere since it opened (as for the patch, only once the page has loaded it again), and says what
  it is now.
- *From an import* saved as a variant: its draft's `source`, whichever way it is saved. It is stored even when it is the
  base's own (both read from one page), so the credit stays if the base's source is later changed.
- *Not searched*, as a recipe's source is not.

Patches target line and step ids, not positions, so reordering the base does not break them. The
operations are stored as a JSON array with a patch format version (now 1); the exact format, its
validation and its upgrade path are in [ADR-0003](../adr/0003-variant-patch-format.md).

## From the glossary

The detail below moved here word for word from the [glossary](../../CONTEXT.md) (#373), which keeps a short definition of each term and links to its part here.

### Recipe alias

*Glossary: [Recipe alias](../../CONTEXT.md#recipe-alias)*

At most 10 per recipe, each at most 200 characters, in the cook's order. Names are compared by the **recipe name key** (`fold`: case, spacing, punctuation and accents folded, plurals not), and an alias is unique across every recipe's title and alias: it is not its own title, not listed twice, not another recipe's alias or title, and no title is another recipe's alias. Titles alone may still repeat, as they always could. Searched with the title, at the title's weight; offered on import like the title, a tier below it. Recipes only: a **variant** has its own name, and shows (and is searched by) its base's aliases without owning them.

### Stable id

*Glossary: [Stable id](../../CONTEXT.md#stable-id)*

Order is a separate `position`.

### Step photo

*Glossary: [Step photo](../../CONTEXT.md#step-photo)*

It belongs to its step: kept when the step is edited or moved, deleted with it, and a variant that replaces or removes the step does so with its photos.

### Manual tag

*Glossary: [Manual tag](../../CONTEXT.md#manual-tag)*

A sub-recipe passes none to the recipes that use it. Renaming one keeps its id (and its links in the **type tag hierarchy**); **merging** tag A into B moves every recipe and patch use of A onto B, and A's links too, and deletes A; deleting one takes it off every recipe and drops its add/remove operations from every patch (#174), and puts the tags under it under its parents.

### Type tag hierarchy

*Glossary: [Type tag hierarchy](../../CONTEXT.md#type-tag-hierarchy)*

A recipe is **under** each tag it carries and every tag above those, so a search filter on Frostings finds a recipe tagged Swiss meringue buttercream, and excluding Frostings drops it; walked when searching, never stored on the resolved rows. Deleting a tag puts its children under its parents (refused if a child would pass 3 parents); merging moves its links onto the kept tag, dropping, and naming, any that would be a self-link, a duplicate, a cycle or on a flat tag.

### Starter taxonomy

*Glossary: [Starter taxonomy](../../CONTEXT.md#starter-taxonomy)*

Seeded beside the cook's own tags, never over them: one whose name the cook already uses is skipped, no link touches a tag of the cook's, and a link to an earlier batch's tag is made only while that tag is as seeded.
