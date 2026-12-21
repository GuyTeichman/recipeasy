# Recipe Database — Design Doc

> Imported from the author's original design doc (2026-11-17). This copy in the repo is the
> reference for contributors and agents; update it in a PR when a design decision changes.
> Decisions made since: stack **A** (Python/FastAPI + SQLite + separate web front end), with a
> React + TypeScript front end (#7) — see [ADR-0001](../adr/0001-python-backend-sqlite.md); hosting at home
> ([ADR-0004](../adr/0004-home-hosting.md)), reached over HTTPS through Tailscale, from home or away
> ([ADR-0005](../adr/0005-tailscale-https-remote-access.md)). The build phases below are tracked as umbrella
> issues on GitHub, with one sub-issue per task.

## Overview

A single-user recipe store built around a structured data model: recipes compose from other recipes, variants are patches on a base recipe, and search runs over the resolved result of both.

**Goals**

- Capture recipes from websites, PDFs, photos, and manual entry into one structured format.
- Convert units and scale recipes, including through nested sub-recipes.
- Keep variants in sync with their base while making each one separately searchable.
- Use it from a phone or a computer.
- Keep the data private, backed up, and exportable.

**Assumed out of scope for now**

- Public access, public sign-up, or separate libraries per person. A few accounts the owner creates, sharing the one library behind a login, are planned (#47, below); public access stays out.
- Meal planning and nutrition data. (Shopping lists, for one recipe or across several, are in: #66.)
- A native mobile app; a web app installable on the phone covers access.

## Requirements

| Area | Requirement |
| --- | --- |
| Import | Websites, PDFs, pictures, and manual entry |
| Units | Convert between units, including volume to weight |
| Scaling | Scale a recipe up or down, through sub-recipes |
| Composition | A recipe can use other recipes as ingredients, e.g. layer cake = 2× pound cake + 1× buttercream |
| Variants | A variant changes a base recipe, e.g. replace some flour with cocoa powder |
| Variant search | Variants are searchable separately; a variant can turn a vegan recipe non-vegan or the reverse |
| Tags | Recipe type (cake, cookie) and other tags (vegan, gluten free) |
| Search | By tags or free text |
| Filters | Include or exclude tags, ingredient types, and similar |
| Metadata | Optional photo, work time, total time, and complexity |
| Access | Phone and computer, at home or away through Tailscale (ADR-0005); one user for now, a few accounts the owner creates later, behind a login (#10, #47, planned) |
| Offline | The app and every recipe open without a connection; recipes drafted or edited offline are kept on the device and uploaded by hand once the server answers (#9, #51, #106) |
| Safety | Security, backups, and safe handling of imported content |
| Flow chart | A recipe flow chart in the style of Cooking for Engineers (built, #52) |

## Data model

Recipes are stored once as a base; variants are stored as patches; a separate resolved table holds what search and the cooking view actually read.

| Entity | Key fields | Notes |
| --- | --- | --- |
| Recipe | Title, aliases (#268), description, yield (quantity + unit or label), extra yields (#257), servings (a number or a range), measured weight (g), work time, total time, complexity (1–10), tin size (free text, "23 cm round"), region (`us`, `eu` or unknown, and whether inferred), photo, source, notes, revision | Yield is what makes composition and scaling work; the measured weight lets a recipe with a counted yield be used by weight. The tin size is flagged when the recipe is scaled, never converted. The yield is the *main yield*; up to 5 *extra yields* (their own table, `recipe_extra_yield`, in order) state the same batch in other terms, each a quantity and unit with an optional note and tin ("6 cups"; "30 cupcakes", to frost; "18 cupcakes", muffin tin). The revision counts writes to the recipe: an edit made away from the server is uploaded only if the recipe is still at the revision it started from (#106) |
| Ingredient line | Quantity and unit as entered, normalised quantity (g or ml), ingredient *or* sub-recipe (+ optional variant), optional flag, prep note, group label | Each line has a stable id so patches and steps can point at it |
| Ingredient | Name, aliases, optional plural name (#124), density (g/ml) and its source, weight per item (per size, for every region or for one, each with its source), default item size, measured as (weigh, pour or count, #169), leavening, category, diet and allergen flags | Shared across recipes; the basis for conversion, display and derived tags. The default item size is the size a count with none takes; a leavening line is flagged when its recipe is scaled. A plural or alias another ingredient has as its name, alias or plural is refused, so matching never finds two |
| Ingredient category | Name, parent | Small hierarchy, e.g. dairy > butter, nuts > walnut. Managed at `/categories-and-tags` (#174): a move under itself or a category inside it is refused, and a category still holding ingredients or subcategories is deleted only once they are moved to another category or to none, in the same transaction |
| Step | Action text, inputs (ingredient lines and/or earlier steps, each with an optional portion), duration, temperature, up to 6 photos (each with an optional caption) | Inputs are optional; a plain-text step is valid. A portion says how much of an input the step uses ("½" of the filling, "½ cup" of the milk); none means the whole (#76). Photos belong to the step: they survive edits and reordering, and go when the step goes |
| Variant | Base recipe, name, patch format version, list of patch operations, status (ok / needs review), photo | Never a copy of the base; name unique per base. Its photo of the finished dish is a file it owns, outside the patch (#176); without one, it shows its base's, marked as such. Deleting the variant deletes the file |
| Tag | Name, kind (type, cuisine, occasion, other), parents (type tags only, #272) | Manual tags attach to a recipe; a variant can add or remove them. Type tags form a hierarchy (`tag_parent`, below). Diet and allergen tags are derived, never stored as tags. A tag can be renamed or change kind (its id stays), merged into another (every recipe and patch use moves onto the kept tag), or deleted (it comes off every recipe, and its add/remove operations leave every patch), each in one transaction that rebuilds the resolved rows (#174) |
| Resolved recipe | One row per base and per named variant: final ingredient list, derived tags, searchable text, times | Rebuilt on change; the only thing search reads. Derived data: never exported, rebuilt at start-up when built by another version, and by `recipeasy-rebuild` |
| Import job | Source (URL or file), original artefact, extracted draft, status | Keeps the original for side-by-side review |
| Setting | Key, value | One row per app-wide setting: the kitniyot custom and the kitchen region. Exported. Per-device choices (display units) are not settings: they stay in the browser |

**The type tag hierarchy** (#272, migration 0029). Type tags form a DAG through `tag_parent` (child tag, parent tag), so a recipe tagged *Swiss meringue buttercream* is also under *Meringue buttercreams*, *Buttercreams*, *Frostings* and *Meringues*. The rules (`domain/tag_hierarchy.py`), checked on every save and import:
- Only type tags have parents or are parents; cuisine, occasion and other tags stay flat. A tag that keeps a link cannot change kind.
- No self-link, no parent twice, at most 3 parents, no cycle, and at most 4 tags along any path from a top tag down.
- Deleting a tag puts its children under its parents, keeping the ones they have; refused (409) if a child would pass 3 parents. No path grows and no cycle can form.
- Merging A into B moves A's parents onto B and A's children under B, dropping, and returning as `dropped_links`, any link that would be B under itself (A and B were linked), a duplicate, a cycle, or on a B that is not a type tag; refused (409) if the result would pass a cap.
- Renaming keeps the links (they are by id).

`GET /api/tags` gives each tag's `parents`, so one call holds the whole graph; `PUT /api/tags/{id}` sets them (left out, they are kept), with a 422 at `parents` (and the index) naming the rule a value breaks.

**Ancestors are expanded at query time, never stored.** The resolved rows hold each row's own final tag set, as before; search's tag filters and the recipe matrix walk the links when they filter (a recursive CTE, as ingredient categories are walked). So a link change rebuilds nothing, and a variant comes along with the tags it inherits or changes. The search text holds the row's own tag names only: typing "frosting" does not find a recipe tagged only Swiss meringue buttercream; the filter does.

**The starter taxonomy** (#272, migration 0029): about 50 type tags for what a baker makes, already arranged (cakes, frostings, fillings, glazes and syrups, meringues, pastries, cookies, brownies and bars, pies and tarts, breads, sauces), kept as a reviewable data module (`recipeasy/starter_tags.py`) with fixed ids. Seeded beside the cook's tags, never over them: a starter tag whose name (by name key) any tag already has is skipped, never merged, renamed or retyped, and a link is made only between two starter tags the seed added, so none touches a tag of the cook's (a starter tag under one the cook already had is left without that parent: linking the cook's tag, which might be another kind or already full, would change a tag the cook made). The import's seed catch-up re-applies it, by the same rule, to an export from before 0029.

Not stored on the server, so no table: shopping lists (#66, the selection in the URL and the browser), the flow chart (#52, a view of the steps), the recipe matrix (`/matrix`, #97: recipes on a scatter of complexity against total or work time, with tag filters, read from the recipe list and, for the type tag hierarchy, the tag list), the offline copy and local drafts (on the device, below).

**Patch operations**

- Replace, add, remove, or rescale an ingredient line.
- Switch which variant of a sub-recipe a line uses.
- Edit, add, or remove a step. A step replaced or removed takes its photos with it.
- Add or remove a manual tag; override time or complexity. A variant's own photo is not an operation: it
  is a column of the variant row, a file the variant owns (#176, ADR-0003).

Patches target line and step ids, not positions, so reordering the base does not break them. The
operations are stored as a JSON array with a patch format version (now 1); the exact format, its
validation and its upgrade path are in [ADR-0003](../adr/0003-variant-patch-format.md).

## Units and scaling

Every quantity is stored twice: as entered, and normalised to grams or millilitres; all conversion and scaling works from the normalised value.

**Conversion**

- Weight to weight and volume to volume use fixed factors.
- Volume to weight uses the ingredient's density. If the density is missing, the app says so instead of guessing.
- Counted items (eggs, cloves) use the ingredient's weight per item for the line's size (or the ingredient's default size).
- **Regions** (#67). What "large" means depends on where the recipe comes from: a US large egg is 50 g out of the shell, an EU one 60 g. A recipe has a **region**, `us` or `eu` (EU and UK), or none when unknown, marked as inferred by the app or set by the cook. A weight per item is recorded either for every region (a garlic clove, a stick of butter) or for one region. A counted line takes its recipe's region's weight, else the one for every region; never another region's, and never a default region. With neither it has no grams: *region unknown* when the recipe has no region and the size has only regional weights, otherwise a missing weight. A sub-recipe is weighed in its own region; a variant in its base's, as no patch operation changes it. A typed weight ("2 eggs (110 g)", "100 g egg") needs no region. Changing a recipe's region recomputes its lines' grams on save. Saving a recipe that has no region infers it from its **region clues** (the units its lines were typed in and its oven temperatures; CONTEXT.md lists them), and stores the result marked inferred; when the clues disagree or there are none it stays unknown, never a default. The view flags an unknown region only when a line's weight depends on it, shows what the clues suggest, and sets either region in one tap; an inferred region is shown as inferred, to confirm or change.
- Seeded egg weights (edible part, shell off): US S/M/L/XL 38/44/50/56 g, white L 33 g, yolk L 17 g (USDA FoodData Central SR Legacy); EU M 51 g and L 60 g, each the midpoint of its Regulation (EU) 2023/2465 band in shell (M 53–63 g, L 63–73 g) times 0.88, the edible share after SR Legacy's 12 % shell refuse. EU S and XL bands are open-ended, so they have no weight. EU white and yolk are derived from the EU egg with USDA's large-egg proportions (white 33/50, yolk 17/50): L 40 g and 20 g, M 34 g and 17 g, each `source` saying so. An unsized egg is large in every region.
- Upgrading to regions (migration 0013) leaves existing recipes' region unknown, never guessed; the seeded egg rows become US where they are still exactly the seed's, and a weight the cook edited stays theirs for every region. Lines that counted an egg size whose weight became regional lose their grams until the recipe is given a region. An export (#49) carries each recipe's region and each weight's region; a later format without them would read as region unknown and weights for every region, the same rule as the upgrade.
- US and UK cups, pints, quarts, gallons and fluid ounces are distinct units; an unqualified cup, pint, quart, gallon, fl oz, tsp or tbsp means the US unit, and an import records which one the source meant.
- **Israeli measures** (#181). A Hebrew recipe's כוס is the Israeli cup, 240 ml, and its כף and כפית the 15 ml and 5 ml spoons: units of their own (`il_cup`, `il_tbsp`, `il_tsp`), in a measuring system of their own (`il`), named only by their Hebrew words. A system of their own, rather than `metric`, keeps them apart in the unit menu ("cup (IL)") and keeps the parser from taking an Israeli cup for the metric amount of a dual unit, so "1 כוס (240 מ"ל)" stores the millilitres as "1 cup (240 ml)" does. No schema change: units live in code. Display labels them "Israeli cup(s)", "tbsp" and "tsp" (the spoons are within 1.4 % of the US ones); they give no region clue. Hebrew words for metric units (גרם, ג', גר', ק"ג, קילו, מ"ל, ליטר) are aliases, with an ASCII or Hebrew geresh and gershayim.
- Display is a per-device choice (metric weight, labelled "Metric"; imperial; metric volume; or as entered), kept in the browser's localStorage, with sensible rounding. It may become a per-user choice with accounts (#47). The default is metric weight: grams scale and weigh cleanly, and a line that can't be converted falls back to its entered form with a note.
- An ingredient bought by the piece can be *shown as a count* (eggs are, from the seed): under metric weight its lines entered as a count read count first with their grams after the name, "3 large eggs (150 g)", since grams alone are awkward for eggs. Display only; a line typed in grams shows as typed.
- **Measured as** (#169). Metric weight shows each amount as a baker with a scale and a marked jug measures it, set per ingredient (`measured_as`): *weigh* (grams; the default, and sticky liquids such as honey, syrups and molasses, and spooned dairy such as sour cream, yoghurt and cream cheese), *pour* (millilitres: water, milks, creams, oils, juices, liquid extracts, alcohol) or *count* (shown as a count, above; it replaced `display_as_count`, so an ingredient can never be both poured and counted). A poured weight with no density stays in grams, and a weighed volume with no density shows as entered with its note, as before.
  - *Small amounts.* Any weight or volume under 15 ml (1 US tbsp, 14.8 ml, is under; a weight by its density) shows the nearest measuring spoon with its grams after the name, the way eggs show a count: "¾ tsp baking powder (3 g)". Spoons are the unit table's US tsp and tbsp, whatever the kitchen region (a metric 5 ml teaspoon is 1.4 % larger, far inside the tolerance): ⅛ tsp to 3 tsp on the measuring-spoon grid (whole plus ⅛ ¼ ½ ¾), 3 tsp read as 1 tbsp. The spoon is derived from the grams through the density; with no density a small volume stays as typed with the missing-density note, and a small weight with none is just grams. The grams are the real amount, rounded by the usual rules ("1 tsp vanilla extract (4.5 g)": 4.33 g), never the spoon's.
  - *Tolerance: 20 %.* The nearest spoon is shown only if within 20 % of the real amount, else the grams alone. 20 % is the largest gap in the grid from ½ tsp up (⅝ tsp is 20 % from both ½ and ¾), so every amount from ½ tsp to a tablespoon gets a spoon; below ½ tsp the spoon sizes double (⅛, ¼, ½), and an amount between them (⅜ tsp, 33 % from either) shows grams alone rather than a spoon a third off. It also covers the example the rule was agreed on, 3 g baking powder as ¾ tsp (15 % off by USDA's density), and is within what levelling a spoon varies by; anyone who needs precision has the grams beside it.
  - A range shows a spoon at both ends ("1–2 tsp (4.5–8.5 g)") or grams; a scaled line is judged at its scaled amount. Step portions and the flow chart show a spoon portion with its grams (`PortionView.weight_text`). On the shopping list a total is a line like any other (poured totals add up in millilitres), and a recipe's share is shown as a small amount (a spoon where one fits) only when its total is one, so the shares of a total in millilitres or grams read in millilitres or grams too.
  - *Imperial* (`imperial`, #169 follow-up) is the same rule in US units, everywhere Metric's applies (recipe view scaled or not, step portions, flow chart, shopping list totals and shares, copied text). US customary sizes throughout, since the unit table has them and a UK cook rarely uses UK cups for baking; choosing UK sizes by the kitchen region (#67) is a possible follow-up, not built.
    - *Weigh*: ounces to 0.1, half up ("8.8 oz" for 250 g). A tenth of an ounce (2.8 g) is what an imperial kitchen scale reads, and finer than a cook can level by hand; whole ounces would be up to 14 g off, too coarse for butter or sugar. From 16 oz it reads pounds and ounces, "2 lb 3.3 oz" (1000 g = 35.3 oz), "1 lb" when the ounces are 0, as a scale switched to lb shows it. A nonzero amount under 0.05 oz is "<0.1 oz".
    - *Pour*: US cups, when the nearest of whole plus 0, ¼, ⅓, ½, ⅔, ¾ (at least ¼) is within 10 % of the volume ("1 cup" for 240 or 250 ml, "1⅔ cups" for 375 ml); otherwise US fluid ounces, rounded as millilitres are (whole from 10, to 0.5 from 1, to 0.1 below), "7 fl oz" for 207 ml, where ¾ and 1 cup are both 14 % off. 10 % rather than the spoons' 20 %: the cup grid steps by at most a quarter, so 10 % already covers most amounts from ¾ cup up, and a quarter cup a fifth off is a real error at cup scale, which a jug in fl oz avoids.
    - *Small amounts*: below the same 15 ml, the same spoon grid and 20 % tolerance as Metric, but the spoon is shown alone: an amount under a tablespoon weighs under half an ounce, and "(0.2 oz)" beside it says nothing a cook can measure. With no spoon within 20 % it shows its weight in ounces to one decimal; with no density a small volume stays as typed with its note.
    - *Count*: a line counted first (eggs) shows its ounces beside the count, "3 large eggs (5.3 oz)"; the kitchen-region translation is unchanged, its brackets holding the same ounces. Another count with a known weight per item is weighed in ounces, as Metric weighs it in grams.
    - *Never without a ratio* (rule 7): a weighed volume with no density, a count with no weight per item, a free-text unit and a multiple stay as Metric shows them, as typed with their note. A poured weight with no density is shown in ounces, which needs no ratio.
- **Plural names** (#124). Where a count is followed directly by the ingredient's name (a bare count, the unit `piece`, or a count unit that is the name's own noun), the name takes its plural above 1, the count as shown after rounding and scaling deciding: "1 egg", "½ egg", "1½ eggs", a range by its high end ("1–2 eggs"). The plural is the ingredient's stored `plural_name` when it has one, used as stored, else the English rules on the last word (`domain/inflection.py`): a small table of irregular nouns (leaf, loaf, half, knife, potato, tomato, mango), a word already ending in s kept ("Walnuts"), consonant + y → ies, s/x/z/ch/sh → +es, otherwise +s; a name not in the Latin script is never inflected. A count unit that is the name's noun is said once: "2 eggs" typed with the unit `egg` on Egg reads "2 eggs", "3 cloves" on Garlic clove "3 garlic cloves", while "3 cloves" on Garlic keeps the unit. Every ingredient line lower-cases a plain sentence-case name ("200 g butter", "3 large eggs"); proper names keep their capitals. The view sends this as each line's `display_name` (a translation and a step portion get their own, from their own count) beside the catalogue `name`. A stored plural that is another ingredient's name or alias is refused on save, so matching (#43) never finds two ingredients for one word. Matching reads a stored plural as it reads an alias, and reads plurals back with the same rules (`inflection.singulars`), irregulars included ("palette knives" is Palette knife).
- **Kitchen region and translation** (#67). The cook can set a *kitchen region* (`us` or `eu`; unset by default), the eggs they buy; it is an app-wide setting (`GET`/`PUT /api/settings/kitchen-region`, on the Settings page) and affects display only. Under metric weight, a line of an ingredient shown as a count is *translated* into the kitchen's eggs when its grams are known and it was typed in a weight ("150 g egg", whatever the recipe's region, even unknown, since grams are the same everywhere) or it is a count weighed in its recipe's region and that region is not the kitchen's (a sub-recipe's lines in its own region; scaled lines from their scaled grams). For each size the kitchen has a weight for, the grams are rounded to a whole count (no half eggs; 0 is no count); a count is kept only if its weight is within 5 % of the grams, inclusive. The default size (large) wins whenever it is kept, as the egg a cook most likely has; otherwise the smallest error wins, a tie going to the default size. The line then reads "≈ 3 medium eggs (150 g)", the brackets holding the recipe's own grams, and hovering or tapping the amount shows what the recipe says ("3 large (US) eggs"). With no count close enough it stays as entered, with its region tag and grams, "2 extra large (US) eggs (112 g)": the app never shows a count it cannot stand behind. Ranges, volumes, counts of unknown region, counts already in the kitchen's region and counts weighed with a weight for every region (the cook's own figure) are never translated. Worked through: a US large egg (50 g) is an EU medium (51 g, +2 %); 6 US large (300 g) are 5 EU large (300 g, 0 %); 2 US extra large (112 g) fit no EU size (2 M −9 %, 2 L +7 %); 2 EU large (120 g) are 3 US small (114 g, exactly −5 %); 3 EU medium (153 g) are 3 US large (150 g, −2 %; 4 small at 152 g would be closer, but large fits); 4 US whites (132 g) are 4 EU medium whites (136 g, +3 %). A US kitchen has white and yolk weights for large only, so translates them to large only.

**Scaling**

- A scale factor multiplies every line and passes down through sub-recipes.
- A line in a **free-text unit** (one the units table does not know: "2 cans", "3 sprigs", "1 bunch") scales like a count (#158): "2 cans" ×2 is "4 cans", "2–3 sprigs" ×1.5 is "3–4½ sprigs", a range at both ends. It is shown rounded as a count is, whole or ½, since it is an amount a cook counts out (a free-text *yield* keeps 0.01, "31.25 biscuits", because it reports what the arithmetic gives rather than what to measure), and a result that is not whole is flagged like a fractional egg. The unit word is kept as typed ("½ cans" until unit plurals land), and a free-text unit still never converts to grams or millilitres. An amount with no number ("a pinch", "a handful") has nothing to multiply and stays as typed.
- A sub-recipe line can ask for a multiple ("2× pound cake") or an amount ("400 g buttercream"); the amount is converted to a factor using the sub-recipe's yield. A multiple may be written `x`, `×`, `times`, `recipe(s)`, `batch(es)`, or as a bare number ("½ ganache" is half the recipe, but "3 pieces" typed with no unit is refused); all are stored as `x`. "1 batch" of a recipe that yields "2 batches" is half its yield, not a multiple. A sub-recipe line may have no quantity ("as needed"): it is shown unscaled, and flagged when its recipe is scaled.
- When the sub-recipe's yield is not a weight ("2 layers", a volume such as "1 l", a label, or none), a weight amount ("400 g") is converted through its **measured weight**, what the whole recipe weighs: 400 g of a sponge weighed at 1200 g is ⅓ of it. A line choosing one of the sub-recipe's variants takes that variant's measured weight, which its `set_meta` may override, so editing that variant's weight is checked against those lines (and against patches switching a line to it) too. A weight yield is used first, and a volume or count amount never uses the measured weight. With no measured weight the factor stays unknown and flagged, never guessed; saving refuses such a line, and removing a measured weight that a line or a variant's patch line relies on is refused like a yield change. The form nudges the cook to weigh a recipe whose yield is not a weight or a volume. Scaling to a target weight works the same way: the scale control (recipe view, variant view and both shopping lists) offers *To weight* in g, kg, oz or lb whenever the recipe has a measured weight and its yield is not itself a weight (that one scales to a weight through *To yield*), and says why it is off otherwise. A 2-layer sponge weighed at 1.2 kg scaled to 1.5 kg is ×1.25. The target is kept in the URL (`?weight=1.5&weight_unit=kg`, or `w1.5kg` in a shopping list entry) so it can be bookmarked (#175).
- **Extra yields** (#257). A recipe's main yield may be followed by up to 5 extra yields, the same batch in other terms: a buttercream that makes "1 batch" also makes "6 cups" or "30 cupcakes" (to frost); a batter that makes "2 layers" (8″ round) also makes "18 cupcakes" (muffin tin). The view reads "Makes 2 layers (8″ round) · or 18 cupcakes (muffin tin)". Every yield scales with the recipe; one counted in items that stops being whole is flagged as the main yield is ("22.5 cupcakes"), and every tin is flagged whenever the factor is not 1. A sub-recipe line may ask for an amount in any of them: "3 cups" of that buttercream is ½ of it, "18 cupcakes" of that batter ×1. The order is fixed and nothing is guessed: a multiple as before; then a weight against the measured weight (when the main yield is not a weight); then the main yield; then the extra yields in list order, the first that converts. Each yield is in its own measure, so at most one ever converts and the order never picks between two: two yields in the same word ("2 layers" and "3 layers") or in units of one kind ("1.5 l" and "6 cups", where "3 cups" would be 0.47 or 0.5 of the batch) are refused on save, and so is an extra yield by weight beside a measured weight, which takes a weight first. An amount that fits none is refused on save and flagged when shown, as before, and the save message names every yield. Removing or changing an extra yield is checked as a main-yield change is: refused when a line (of another recipe, or a variant's patch) took an amount from it that no yield can now give, allowed otherwise (changing "6 cups" to "8 cups" makes "3 cups" ⅜, as changing a main yield would). Scaling to a target yield offers every yield (36 cupcakes of that batter is ×2). An extra yield needs a main yield, and is never in a multiple's word (`batch`, `x`, `recipe`): a line in that word is a multiple or a share of the main yield, so the extra yield could never be used. Servings stay apart: "Serves 8" is never an extra yield. A `PUT` of a recipe that leaves `extra_yields` out keeps the stored ones, so a client from before them cannot erase them; `[]` removes them. *Variants:* a patch cannot change the main yield (set_meta overrides times, complexity, servings and the measured weight only), so a variant has exactly its base's yields, extra ones included, and they describe its batch as much as the main yield does; nothing is scaled or guessed for it. Should a later patch format let a variant override its main yield, the inherited extra yields would describe the base's batch, not the variant's: the variant would then show none of them (and a line could take no amount from them) until it states its own, rather than scale them by a ratio its new yield may not hold to.
- Servings ("Serves 8", or "8–10") and the measured weight scale with the factor. Servings show as whole numbers, each end rounded *down*, so a scaled recipe never claims more servings than it makes: 8–10 at ×1.5 is "Serves 12–15", 8.33 at ×1.5 is "Serves 12". A low end under one shows only the high end ("up to 1"), and both under one is "less than 1". Fractional servings are not flagged: rounding down already says nothing untrue.
- Quantities that do not scale cleanly are flagged, not silently changed: eggs and other counts (a free-text unit included) that stop being whole, leavening, tin size, times, and a yield counted in items that stops being whole ("2.5 layers"). A share of a sub-recipe in its own free-text yield unit ("6 cookies" of a 24-cookie batch, ×1.25 is 7½ cookies) is not flagged as a count: it is a share of the batch, whose own lines are flagged if they need it.
- Step text refers to its input lines, so quantities shown in the method scale too. A step's portion of a line scales the
  same way: an amount ("reserve ½ cup") scales with the line, a fraction ("half the filling") stays that fraction and
  shows what it comes to ("½ of the filling (≈ 200 g)"). An amount scales by its own line's ratio, so "1 can" of
  "2 cans" ×2 is "2 cans" of "4 cans". Portions of a line that add up to
  more than the whole are flagged, not refused; an amount of a range is measured against its high end.

**Shopping list** (#66)

- From a recipe or variant page, at the scale and units shown: the resolved, scaled tree (every sub-recipe in the variant its line chooses) is walked and each ingredient's lines are added up from their normalised quantities, so 45 g + 120 g + 25 g butter is 190 g. Grams and millilitres of one ingredient add up through its density; without one they stay two totals.
- Eggs (any ingredient weighed by region) are merged in grams, never as one count across regions: a US large egg (50 g) and an EU large egg (60 g) are different eggs. Every part with grams is summed in grams. With a kitchen region set, a part of a recipe of unknown region is taken as the kitchen's own size (2 large of no region in an EU kitchen are 2 EU large, 120 g) and merged; that is an assumption, the author's decision on #66, so the total always says it ("2 assumed to be EU/UK sizes"), on screen and in the copied text. With no kitchen region there is nothing to assume, so such parts are a count of their own beside the grams, "1 large (region unknown)", never folded in (rule 7); so is a part whose size the kitchen has no weight for (an extra-large egg of no region in an EU kitchen).
- Under metric weight, a merged egg total is given in the kitchen region's eggs by the translation rule (L first within 5 %, else the smallest error, a tie to L), unless every part is a count of the kitchen's own eggs, in any sizes (2 EU large + 1 EU medium in an EU kitchen stay 171 g: they are its eggs already). A total may land between eggs, so where no whole count fits it is rounded to the nearest half by the same rule, and where even a half is more than 5 % off, to one decimal in the default size: worked through for an EU kitchen (M 51 g, L 60 g), 2 US large + 1 EU large = 160 g are 3 medium (153 g, −4.4 %); 1 US large + 25 g of egg = 75 g fit no whole egg (1 L −20 %, 1 M −32 %) and are 1½ medium (76.5 g, +2 %); 2 US large + 2 large of no region taken as EU = 220 g fit no whole egg (4 L +9.1 %, 4 M −7.3 %) and are 3½ large (210 g, −4.5 %); 1 US large + 1 EU large = 110 g round to 2 L (+9.1 %) and 2 M (−7.3 %) whole or by halves, so are 1.8 large (108 g). The summed grams are always beside the count ("≈ 1½ medium (75 g)"), so no amount is lost. A total including a range is not translated, as for a line.
- Adding parts of one unit needs no conversion, so it is no guess: other counts with no weight per item are summed as counts of one count unit (a bare number is a piece; unit names read through the units registry, so "clove" and "cloves" are one) and one item size: 3 lemons + 4.5 lemons is 7.5 lemons. Different sizes or count units stay separate counts, never one number. Grams are shown beside such a count only when every part of it has them, never a partial gram sum. A free-text unit, scaled as a count (#158), is summed by unit, folded by `inflection.fold_unit` (case, the irregular nouns of #124 such as "bay leaves", and a plain plural ending) so "can" and "Cans" are one unit, and shown in a spelling typed for that number ("1 can" + "1 can" read "2 cans"): 2 cans + 4 cans are 6 cans, a can and a jar, or a small and a large can, stay apart, and none converts to grams. Amount words with no number ("a pinch", "a dash", "a handful", "a splash", "a knob", "a drizzle": the ingredient parser's vocabulary) are summed by word, "2 pinches, 1 dash", counted as written and marked not scaled, as scaling leaves them.
- Nothing is guessed (rule 7): any other line with no normalised quantity (to taste, no amount) is listed beside the total with why, and so are the lines of a sub-recipe whose amount is unknown ("as needed", no yield), which is flagged, as is a sub-recipe with no lines.
- Optional lines, and everything under an optional sub-recipe line, are a total of their own, kept out of what the recipe needs: whether to buy them is the cook's call. A range counts at its high end, the most needed.
- Totals show as lines do: eggs count first when every part is one size from one region; no packaging. Grouped by the ingredient's top-level category (#178): the groups alphabetical by name, the uncategorised last under *Other*, each group's items alphabetical; a list with no categories at all is one alphabetical list. The response sends each item's top-level `category` with the items in that order. Copy as plain text (each group under its heading) or print.
- **Across several recipes** (`/shopping-list`, reached from the header's *Shopping* link): the cook picks recipes and variants, each with its own scale (a factor, a target yield or a target weight), and gets one list summed by exactly the rules above, sub-recipes included. Each total names where it comes from ("Butter 475 g: Cake 375 g, Cookies 100 g"), each recipe's share summed by the same rules on its own lines (a count the whole list sums with no grams is counted in each share too, so the shares read as the total does: "Lemons 7.5: Cake 3, Tart 4.5"; and where the total is given in the kitchen's eggs, each share is given in the same size and steps, whole, halves or tenths, the total's count apportioned by the shares' grams, each rounded down and the steps left over going to the largest remainders, so the shares always add up to the total: 2 US large (100 g) and 2 large of no region taken as EU (120 g) are ≈ 3½ large, Cake 1½ and Tart 2; three US recipes of 1 large egg each, 150 g, are 3 medium, 1 each, not 0 each); a line not added up says which chosen recipe (and sub-recipe) it is in, and so does a flag. The same recipe may be chosen twice, each at its own scale; a variant and its base may be chosen together. Variants needing review are listed once, wherever in any tree they are. At most 30 recipes (`POST /api/shopping-list`, 422 above): a read sent as a POST, because each chosen recipe is a record with optional fields that repeated query parameters would carry only as parallel lists.
- **Nothing is stored on the server** (no schema): the selection lives in the page URL (`?r=<recipe>[_<variant>][_x<factor>|_y<yield>]`, repeated; bookmarkable), and the last one is remembered in the browser (localStorage), so the header link reopens it. A recipe or variant page's *Add to shopping list* adds it, at the scale shown, to that remembered list and says so, including when it was already on it (it is then on it twice, both added up) or the list is full. A saved, named menu would need a table and is not built.

## Variants and composition

A variant is resolved by applying its patch to the base, then resolving each sub-recipe line with the variant that line names.

**Resolution**

1. Load the base recipe's lines and steps.
2. Apply the variant's patch operations in order.
3. For each sub-recipe line, resolve that recipe (and its chosen variant) the same way.
4. Compute derived tags, times, and searchable text from the result.
5. Save the result as a resolved recipe row.

**Rules**

- A sub-recipe line points at a recipe and optionally one of its variants, e.g. "2× pound cake (chocolate)".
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

## Search and filtering

Search reads only the resolved recipe table, so a base and each of its variants are separate hits with their own tags.

**Tags**

- Manual tags (type, cuisine, occasion) are set on the base and inherited; a variant can add or remove them. A sub-recipe passes none to the recipes using it: a layer cake using a buttercream tagged *frosting* is not a frosting.
- Diet and allergen tags are derived from the resolved ingredients, including sub-recipes; the list is under [Derived tags](#derived-tags).
- If any ingredient in a recipe is unclassified, a diet tag can read "no" or "unknown", never "yes".
- Optional ingredients count towards exclusion, shown as "contains optional nuts".

**Derived tags**

Decided in #11. Each tag is computed from per-ingredient **flags**. A flag is recorded as *yes* or *no*; no record means unknown.

**Flags record the best case** (the author's decision on #233). A flag says what a *suitable* product of the ingredient is, so a recipe's tags report what it *can* be: dark chocolate can be dairy free, so its `dairy` is *no*, and a chocolate cake of dark chocolate, flour and oil reads dairy free. Checking that the brand bought is that product (the label, the certification, traces) is the cook's job. Three things keep this from overclaiming:
- A fact that holds whatever the product stays *yes*: butter is dairy, wheat flour has gluten and is chametz, vanilla extract has alcohol, gelatin is a slaughter by-product, pork is not kosher. What *defines* the ingredient counts as such a fact (pasta is wheat, beer is malted grain), while an additive some brands use does not (milk in dark chocolate, soy lecithin).
- A flag with no clear best case is left unknown, never guessed (the kosher status of gelatin; seeds whose kitniyot status authorities dispute).
- An unrecorded flag still makes a tag unknown.

| Flag | *Yes* for |
|---|---|
| `meat` | Flesh, fat, stock or bones of land animals and birds (lard, suet, chicken stock) |
| `fish` | Fish and fish products (anchovy, fish sauce) |
| `shellfish` | Crustaceans and molluscs and their products (oyster sauce, shrimp paste, crab stock) |
| `slaughter_byproduct` | Other products that need an animal killed: gelatin, animal rennet, blood, isinglass, insects (carmine E120, cricket flour) |
| `animal_derived` | Any animal product: everything above, plus dairy, egg, honey. Saving an ingredient with any of `meat`, `fish`, `shellfish`, `slaughter_byproduct`, `dairy` or `egg` set to *yes* fills this in as *yes* if unknown, and refuses it as *no* |
| `dairy` | Milk and milk products (butter, cheese, whey, casein) |
| `egg` | Eggs and egg products |
| `gluten` | Wheat, barley, rye, spelt and their products; oats unless certified gluten-free |
| `peanut` | Peanuts and peanut products |
| `tree_nut` | Tree nuts and their products, for example almond, hazelnut, walnut, cashew, pecan, pistachio, macadamia, Brazil nut, pine nut, chestnut. Examples, not an exhaustive list. Not coconut |
| `soy` | Soy and soy products |
| `sesame` | Sesame and sesame products (tahini, halva) |
| `alcohol` | Contains alcohol: drinks, extracts made with it (vanilla extract), and wine or spirits used in cooking, even if cooked off. A condiment counts if its label lists alcohol. Vinegar does not count |
| `not_kosher` | Forbidden whatever the sourcing: non-kosher species (pork, rabbit, horse, birds of prey, reptiles, amphibians), shellfish, fish without fins and scales, insects (carmine), blood, and products of any of these (their milk, eggs, roe, fat, gelatin) |
| `not_halal` | Forbidden whatever the sourcing: pork, carnivorous animals and birds of prey, donkeys and mules, blood, insects (carmine), and products of any of these (lard, pork gelatin) |
| `chametz` | The five grains (wheat, barley, rye, oats, spelt) and their products, malt, sourdough starter, grain alcohol. Not matzah, matzah meal or matzah cake meal |
| `kitniyot` | Rice, corn (including cornstarch, so most baking powder), legumes including soy and peanuts, and other seeds by Ashkenazi custom |

| Tag | Reads the flags | Fails when |
|---|---|---|
| Vegetarian | `meat`, `fish`, `shellfish`, `slaughter_byproduct` | any is *yes* |
| Pescatarian | `meat`, `slaughter_byproduct` | any is *yes* |
| Vegan | `animal_derived`, and the six flags that imply it | any is *yes*. Checked when the tag is computed, so a stale `animal_derived` (e.g. from an old export) can't make butter vegan. *Yes* needs `animal_derived` recorded *no* |
| Gluten free, dairy free, egg free, peanut free, tree-nut free, soy free, sesame free, fish free, shellfish free | the matching flag | it is *yes* |
| Alcohol free | `alcohol` | it is *yes* |
| Kosher | `not_kosher`, `shellfish`, `meat`, `dairy`, `fish` | `not_kosher` or `shellfish` is *yes*, or the recipe has both `meat` and `dairy`, or both `meat` and `fish` |
| Kosher for Passover | the Kosher flags, plus `chametz`, plus `kitniyot` only while the kitniyot setting is on | Kosher fails, or `chametz` is *yes*, or the setting is on and `kitniyot` is *yes* |
| Halal | `not_halal`, `alcohol` | either is *yes* (strict: any alcohol, including vanilla extract) |

Meat, dairy or parve is a label, not a yes/no tag:
- **Meat and dairy** if some ingredient has `meat` = *yes* and some has `dairy` = *yes*. It fails Kosher.
- **Meat** if some ingredient has `meat` = *yes* and every ingredient has `dairy` recorded *no*.
- **Dairy** if some ingredient has `dairy` = *yes* and every ingredient has `meat` recorded *no*.
- **Parve** if every ingredient has both flags recorded *no*. Fish and egg are parve.
- **Unknown** otherwise, e.g. dairy with an unclassified ingredient that might be meat.

How a tag's value is decided, over the resolved ingredients (sub-recipes flattened, optional lines included):
- **No:** a recorded *yes* triggers a fail rule. This may be shown even when other ingredients are unknown, because it rests only on recorded facts.
- **Yes:** every ingredient has every flag the tag reads recorded, and no fail rule triggers.
- **Unknown:** anything else, including a recipe with no resolved ingredient lines. An empty recipe never reads *yes*.

Further rules:
- **Sourcing.** Kosher, Kosher for Passover and Halal are judged on ingredients alone. They assume the cook sources each ingredient to that standard (certified cheese, halal meat). The recipe page says "assumes suitably sourced ingredients" beside them.
- **Method is not checked.** Steps are free text, so the app can't check a rule about method, such as matzah baked within 18 minutes. Flour from the five grains is therefore always chametz. Home-made matzah reads as not Kosher for Passover: wrong, but in the safe direction.
- **Kitniyot** is an app setting: on (Ashkenazi custom) by default, off (Sephardi custom). It is stored in the database (the `setting` table, one row per key, which later settings share) and included in export. Changing it rebuilds every resolved recipe.
- **Contents not written down.** A sub-recipe with no ingredient lines has unknown contents, not none: no tag of a recipe using it can read *yes* (a recorded *yes* elsewhere can still make it *no*).
- **Optional only.** A tag that fails only because of optional lines is stored as *no* with *optional only*, so the page can say "contains optional tree nuts". The meat/dairy/parve label counts optional lines with no such mark.
- **Seeded values.** Migration 0011 seeded only *yes* values certain from the ingredient's name (dairy for butters, milks and creams; egg; gluten and chametz for wheat and rye flours and oats; tree nuts; peanut; kitniyot for cornstarch, corn syrup and peanut butter; slaughter by-product for gelatin; alcohol for vanilla extract), each animal flag with `animal_derived`.
- **The curated catalogue** (#233, migration 0026). About 200 common baking and cooking ingredients with every flag recorded for the best case, kept as a reviewable data module (`recipeasy/curated_catalogue.py`): the seeded entries, matched by id, and the ones the catalogue lacked. The migration adds the missing ones (skipping, never merging, one whose name or alias the cook already has) and fills a flag of a seeded entry only while it is unknown and the entry still has its seeded name: never a value the cook recorded. `recipeasy-ingredients fill-flags` does the same for the cook's own ingredients, matched by name or alias: it previews what it would fill, and writes only with `--apply`.
- **A category's implied flags** (#233). Each curated category names the flags every ingredient in it has, for the best case (dairy: dairy and animal-derived yes, meat no; vegetables: no for what no vegetable has, kitniyot and soy left out for corn and edamame; seasonings and condiments, too broad, imply nothing). A cook's own ingredient filed there gets the same fill, so a flag a plausible member could break is left out, and every curated ingredient agrees with its category's (a test checks). `GET /api/ingredient-categories` returns them as `implied_flags`, found by id unless the cook renamed the category, else by name; a category of the cook's own implies nothing. The ingredient form fills them in when the cook picks the category, only where the flag is still unknown and the cook has not set it, and says so ("Filled in from the category: check and change if needed"); picking another category replaces only what the last pick filled and the cook left alone. It is form help only: the server infers nothing on save.
- **Stored and served.** Each resolved recipe whose derived tags show stores every tag's value and its kosher label; one whose tags are hidden (a patch in its tree needs review, or a tree that cannot be resolved) stores none. The recipe and variant views return them (`derived_tags`, null when hidden), and `GET /api/derived-tags` lists the tags, the flags they read, the disclaimer and the sourcing note.
- **Flags are classified directly.** Apart from the `animal_derived` rule above, no flag is filled in from another; for example, `soy` = *yes* does not set `kitniyot`. A missing value reads unknown, so nothing unsafe follows.
- **Pescatarian fails on fish gelatin and isinglass** because they sit under `slaughter_byproduct`. That is wrong in the safe direction, and accepted.
- **Gebrochts** is not tracked.
- **Kitchen practice is out of scope:** separate meat and dairy equipment, waiting times, checking eggs.
- **Adding flags later is safe.** A new flag starts unknown for every ingredient, so tags that read it show unknown until ingredients are classified. EU-only allergens (celery, mustard, lupin, sulphites), low-FODMAP and keto are not derived for now.

**Queries**

- Free text over title, ingredient names, step text, and notes, using a full-text index (below).
- Include tags (all must match) and exclude tags (none may match), each with every tag under it in the type tag hierarchy.
- Include or exclude specific ingredients or whole ingredient categories.
- Limit by work time, total time, and complexity.

**Filters**

Built in #37, as query parameters of `GET /api/search`; they combine with each other and with the words (all must hold). Each filter that takes several values repeats its parameter (`tag=…&tag=…`), at most 50 of each.

| Parameter | A hit must |
|---|---|
| `tag`, `exclude_tag` | Be under every included manual tag, and under none of the excluded: carry it or a tag below it in the type tag hierarchy (its final set, after a variant's add or remove). The hierarchy is walked when searching, so a link change needs no rebuild |
| `derived` | Read *yes* for each derived tag named. Unknown never matches, nor does *no*, optional only included; a row whose derived tags are hidden has none, so never matches (CLAUDE.md rule 7) |
| `ingredient`, `exclude_ingredient` | Use every included ingredient, and none of the excluded, anywhere in its resolved tree (through every sub-recipe) |
| `category`, `exclude_category` | For each included category, use an ingredient in it or in a category under it; use none in or under an excluded one. The hierarchy is walked when searching, so moving a category needs no rebuild |
| `max_work_time_s`, `max_total_time_s`, `max_complexity` | Have that value recorded and at most the limit (inclusive); a row without the value never passes |

- **Optional lines count, both ways.** A recipe that offers hazelnuts as an optional garnish uses them: "with hazelnuts" finds it and "without hazelnuts" drops it. This matches how derived tags count optional lines, and it is the safe direction for an allergy: the cook can still find the recipe by leaving the filter off.
- **Uncertain contents never pass an exclusion.** A row whose derived tags are hidden (a patch somewhere in its tree needs review) holds a best-effort ingredient list, so it never passes `exclude_ingredient` or `exclude_category`: an exclusion claims something is absent. What it does list still counts towards an inclusion.
- **A row that could not be resolved** (unreadable variant, tree too large) holds only its names: it matches words in them, and no filter at all.
- **A row whose contents are incomplete never passes an exclusion either** (#132). Each resolved row stores `contents_complete`: every recipe in its tree has at least one line, and every sub-recipe line resolved (the same rule that caps derived tags at unknown). A recipe with no lines yet, one whose only lines are empty sub-recipes, and one with real lines beside an empty sub-recipe (optional or not) all have unknown contents, not none, so "without hazelnuts" leaves them out until the sub-recipe is written down. A problem row is never complete.
- **Validation.** An id that names no tag, ingredient or category, a malformed id, an unknown derived tag, a negative or out-of-range limit, or too many values is a 422 naming the parameter and position, never an empty result.

**Full-text search**

Built in #36, on SQLite FTS5 (`resolved_fts`, an external-content index over five columns of `resolved_recipe`, kept in step by triggers on every insert, delete and update). `GET /api/search?q=…` returns ranked hits, each with its ids, title, variant name, times, complexity, manual tags and derived tags (null when hidden); with no words in `q`, every row by title.

| Column | Holds | Ranking weight |
|---|---|---|
| title | Title, the base's aliases (#268) and variant name | 10 |
| tags | Manual tag names (derived tags are not text: they are filters, #37) | 5 |
| ingredients | Through every sub-recipe: each sub-recipe's title and aliases, and each ingredient's catalogue name and aliases | 3 |
| notes | Description and notes | 1 |
| steps | The recipe's own resolved steps; a sub-recipe's are found through its own row | 1 |

- **Normalisation**, in Python and the same for indexed text and queries: casefold, NFKD, drop every mark (Unicode category M: accents, Hebrew niqqud and cantillation) and invisible format character, NFKC. "creme" finds "Crème", and a vowel-pointed Hebrew word finds the plain spelling. FTS5's `unicode61` tokenizer then splits words (letters and digits of any script); it would treat a mark as a word break, which is why marks go first. Marks are dropped in every script, so in scripts whose vowel signs are marks a query matches loosely rather than not at all.
- **Queries.** The typed text is cut into words where the tokenizer cuts them, and each word is quoted with a `*` (a prefix match; "choc" finds "Chocolate"); every word must match. Raw input never reaches FTS5's query syntax, so quotes, `NEAR(`, `-` or `col:` are searched as plain words, never an error or an operator. A query is at most 200 characters.
- **Ranking:** bm25 with the weights above, which tilt the order rather than fix it (a word repeated in many steps can outrank a single mention in a long title); ties by title, each base before its variants.
- **Hebrew prefixes** joined to a word (ו, ה, ב, ל) are not split off, so "קמח" does not find "והקמח". Switch to the `trigram` tokenizer (substring matching, at least three characters, weaker ranking) only if that becomes a real problem.
- **Maintenance:** `recipeasy-rebuild` also rebuilds the index, before the rows, so an index out of step is put right.
- **Recipe aliases** (#268, migration 0028 `recipe_alias`: recipe, position, alias and its `alias_key`, UNIQUE). A recipe may be known by up to 10 other names of at most 200 characters ("Wacky cake", "SMBC"), read and written as `aliases` on the recipe (a PUT that leaves the field out keeps the stored ones, for a client from before them). They are indexed in the title column, so they rank as the title does (build 5 of the resolved rows), and a hit names the alias it was found by (`matched_alias`: the first alias holding a query word its title and variant name do not), which the search results show; the recipe list and the recipe view show them under the title. **Uniqueness:** names compare by `recipe_name_key` (`fold`, as offers compare them: case, spacing, punctuation and accents, not plurals). Titles were never unique and still are not; an alias is refused (422 on `aliases.<n>`) when it is the recipe's own title, listed twice, or another recipe's alias or title, and a title is refused (422 on `title`) when it is another recipe's alias. The alias-to-alias rule is also the table's UNIQUE key; the rest are checked in the save's transaction. The form checks the same as it is typed, from the recipe list, and the server has the last word. Variants have their own names: the form does not offer aliases on a variant. An import suggests other names (#270): the model lists only those the document states, and a page's schema.org `alternateName` is read; the draft keeps them as `alias_suggestions` (checked as untrusted: text, a letter or digit, at most 200 characters, never the title or a repeat, at most 10), which the review offers as chips for the cook to add, never adding one itself.

**Results**

- Variants appear as their own cards with a "variant of" link to the base.
- An option groups variants under their base, highlighting the ones that match.

**Freshness**

- A resolved row is rebuilt when its base, its patch, any sub-recipe it uses, or an ingredient's classification changes.
- At personal scale, rebuilding every row on each save is acceptable and simplest. Each row holds its recipe's own times and complexity (after a variant's overrides), never summed from sub-recipes.
- A variant whose patch this version cannot read, or a tree too deep or too large to resolve, keeps a row holding only its names, with derived tags hidden, so it stays findable by title and is never guessed at.

## Import pipeline

Every source is turned into the same draft format and nothing is saved until it has been reviewed against the original.

1. **Capture.** Take a URL, a PDF, a photo, or typed text, and store the original.
2. **Extract.** For websites, read the page's embedded schema.org Recipe data first, else its readable text by rules (as typed text is, #173). For PDFs, photos, and pages neither reading drafts, a vision-capable language model extracts into the draft format.
3. **Structure.** Parse each ingredient line into quantity, unit, ingredient, and prep note. Match ingredients to existing ones or propose new ones.
4. **Link steps.** Suggest which lines each step uses. This is optional and can be skipped.
5. **Review.** Show the draft beside the original, highlighting low-confidence fields, unmatched ingredients, and unusual quantities.
6. **Save.** Write the recipe and rebuild its resolved row.

**Notes**

- Manual entry uses the same review form with an empty draft.
- The most likely errors are unit misreads (tsp as tbsp) and dropped fractions, so quantities get the most review attention.
- **Unusual quantities** *(#143)*: `POST /api/quantity-checks` judges baking soda, baking powder, salt and active dry yeast as a share of the flour weight. The flour weight is the summed grams of the seed's all-purpose, bread, whole wheat, cake, self-rising and rye flours; cornstarch and oats don't count. Each line is weighed as saving weighs it (an amount retyped as text is read by the same reader), with the catalogue's current density and item weights. The typical ranges are kept in code (`domain/quantity_checks.py`) with their sources, keyed by seed ingredient id, so there is no schema change:

  | Ingredient | Typical | Hint above |
  | --- | --- | --- |
  | Baking soda | 0.9–1.8 % (¼–½ tsp per cup of flour) | 3.6 % |
  | Baking powder | 1.8–4.6 % (½–1¼ tsp per cup) | 9.2 % |
  | Salt | up to 2.5 % | 5 % |
  | Active dry yeast | up to 3 % | 6 % |

  A line is a hint above twice its typical high, so a tsp read as a tbsp (×3) is caught and ordinary variation is not. The hint asks "Did the source mean 1 tsp?" only when the same number in the next smaller unit of the same system (tbsp→tsp, cup→tbsp, and the Israeli כף→כפית, כוס→כף) lands in the typical range, with a 10 % margin. At half the flour weight or more, the flour may be what is wrong, so the hint names the flour lines too, with no question. Salt is judged only beside a leavening or yeast (a dough or batter), since flour for dredging or thickening says nothing about how much salt a stew takes. Too little is not a hint, and neither are cook-created ingredients. A line with an amount but no known weight (a free-text unit, no density) is listed in `unweighed`, so the review can say it was not checked. One flour line of unknown weight (a free-text unit, no density, an amount that cannot be read) or no flour at all leaves every line unchecked, and the response gives the reason so the review can say so. A hint is text for the cook (rule 7): it never changes a value, is never stored and never blocks saving, and the question is never a one-tap fix. The review shows a hint under its line with "Looks right" to hide it (for that amount only: a retyped amount is judged again), and says on a line when its amount could not be weighed. It checks again 400 ms after an edit, and sums up at the top: "2 amounts to check", or "Amounts not checked: no flour weight" (or a failed check).
- The model's output is validated against the draft schema; anything that fails is shown as raw text to fix by hand.
- Sub-recipes and variants are not linked automatically on import: a line naming a recipe is only offered it, and a draft becomes a variant only when the cook saves it as one (#275, below).
- **Hebrew lines** (#181) are read by the same line parser: Hebrew unit words (the Israeli measures and metric aliases, above), package words as free-text units (פחית, חבילה, שקית, קופסה, …), קורט as an amount with no number, like "a pinch"; number words (חצי, רבע, שליש, and only the construct שלושת רבעי and שני שליש, since "3 רבעי עוף" is three chicken quarters; one to ten in every gender and construct form) and "וחצי" (and a half) after a whole number, read by the save-time quantity reader too, so a typed "חצי" with no quantity saves as ½, but never checked against a quantity sent with it (such text was free text before, so older lines and exports still load); a unit word in the singular with no number is one of it ("כוס סוכר", "כוס וחצי" is 1½), its quantity text kept as written. "(לא חובה)", "(אופציונלי)" and "(רשות)" mark a line optional, as "(optional)" does. "X או Y" keeps X as the name, so it can match the catalogue, at medium confidence since a match brings X's diet tags and Y's are not seen, and "או Y" opens the prep note; an English "or" is left in the name as before. A number after its noun ("ביצה אחת") is not read, and "או", "עד" or "ועוד" after a number make the amount unreadable, as "or", "to" and "plus" do.

**Import jobs, originals and drafts** *(decided in #39)*

- **One job per capture**, in the `import_job` table: created in *review*, then either saved (the only transition) or discarded (the row and its original deleted). A failed capture (a refused URL, an unreadable upload) makes no job: the request answers 422, 413 or 415 with the reason, and nothing is left behind.
- **Capture runs inside the request**, in the server's thread pool, and so does extraction; at most 4 URL imports run at once, and a fifth is refused (429) rather than queued. A background worker with an *extracting* state can come with model extraction (#45) if it proves slow.
- **Originals** are files under the data dir, `imports/<random hex>.<ext>`. The server picks every name and takes the extension from the content, never from the client's file name or the URL; a CHECK constraint and an app-side pattern both hold the name to that shape, so even a tampered row cannot point outside `imports/`. Each is written to a temp file and renamed, before its job is inserted; a failed insert deletes it, and a start-up sweep deletes originals no job refers to (and temp files) once they are an hour old.

  | Source | Accepted when | Limit | Stored as |
  | --- | --- | --- | --- |
  | URL | the fetcher returns an HTML or XHTML page | 5 MiB (the fetcher's) | the bytes as fetched |
  | PDF | its first bytes are `%PDF-` | 64 MiB (what `import_job.size_bytes` allows) | the bytes as uploaded, streamed to disk in 1 MiB chunks; never opened by the pipeline |
  | Photo | a JPEG, PNG or WebP signature | 10 MiB, and the photo pixel limits | re-encoded upright, at most 4096 px (so a cookbook page stays legible), metadata stripped |
  | Typed text | not blank | 100 000 characters | UTF-8 |

  Anything else is refused (415), HTML included: a page is only ever fetched. The hash (SHA-256) is of the bytes as received.
- **Duplicates are flagged, not refused**: a job lists the other jobs with the same hash or the same final URL.
- **The draft is versioned JSON, not tables.** A draft is transient, edited whole, never searched, and deliberately looser than a recipe, so tables would duplicate every recipe table with each rule relaxed. Draft version 1 mirrors the recipe body the API takes, field for field: the recipe's fields (each may be empty), region with whether it was inferred and its clues, tags, lines (the text as written, parsed or unparsed, and the parsed parts, each optional) and steps, with a confidence (*high*, *medium*, *low*) per part; a part with no entry is high. At most 500 lines, 200 steps and 50 tags; text fields at most 10 000 characters, titles and names 200, a line 500. Every string is cleaned: control characters other than tab and newline, and the bidi embeddings and overrides (U+202A–U+202E), removed, CRLF made LF, NFC applied; the marks and isolates Hebrew uses are kept. A new optional field keeps the version; a breaking change bumps it, with an upgrade on read. A draft of a version this Recipeasy does not know is shown as raw text and never overwritten.
- **Save progress (#220).** The review can store its form as the job's draft (`PUT /api/imports/{id}/draft`) and leave the job in review: the edits, the step inputs the cook confirmed or ticked (`input_lines`, `input_steps`, `portions`, by index, as a recipe body has them), the suggestions still open, a measured weight, and which parts the cook has checked. A part is *checked* once the cook marks it checked or changes it, kept in a `checked` list beside each object's `confidence` (the recipe's, each line's, each step's). Checking never raises a confidence: `confidence` keeps how sure the import was, `checked` says the cook confirmed it, so neither claims what the other knows (rule 7). A checked part carries no mark when the review is opened again, and an ingredient the cook picked or confirmed reads as picked by them, never as matched by the import. A line the cook added has no text as written and every part checked. All of these are optional fields of draft version 1, so a draft stored before them reads with nothing checked and no inputs. Leaving the review asks first only about what changed since the last save of progress.
- **A photo while reviewing (#220).** The cook can add, replace or remove the recipe's photo on the review screen, before the recipe exists (`PUT`/`GET`/`DELETE /api/imports/{id}/photo`). It goes through the recipe photo pipeline unchanged (`photos.prepare` and `photos.save`: the size and pixel limits, upright, at most 2048 px, sRGB, metadata stripped) and is stored as `import_job.photo` (migration 0024), owned by the job while it is in review: one owner per file (a unique index), and a CHECK keeps it to the stored shape and off a saved job. Saving the import creates the recipe with that photo and clears the job's column in the same transaction, so the file has one owner at every moment; a save the recipe rules refuse leaves it on the job. Discarding the job, or reading its original again (which discards the sibling imports still in review), deletes their photos once the delete has committed. Saving progress leaves it alone. The start-up sweep and a backup keep it through `photo_paths()`, as they do a variant's (#176). Import jobs are not exported, so the export format is unchanged.
- **A suggested photo (#220).** The review can offer a photo the import found: `import_job.suggested_photo` (migration 0025, the same shape CHECK and one-owner index as `photo`, and never the same file), with `suggested_photo_note` saying in a line why a page's photo could not be offered. It is only offered: `POST /api/imports/{id}/suggested-photo/accept` moves it to `photo` (the photo it replaces deleted after the commit), `DELETE` dismisses it, and saving or discarding the job deletes one never taken. Like `photo`, writing it leaves the draft's `updated_at` alone, so it never discards a model's reading in flight; `photo_paths()` keeps it. Where it comes from, each through `photos.prepare` (rule 8):
  - *A model's reading of a photo or a PDF.* The output schema has an optional `photo` per recipe: the page, the frame size as the model saw it, and the box's edges in pixels from the top left (asking for its own frame, since the provider resizes images and rasterises PDF pages at sizes we never learn). `photo_box.read_photo_box` keeps a box only with exactly those fields, whole numbers, inside the frame and each side at least 5% of its shorter side (#246: on a tall screenshot 5% of the height is a fifth of the width); anything else is dropped, the recipe kept. A box whose frame is not the shape of the image or page (to 10%: seen turned, or a confused model) gives none. A photo's box is cut from the stored original as fractions. On a PDF page (#246) the PDF worker lists the Image XObjects the content draws and where (the matrix from `q`, `Q`, `cm` at each `Do`; text, paths, colour and clipping only surround or hide an image and are passed over), following a form into its own content only with its own resources, at most 3 deep; a `Do` that would draw from resources not its own, a restore with nothing saved, a malformed operator, more than 200 images, or a turned page gives the page up. The parent maps the box from the frame (which must have the crop box's shape) to page points and takes the topmost image holding at least 70% of it; if that one is drawn turned, mirrored or skewed, none. The worker then reads that image's bytes (a JPEG as stored, anything else decoded to PNG; device, calibrated, ICC or indexed colour only, no stencil and no `/Decode` but the identity, capped in bytes and pixels), never rendering, and the box's part on the image is cut. Cutting one reading's photos stops after 120 s in all (each worker run has its own limit too). A box given but not cut is logged with why at info level, never the image. Known limit: the topmost image is taken, so a decorative overlay drawn as its own image over a photo would be cut instead. A reading split into parts counts pages in the whole PDF. Each page, and each image on it, is read by the worker once, whatever the number of boxes on it. The crops are stored before the transaction that stores the reading and deleted if it fails; a crop that fails for any reason is no suggestion, never a lost reading.
  - *A URL import's page photo.* The draft's `image_url` (schema.org `image`, or og:image) is fetched at capture, so the cook sees what was stored before taking it, through `fetcher.fetch_image`: the page fetcher's rules (public addresses only, each redirect re-checked, time limited) with image media types and the photo byte cap. A failure leaves a note and never fails the capture. A batch import (`recipeasy-batch-import`) fetches them the same way (#250): the server and the CLI share `photo_suggestion.fetch_page_photo`, so their limits are one.
- **Saving takes the reviewed form as a recipe body**, exactly as creating a recipe does, so every recipe rule applies unchanged. In one transaction the recipe is created and the job marked saved with its draft cleared; a second save is refused (409), and a save the recipe rules refuse leaves the job in review. The job and its original stay as provenance and are deleted with the recipe.
- **Serving an original** always sends `X-Content-Type-Options: nosniff`. A page goes out as `text/plain` (with its declared charset, if that is a plain token), never as HTML, so it cannot run script on the app's origin; images and PDFs go out as their own type. Readable page text for the review comes from the extractor's HTML-to-text step (#41), and the review screen shows the original as text or an image, never as raw HTML (#44).
- **Model extraction (#45)** gets the document only as data, inside clear delimiters, with a fixed system prompt saying it is untrusted; its output is forced into a schema and validated before use; the model has no tools that act (no fetching, no database, no files); and nothing is saved without the cook's review. Details below.
- **Export and backup:** drafts and originals are not exported (a draft is unfinished work, and an original is a copy of someone else's page or book that a shared export would pass on); the recipe's source URL is. Backups copy the whole data dir, so jobs in review and originals are backed up.

**Saving a draft as a variant** *(#275; backend and API, no screen yet)*

A draft that is a variant of another recipe (a card with a base and its variants, a page that is a known recipe with changes) can be saved as a variant of it rather than as a recipe of its own. Patch format v1 is used as it is (ADR-0003); there is no schema change.

- **Proposal** (`POST /api/imports/{id}/variant-proposal`, `{base_recipe_id}` or `{base_import_id}`): a pure comparison (`domain/variant_proposal.py`) of the base with the draft as the review would save it gives the operations, how each line and step was paired, and the problems. It writes nothing. With no base given, the draft's `variant_of_import` is the base: its recipe once saved, else its draft.
- **Reading the draft.** A line is compared only as the review could save it: a line kept unparsed, one naming no ingredient or recipe yet, one with a part read *low* and not checked, or one whose amount text cannot be read is a **problem**, left out and reported, never guessed (rule 7). A base line whose ingredient has the name of such a line is kept, not removed: removing it would be a guess. A step with no text is left out; one with a low part is kept and reported. A portion typed in the draft is read against its line, as saving reads it.
- **Pairing lines.** Lines pair by ingredient id (or sub-recipe id) in the same group, in order: *certain*. Then the same ingredient in another group, when it is the one candidate both ways: a *guess*. Then a **swap**: an unpaired base line and an unpaired draft line in the same group, in the same place between paired lines (the same count of unpaired lines there on both sides, taken in order) or with ingredients in the same top category, each the other's single best candidate: a guess, written as `replace_line`, so steps keep using the line. A tie is never chosen. Everything else is a `remove_line` and an `add_line`, the added line after the draft line before it.
- **A paired line** with the same amount, unit (a known unit by its name, a sub-recipe multiple as `x`), size, note, group and optional flag gives nothing; one differing only in amount gives a `rescale_line` (a range only when its low end scales by the same factor, and within the format's 0.001 to 1000); anything else a `replace_line`. A sub-recipe line choosing another variant adds a `switch_sub_variant`.
- **Pairing steps.** The same text, folded: certain. Then a word-level similarity of at least 0.6, or 0.3 in the same place between paired steps, each the other's best: a guess. A paired step whose text, time, temperature or inputs differ is a `replace_step`; the rest are `add_step` and `remove_step`. Inputs point at the base's line ids, or the ids of the lines the patch adds.
- **Silence is not a claim.** A draft step with no inputs keeps the base step's (less what the patch removes), and a time or temperature it leaves empty keeps the base's; a tag the base has and the draft lacks is kept. A draft tag the base lacks is an `add_tag` when the library has it, else a problem (a patch adds only an existing tag).
- **Metadata.** The title is the variant's name. Work and total time, complexity, measured weight and servings (a pair) are one `set_meta`, of the fields the draft gives and the base has otherwise. What v1 has no operation for (yield, extra yields, tin, description, notes, and a new order of lines or steps) is listed in `not_expressed`: the variant keeps the base's.
- **Changes only.** A model transcribes a variant beside its base as its changes only, so a draft with `variant_of_import` is compared that way by default (`draft_holds: changes_only`): what it does not list is kept, a swap pairs by category only, a line it writes without a group takes its base line's, and a new line or step with no draft line before it goes after the base's last of its group (or last), a guess.
- **Apply check.** The proposal is applied to its base as resolution applies a patch; an operation that would be stale is reported as a problem (`does_not_apply`), never saved silently.
- **Saving** (`POST /api/imports/{id}/save-as-variant`, `{base_recipe_id, name, operations}`): the cook's operations (the proposal, possibly edited) go through the variant path every variant takes, every rule applying, and in the same transaction the import is marked saved. A saved job links to a recipe only (`import_job.recipe_id`), so it records the variant's **base**: the job and its original live as long as the base. The photo added in the review becomes the variant's own (`variant.photo`), its column on the job cleared in the same transaction; a suggested photo never taken is deleted after the commit.
- **A base still in review** (`POST /api/imports/{id}/save-with-base`, `{base_import_id, operations?, base_updated_at?}`): proposing against an import reads its draft as a **stand-in** base, whose line and step ids are worked out from the import's id and each one's place (a lowercase uuid4 from a hash), so the operations target the ids the base keeps when saved here. In one transaction the base draft is saved as a recipe under those ids (refused, 422 under `base_import`, if it has a problem or a recipe rule fails) and this import as its variant; if either fails, neither is saved. Without operations the proposal is made then and saved, refused if it has problems. With operations, `base_updated_at` names the base draft they were proposed against, and one edited since is a 409.

**Reading a page's schema.org data** *(decided in #41)*

- **What is read.** A fetched page is decoded by its byte-order mark, its declared charset, a `<meta>` charset, else UTF-8. Its schema.org Recipe is taken from JSON-LD (a single object, an array, or an `@graph`; `@id` references are followed) and, only when JSON-LD holds none, from microdata. The first Recipe with ingredients or instructions wins, else the first one. One pass of the standard library's HTML parser finds both; it builds no tree, so its time follows the page's length.
- **How it maps** into draft version 1:
  - name, description and author (into the notes, as "By …", followed by any `HowToTip`);
  - `recipeYield`: a number with a servings word ("Serves 4–6", "6 servings") is servings; a number with any other word ("24 cookies", "1.5 kg") is the yield; a bare number is servings only when nothing else is given, at medium confidence; anything else is the yield label. Each "or" after the yield ("6 cups, or enough for 30 cupcakes") and each further amount after the first ("1 loaf", "12 slices") is an **extra yield** at medium (#259), split only when every part after the first reads as an amount and a unit of at most three words, or a range of one: a range is never made a number, its text is that extra yield's note at low for the cook to set. Words before the amount ("enough for", "enough to frost", "about") are its note, and a bracket naming a tin ("(muffin tin)") its tin;
  - prep time as work time (medium: prep is the nearest schema.org has to hands-on time), total time, or prep + cook (medium) when no total is given. Only ISO 8601 durations of weeks, days, hours, minutes and seconds up to a year are read; anything else (years, months, "30 minutes") is left empty and marked low;
  - `recipeCategory` as type tags and `recipeCuisine` as cuisine tags (comma-separated values split). A value naming a derived tag (by its key or label, compared as name keys with hyphens and underscores read as spaces: "Vegan", "Gluten-Free", "dairy-free") is dropped, since diet and allergen tags are derived from the ingredients and never taken on a page's word;
  - `image` as an http(s) address in the draft's optional `image_url`, kept as text and never fetched;
  - each ingredient through the line parser (#42), its parts' confidences below high carried over. A line with any low part, or an unparsed one, must be fixed by hand before it is saved. A line ending in a colon ("For the icing:") becomes the group label of the lines after it. Each name is then matched to the catalogue (#43, below);
  - instructions as text (a line or block per step), `HowToStep`s, nested lists and `HowToSection`s, whose name heads their first step ("Icing: Beat the butter…");
  - the source is the final URL; the region is inferred from the lines, the steps and the ingredient names as the page writes them, and marked inferred.
- **A site's metric option.** A page whose recipe plugin offers its amounts in a second unit system is drafted in the metric one, with no setting (metric is the default). Only WP Recipe Maker is read: its JSON-LD gives the site's default system, its `window.wprm_recipes` script each ingredient's amount in the others (`converted`). The metric system is the one whose unit button is labelled "Metric", else the only one whose units are metric; a site that is metric by default is left as it is. Each plugin ingredient must match the line in its place (the same count; the line starts with the ingredient's amount and unit and holds its name); a matched line is redrafted from the metric amount and unit plus the rest of its text, its text as written kept for the review, and a line with no metric amount keeps its own. Anything uncertain leaves every line as the page writes it, never part converted, and the notes say why; where lines were converted, the notes say the amounts are the site's. The script is never run: the object after `wprm_recipes =` is read as JSON (1 MiB, 20 recipes, 500 ingredients), and a metric amount or unit is used only if it is plainly one. The region is still inferred from the lines as the page writes them.
- **Untrusted.** Every string has its markup removed and its entities decoded, is cleaned like any draft string and is cut to its field's limit (a cut field is marked low); nothing a page names is fetched. JSON-LD is read up to 50 blocks and 2 MiB a page (a block past that is dropped, not cut), its walk up to depth 32 and 20 000 values; instructions up to depth 32 and 20 000 entries, a node already on the path (an `@id` cycle) skipped; microdata up to 256 nested elements, 1 000 items and 500 000 collected characters a page, with HTML's implied end tags (an unclosed `<li>` or `<p>`) honoured. Escaped markup (`&lt;p&gt;`) is removed as markup too. A block that is not JSON is skipped. A draft still over the 1 MiB limit is kept as raw text, as any extractor's output that fails validation.
- **No Recipe data:** the page's readable text is read instead, as typed text is (below). Only when that finds no ingredient list does the job keep no draft, with the reason in its problem, for the cook to fill in by hand (or, later, model extraction, #45). Should an extractor itself fail, the job is kept the same way, with a reason, rather than the capture failing.
- **Readable text.** `GET /api/imports/{id}/text` gives a page's title and body as plain text, without markup, scripts or styles (and typed text as typed), for the review to show beside the form.

**Model extraction** *(decided in #45; built)*

- **When.** Only when the cook asks (`POST /api/imports/{id}/extract`), one extraction at a time on the server, inside the request; never on capture. Any import in review can be read; one with a draft, or raw output, only with `replace` (the review asks first, as it throws away edits). PDFs and photos are its main use; a page or typed text whose text draft found nothing is the fallback.
- **Which model** is configuration (`RECIPEASY_EXTRACT_PROVIDER`): `none` (the default: off, imports work exactly as without it), a cloud model (`anthropic`), or a local one (`ollama`: Ollama's chat endpoint on a loopback address only, with the schema as its structured `format`, photos and text only, a PDF refused unsent, a time limit and size caps instead of cost caps). The provider is an interface in the domain layer (`domain/extractor.py`) with its transport injected, so every provider is tested over a fake transport.
- **What is sent**: the original exactly, and nothing else. A photo as stored (re-encoded, metadata stripped), a PDF as uploaded (with whatever metadata it carries, such as an author or the program that made it: the app never opens a PDF to strip it; one too long for a request, over 100 pages or `RECIPEASY_MODEL_MAX_INPUT_TOKENS`, goes to a paid model in parts, split by pypdf in a separate process with a time limit, and memory and CPU limits on POSIX, each part sharing its edge page with the next, at most 50 parts, counted and capped together, and the recipes joined in page order, the two copies of a recipe on a shared page kept once), a page's readable text (its title and body, never its markup) or the typed text, both cleaned like a draft's strings and wrapped by `document_for` itself inside `<document>` delimiters nothing in it can close (invisible format characters dropped, look-alike brackets escaped). With it go only the fixed system prompt, the fixed instruction and the reply's JSON schema. No other recipe, catalogue entry or setting.
- **The model only transcribes.** It returns `{"recipes": [...]}` (`domain/model_draft.py`): per recipe, its fields as written (title, description, yield and servings text, times in minutes, tin size, notes), ingredient lines as text in groups, steps as text, and `unsure`, the paths of what it could not read clearly. A variant is `kind: variant` with `variant_of` (its base's index) and its differences from the base as `changes`; a recipe cut off at the document's edge says so (`starts_before_document`, `continues_after_document`), for joining page ranges. It never gives an ingredient, a quantity number, a tag, a source or a picture.
- **Validated before use** (rule 8): unknown fields and wrong types refuse the reply; at most 50 recipes, 50 groups and 500 lines a recipe, 200 steps, 100 changes, 500 unsure paths, and 1 MiB in all; strings are cleaned like any draft's. A refused reply is kept as raw text with its first problem. Text in a field that reads like an instruction stays text.
- **Our code structures it** (rule 7): each line goes through the line parser (#42) and matching (#43), the steps through step suggestions (#46), yield and servings through the schema.org yield reader (#41), and the region through our inference, marked inferred. Every field the model filled is at most *medium*, one it listed as unsure *low*, and a line's parts take the lower of that and the parser's level. A text cut to fit its field is *low*.
- **Several recipes, several imports.** The first fills the job that was read; each further one gets a sibling job sharing the same original file (`extracted_from`, migration 0021, which also drops the original's uniqueness). A sibling is not listed as a duplicate. A file is deleted only with the last job using it. A variant's draft names its base's job (`variant_of_import`) and keeps its `variant_changes` as text; the cook can save it as a real variant of that base (#275, below). A line whose name is a sibling's title, or an existing recipe's title or alias (#268; compared as matching folds names), is offered it (`recipe_offers`, at most five), never linked: exact title matches first, then exact alias matches, then loose matches of either (a leading "the" or "recipe", a trailing "recipe", a possessive), each recipe once. A line "1 Recipe Chocolate Cake" is offered "Chocolate Buttermilk Cake" when that recipe has the alias "Chocolate Cake". Re-reading a job with `replace` discards the siblings it made that are still in review.
- **The button** (web): the review names the model, where the original goes (or "runs on this PC"), the likely cost from `GET /api/imports/{id}/extract/estimate` (worked out locally from the original's size and pages; nothing is sent) and the month's spend; re-reading asks before replacing the draft, and the form is rebuilt from the new draft. Settings shows the model and the month's spend (`GET /api/model-usage`).
- **Logged per call**: the import's id, the provider and model, the outcome, the token counts and the number of recipes; never the document or the reply (a bug reading a reply logs its exception's type and frames, not its message).
- **A sibling is read through its original import**: extracting a sibling is refused (409 `is_sibling`); once the original import is discarded, the sibling stands alone and can be read again, which reads the whole file and may draft its other recipes again.
- **What each job records**: `model_outcome` (`ok`, `invalid_output`, `no_recipe`, `refused`, `truncated`) and when, so a batch never sends a document twice by accident. A call that failed (unreachable, busy, key refused) changes nothing on the job and answers 502 or 503 with the reason; a document the provider will not take is refused (422) unsent.
- **The cloud's cost caps** (`services/model_budget.py`, migration 0023's `model_usage` ledger): a monthly cap, a per-import cap and an input-token cap, in `.env`. Each call's exact input is counted (free), then its worst case (a full reply, and the named fallback model's too) is reserved in the same write transaction as the cap check, so the server and a batch run never pass a cap together; after the reply it is settled at its usage, or kept at the reservation when that cannot be known (a time-out, a crash, a fallback answer). A local model has no caps. `docs/model-extraction.md` is the user's account of all this.

**Reading a recipe from plain text** *(decided in #173)*

Typed or pasted text, and the readable text of a page with no schema.org data, are read into a draft by rules, with no model call. The text is data, never instructions.

- **Ingredients** are found in blocks:
  - after an ingredients heading (Ingredients, מצרכים, רכיבים, חומרים), or
  - after a short colon line with no digit ("For the icing:", "לקרם:") that is followed by a line with an amount.
  - A colon line inside a block starts a new group, labelled by it; Hebrew's leading ל ("for") is dropped before a word naming a part of a dish, so "לפבלובה:" is "פבלובה", but "לימון:" stays as written: a label has no confidence to flag a wrong cut.
  - A block runs while its lines have an amount (a number, an amount word or "to taste"). A line without one is kept only between two that have one ("zest of 1 lemon").
  - A line counting time, money or readers ("24 minutes", "22 שקלים", "11.4K views") has no amount here, so it starts no block.
- **The method** comes after a method heading (Method, Instructions, Directions, אופן ההכנה, הוראות הכנה …) that follows the ingredients. A recipe of parts may give each its own method after its own ingredients; each such section is read, in order.
  - Numbered steps are read in order from 1. A line between two numbered steps joins the one before. Nothing after the last is read.
  - Otherwise each line that reads as a sentence (it ends in a stop or has four words or more) is a step, up to the first that does not.
  - A part's colon sub-heading is passed over, and numbering may restart at 1 after one. A notes or tips heading ends the method. Another colon heading under the method ("Storage:") is taken for a part, so its sentences become steps, marked medium like every step.
  - With no method heading, the lines straight after the last ingredient are read more strictly: each must end in a stop and have four words or more, up to 30 steps.
- **The title** is the page's first `<h1>`, else its `<title>`. For typed text, it is the nearest line before the first ingredient that is short, with no digit, no heading and no closing stop, so a date or a view count is passed over.
- **Unsure by construction.** Every field filled is marked medium, or low where the line parser says low or a step was cut to fit. The region is inferred as for schema.org data, and marked.
- **Matching and step suggestions.** Lines are matched to the catalogue (#43) and steps get suggested inputs (#46), as for a schema.org draft.
- **No ingredient block** gives no draft, and the job's problem says so.
- **Not read:** a method written before the ingredients. The cook adds it from the original beside the form.
- **Bounded.** At most 200 000 characters and 3 000 non-blank lines are read. Only lines of 200 characters or less are parsed as ingredients or headings. A test holds hostile inputs to a time bound.

**Matching ingredients to the catalogue** *(decided in #43)*

- **When.** Right after a page's draft is extracted, every parsed line that names an ingredient and has none chosen is matched against the catalogue as it is then; unparsed lines and sub-recipe lines are left alone. A draft the cook edits is not re-matched. The matcher is pure domain code (`domain/ingredient_matching.py`) over the catalogue's ids, names and aliases; the repository only reads them.
- **Tiers.** The first tier that finds anything decides:
  1. the same name key as a name or alias: *high*;
  2. the same once spelling is folded: apostrophes removed, other punctuation read as a space, and the last word's English plural or singular taken as the same word (`-s`, `-es` after s, x, z, ch, sh or o, `-ies`/`-y`, `-ves`/`-f`; on both sides, so a catalogue's "Bitters" also takes "bitter"): *high*. This is how "eggs" finds Egg without a stored plural (#124);
  3. the same once marks are dropped too (accents, Hebrew niqqud): *medium*, since "rose" may not be Rosé;
  4. the same once harmless modifiers are left out of the line's name (never the catalogue's), first preparation words (chopped, diced, sliced, grated, melted, softened, sifted, beaten, cubed, halved, quartered, peeled, pitted, cooled, finely, roughly, coarsely, thinly, lightly, firmly, loosely, packed, freshly), then ripeness and size words (ripe, large, small, jumbo): *medium*, highlighted for review. Preparation words go first so "chopped fresh thyme" finds Fresh thyme.
- **Words that are not harmless** (unsalted, salted, ground, minced (British for ground), dried, whole, toasted, crushed, frozen, fresh (fresh pasta and fresh yeast are other products), medium (medium-dry sherry), …) are never left out: whether "unsalted butter" is Butter is the catalogue's to say, with an alias (the seed's Butter has one) or an ingredient of its own.
- **Never guessed** (rule 7). A tier that finds two or more ingredients ("pate" folds to both Pâte and Pâté) matches none of them. Below the tiers, ingredients whose name or an alias is only similar, by trigram Dice score (each word padded as `"  word "`, at least 0.4), are offered as candidates with their score, at most five, best first: a suggestion, never a match. An unmatched line's ingredient confidence is *low*; a match is no surer than the line's parsed name.
- **New ingredients** are proposed, never created: an unmatched name proposes its own text, harmless modifiers left out and capitalised ("chopped dragonfruit" → "Dragonfruit"), for the cook to accept or change in the review.
- **In the draft** (version 1, new optional fields): `ingredient_id` for a match, the line's `confidence.ingredient` (*medium* or *low*; none is high), `candidates` (`ingredient_id` and `score`, at most five) and `new_ingredient_name`. Reading a draft drops a candidate whose ingredient has since been deleted, and a deleted match reads as unmatched, *low*.
- **Bounded.** A name over 200 characters (or over 400 once folded) is not read. Scoring visits only catalogue names sharing a trigram with the name; a draft of 500 hostile 200-character names against 6 000 names and aliases matches in about 1.5 s. Should matching fail, or leave a draft that no longer validates (matching adds to every line of a draft that may be near 1 MiB), the draft is kept unmatched.
- **Hebrew names** (#181, migration 0019). The seed catalogue carries Hebrew aliases for common baking ingredients, singular and plural where a recipe counts them (ביצה/ביצים, חלבון/חלבונים, חלמון/חלמונים, סוכר, קמח, קורנפלור, קמח תפו"א, שמנת מתוקה, חמאה, שוקולד מריר, אבקת אפייה, סודה לשתייה, מלח, תמצית וניל, מיץ לימון, דבש, סילאן, …), and two ingredients Hebrew baking needs: potato starch and date syrup, with no density (no cited source gives a volume portion). Like 0004, the migration yields to the cook's own names, and the import's seed catch-up adds them to an export from before it.
- **Corrections as aliases** (#177). When the cook picks a different ingredient for a line than the one matched (or picks one where none matched), the review offers "Remember '<line name>' as <ingredient>": a checkbox, off by default, never done silently, shown only when the ingredient does not already answer to that name (compared by the server's name key), and ticked for one ingredient only: picking another leaves the new offer unticked. Ticked aliases are saved when the recipe is saved, first, through the ordinary ingredient update (`PUT /api/ingredients/{id}`, the stored ingredient with the alias added), so the server's checks apply unchanged: a name that is another ingredient's name, alias or plural is refused, the reason shown beside the line, and the recipe is not saved until the cook unticks it or picks another ingredient. An alias the ingredient already has is not sent again, and one saved for a recipe that is then refused is taken back (or, if that fails, the cook is told it was kept).
- **Hebrew plurals** (#179). Tier 2 also reads a Hebrew last word's regular plural endings, on both sides, for matching only (never for display), and a match found only that way is *medium*, for the cook to check, since a rule this blunt can turn an irregular plural into another word: ים comes off, the letter left taking its final form (תפוחים is תפוח, לימונים is לימון), and ות becomes ה (עגבניות is עגבניה) (`inflection.hebrew_singulars`). Conservative: only a word of Hebrew letters alone and of four letters or more, so a short word whose "ending" is most of it is never folded (מים is water; תות, a strawberry, never becomes תה, tea). A known irregular plural that the rule would turn into another kitchen word is never folded (פירות, fruit, is not פירה, mashed potatoes). Other irregular plurals (ביצים of ביצה) still need a stored plural or alias. Never guessed (rule 7): a Hebrew name that a fold joins to an ingredient other than the one its spelling finds matches neither, even if it is that one's name exactly, and both are offered. Names that differ only in punctuation are not joined by this check. Step-input suggestions read the same folds, also as *medium*. A joined prefix (ו, ה, ב, ל) is still not split off.

**Suggesting step inputs** *(decided in #46)*

- **When.** Right after matching, every step of a page's draft is read for the lines it names. Pure domain code (`domain/step_inputs.py`) over the draft's lines and the matched ingredients' names and aliases. A draft the cook edits is not re-read. Should suggesting fail, or leave a draft that no longer validates, the steps are kept without suggestions.
- **Names.** A line answers to its parsed name and its matched ingredient's name and aliases (*high*), compared as matching folds them (case, punctuation, accents, the last word's plural or singular), and less surely (*medium*) to that name without harmless modifiers ("walnuts" for "finely chopped walnuts") or to its last word alone ("sugar" for caster sugar), unless that word names something a recipe makes (mixture, batter, dough, filling, sauce, wash, glaze, syrup, paste, …: "soy sauce" is never "the sauce"). A name taken less surely counts only right after a determiner, a linking word, an amount or unit, a harmless modifier, or the sentence's first word: "lemon juice" is not the orange juice, "cocoa powder" not the baking powder. At each place in the text the longest name wins, so "brown sugar" is not also "sugar".
- **Never guessed** (rule 7). A name two or more lines answer to (two sugars, or the cake's sugar and the icing's) is a choice between them, *low*, for the cook to pick one or none; more than five is no suggestion. A name that starts a sentence, or is followed by "the", "a", "an" or "your" with no determiner before it, is read as a verb ("Butter and flour a tin", "cream the butter", but not "add the eggs a little at a time"); one followed by a word for a made thing ("the egg mixture", "the egg wash") describes that thing. Neither is suggested.
- **Portions.** A fraction is suggested as the input's portion only when it stands right before the name, with at most harmless modifiers between: "half the butter", "half of the softened butter", "a third of the sugar", "¼ of the milk" (½, ⅓, ⅔, ¼, ¾; hyphenated words and the fraction slash too: "two-thirds", "1⁄2"). "The remaining butter", "the other half of", an amount ("2 tbsp of the butter"), or a line named twice in the step ("half the butter … then the rest", also through a name it shares with another line) suggest the line with no portion: the whole, or whatever is left.
- **Not suggested: an earlier step's output.** "Add to the egg mixture" names no step, and which step made it cannot be read reliably from the words, so step-to-step inputs are left to the cook.
- **In the draft** (version 1, a new optional field): each step's `suggested_inputs`, at most 100, each with `lines` (indexes into the draft's lines, one to five, distinct, each one the draft has), `mention` (the words that named it), `portion` (one of the fractions above, or null) and `confidence`.
- **In the review.** Each step shows its suggestions as chips under it; tapping one makes the line an input of the step, with the suggested fraction as its "how much" unless one is typed, exactly as ticking it would, so saving sends it in the same recipe body. × drops one, "Skip all suggestions" drops them all, and a step with none confirmed saves as plain text. A suggestion goes once tapped; otherwise it loses each line that is already an input of the step or that the cook removed, and goes when none is left. Focus moves to the next chip, or to the step's "Uses".
- **Bounded.** One pass over each step's words, looking up only names that start with the word at hand (at most eight words long); a fraction is looked for in at most 120 characters before a name. A draft of near 1 MiB of hostile step text against 500 lines is read in under a second.


## Stack options

Recommended starting point: SQLite, a Python backend, and a small installable web front end, hosted either at home behind a private network or on a small server. *(Decided: option A — see ADR-0001.)*

**Database**

| Option | For | Against |
| --- | --- | --- |
| SQLite (chosen) | One file; built-in full-text search (FTS5) and JSON; trivial to back up and move | One writer at a time, which does not matter for one user |
| Postgres | Richer types and search; easier to grow to several users | A server to run, patch, and back up |

**Application**

| Option | For | Against |
| --- | --- | --- |
| A. Python API (FastAPI) + separate web front end (React; see ADR-0001) — **chosen** | Domain logic in Python, where the scraping, unit, and model libraries are strongest; front end can work offline | Two codebases and two languages |
| B. Python, server-rendered (Django + HTMX) | One codebase; Django's admin gives a data-entry interface for free; least front-end work | Offline use and rich editors (patches, step graph) are harder |
| C. TypeScript throughout (SvelteKit or Next.js) | One language for everything; best installable-app and offline support | Import and unit libraries are thinner than Python's |
| D. Backend-in-a-box (PocketBase) | Login, file storage, and admin interface out of the box | Patch resolution and derived tags fit poorly in its hook model; still on 0.x and its GitHub repository showed as archived on 26 Oct 2026, so check its status first ([releases](https://github.com/pocketbase/pocketbase/releases)) |

**Hosting**

| Option | For | Against |
| --- | --- | --- |
| Home machine (mini PC, NAS, Raspberry Pi) on a private network such as Tailscale (**chosen**: ADR-0004, ADR-0005) | Nothing exposed to the internet; no monthly fee | Needs an always-on device; the phone must be on the private network |
| Small rented server with automatic HTTPS (e.g. Caddy) | Reachable from anywhere | You maintain and patch it; login must be solid |
| Managed app platform | Least maintenance | Monthly cost; needs a persistent disk for SQLite |

**Supporting pieces**

- Import: a schema.org reader for websites and a rule-based reader for plain text (built, #41, #173); a vision-capable model API for PDFs, photos and pages neither reads (planned, #45).
- Units: a small own table of fixed factors (`recipeasy.domain.units`) plus the app's own density table; `pint` was evaluated and not needed (see #15).
- Backup: a nightly copy using SQLite's backup command plus the files (chosen in #48 over Litestream, which covers only the database and doesn't support Windows).
- Photos and original import files: stored on disk beside the database and included in backups.

## Security, backup, and safety

The app is private by default, treats everything it imports as untrusted, and never makes a diet or allergen claim it cannot support.

**Access**

- **Reach:** only from the host itself (plain HTTP on `127.0.0.1`) and over HTTPS through Tailscale, from devices on the tailnet, at home or away; nothing is exposed to the internet (ADR-0004, ADR-0005). The mkcert fallback serves HTTPS on the home network instead, with no Tailscale ([`docs/deploy.md`](../deploy.md)).
- **Accounts (#47, built).** Before anyone else gets access, the owner creates accounts; there is no public sign-up.
  - **The Users page** (`/users`, from Settings; owners only, `/api/users`) lists every account with its role, the devices signed in now and when one was last used, never a hash. An owner can create an account, make it owner or reader, disable or enable it, reset its password, or delete it. Disabling, a reset or a deletion ends every session of that account at once (an owner resetting their own keeps the device doing it). A role change applies from the account's next request. The last enabled owner can be neither demoted, disabled nor deleted (409), checked inside the change's transaction, so the app can always be managed from the web; the terminal (`recipeasy-user`) stays the way back in regardless. While there are no accounts the routes refuse every change (409): every request then counts as an owner's, so otherwise anyone on the network could make the first account, and Settings doesn't offer the page.
  - **No account, no login.** While the `app_user` table is empty, every route answers without a session, as before: the tailnet is the access control while there is one user. The first owner is created only on the server's terminal (`recipeasy-user add --owner`), never over the network, so nobody on the network can claim an empty install. From the next request on, every `/api` route needs a session. `RECIPEASY_REQUIRE_LOGIN=1` refuses to start with no account, and refuses every request if the accounts vanish, so a lost table fails closed. Start-up logs which mode is active.
  - **Two roles:** *owner* (everything: recipes, catalogue, imports and the URL fetcher, settings, export and import, backups, accounts) and *reader* (read and search everything, photos and shopping lists included, the offline copy, and their own password). One shared library, not one per person. Every route declares `Owner`, `Reader` or `Public` (sign-in, the session's state, the health check); a test walks the route table and fails on a route with none, and calls every route as nobody, a reader and the owner.
  - **Passwords:** argon2id (argon2-cffi, RFC 9106's low-memory profile: 64 MiB, t=3, p=4), 12 to 256 characters, no composition rules, not the username. An old hash is rehashed on sign-in. An unknown name costs a dummy verification and gets the same 401 as a wrong password. Sign-in is rate-limited in memory by name and by client address: after 5 failures in 15 minutes each further attempt waits double the last (30 s up to 15 minutes), answered 429 with `Retry-After` before any password is checked. A forgotten password is reset on the terminal (`recipeasy-user passwd`); there is no email.
  - **Sessions:** a random 32-byte token in the cookie `__Host-recipeasy_session` (`Secure; HttpOnly; SameSite=Lax; Path=/`, no `Domain`), stored only as its sha256, so a copied database or backup can't be replayed. A new token on every sign-in (a planted cookie is ended, never adopted). 30 days from the last use (written at most hourly), 180 days at most. Signing out deletes it; changing your password ends your other sessions; a reset on the terminal ends them all.
  - **CSRF:** every write (anything but GET, HEAD, OPTIONS) must be same-origin (`Sec-Fetch-Site` same-origin or absent, `Origin` absent or the server's own scheme, host and port) and carry the session's token in `X-CSRF-Token`, compared in constant time. SameSite=Lax alone would let a sibling site on the network post a multipart form. Sign-in checks the origin too. GET routes never change the library.
  - **HTTPS:** a password is accepted only over HTTPS or from the host itself. Behind `tailscale serve` the app trusts `X-Forwarded-Proto` from localhost only. On the host's own `http://127.0.0.1`, Chromium and Firefox keep a `__Host-`/Secure cookie, since they count localhost as a secure context (checked on Chromium 145 and Firefox 146); Safari doesn't, which only matters on a Mac host.
  - **Not exported:** accounts and sessions belong to one install, and an export (#49) is meant to be shared or restored anywhere, so it never carries them and an import leaves the target's accounts as they are. Backups (#48) copy the whole database, hashes included, so a restore brings the accounts back.
  - **On the device (web):** a signed-out device shows only the sign-in page; a reader sees no control that changes anything, and owner-only pages say so. The generated API client sends the CSRF token on every write (refetching it once if refused) and treats a 401 as signed out.
    - The offline copy is the server's data held for whoever is signed in. It is deleted on sign-out here, at the first answer saying the session ended or was revoked (so a disabled account or a reset password wipes a lost phone once it next reaches the server), and when a different account signs in. A device that stays offline keeps its copy until then; the cached reads are the same shared library for every account, so nothing crosses between accounts.
    - Local drafts belong to the account that wrote them (`userId`; drafts from before accounts, to the owners). Signing out deletes the account's drafts, after a warning naming how many are not uploaded. A session that ends on its own keeps them, hidden, for when that account signs in again, rather than lose typed work to an expiry. Signing out needs the server: the HttpOnly cookie can only be cleared by it.
    - A session that ends on its own (a 401 mid-edit) keeps the app's screens mounted, hidden and inert, behind the sign-in page, so the same account signing in again finds its half-typed edit; signing out here, or another account signing in, drops them (and the in-memory answers, and the shopping list's chosen recipes). A sign-in or sign-out in another tab or the installed app's window follows in this one (the `storage` event). A CSRF retry is never sent as a different account than the one that typed it.
  - Passkeys are a later issue.

**Imported content**

- Imported text is stored as plain text or sanitised markup, never rendered as raw HTML.
- The URL fetcher only requests public web addresses, with size and time limits, so it cannot be pointed at devices on the home network.
- Uploaded files are checked for type and size and are never executed.
- Text inside an imported page or PDF is treated as data for extraction, not as instructions to the model.

**Backup and export**

- Automatic backups of the database, photos, and import originals to a second location (the whole data dir). Built in #48: the running app takes a nightly snapshot (SQLite's online backup plus a copy of the files, unchanged files hard-linked from the previous snapshot) into `RECIPEASY_BACKUP_DIR` on a second drive, keeps 7 daily, 4 weekly and 12 monthly, and shows any failure in a banner. Status lives in `backup-status.json` in the data dir, not the database, so it reads even when the database can't. How to set it up and restore: [`docs/backup.md`](../backup.md).
- An off-site copy (decided on #48): each verified snapshot is uploaded with restic (encrypted, deduplicated) to Google Drive through rclone, with the same retention (`forget --prune`) and a weekly `restic check`; its failures show in the same banner. Settings `RECIPEASY_OFFSITE_REPO` and `RECIPEASY_OFFSITE_PASSWORD_FILE`; restic reads the password from the file, so it never passes through the app.
- A restore is tested when the backup is first set up, and again on every backup: each snapshot is restored into a temp folder and checked (file hashes, integrity, migrations, counts) before it counts. `recipeasy-restore` restores only into a new or empty folder, or moves the current one aside.
- A photo or original deleted while a backup copies the files is deleted only once the copy is done (the delete itself returns at once), so a snapshot never refers to a file deleted under it.
- One-click export of all recipes to JSON, plus readable Markdown, so the data outlives the app. Import drafts and originals are not exported; backups cover them.
- **Export (#49).** `GET /api/export` (and `recipeasy-export`) writes one zip: `recipeasy.json`, every recipe, variant, ingredient, category, manual tag and setting field for field as stored, with their stable ids, and the photos it refers to. Its format has its own version (now 1) and is documented in [`docs/export-format.md`](../export-format.md). Derived data (resolved recipes, derived tags, the search index, name keys) and the reference tables are left out. It also holds every recipe and named variant as Markdown to read (`markdown/`), with no derived diet or allergen tags, which a file could not keep current. Everything is read in one snapshot, and an export whose photo file is missing fails rather than produce one that cannot be restored.
- **Import of an export (#49).** `POST /api/export/import` (and `recipeasy-import`) restores an export into a library with no recipes, variants, tags or import jobs: a restore, not a merge. The export's catalogue replaces the target's (the cook's edits and deletions of seeded entries survive), with a seed catch-up re-applying any catalogue seeded by a migration newer than the export. The zip is untrusted: only `recipeasy.json` and the photos it lists are read, each with a byte cap; entry names are never paths (photos get new server-chosen names); each photo's size and SHA-256 must match and it must pass the upload's image checks; the document is checked whole (types, ids, references, names, cycles, the save rules) before one transaction writes it. Normalised quantities, variant statuses and the resolved recipes are worked out again, never read from the file. An older format is upgraded one version at a time; a newer one is refused. A migration that changes what stored data means ships an export upgrade step, checked by frozen fixtures imported on every build.

**Food safety**

- Diet and allergen tags are derived, never read "yes" when data is missing, and are hidden on variants that need review.
- Imports are reviewed against the original before saving.
- The app states that derived tags depend on how ingredients are classified, report what a recipe can be with suitable products, and leave checking the brand (and traces) to the cook.

## Recipe flow chart

Built in #52: the Cooking for Engineers chart, a second view of the step model with no new data, which is why steps record their inputs from the start. It is picked under *View* on a recipe or variant page (*Flow chart*, kept in the URL).

- Ingredients are the rows, in the order they are first used.
- Each step is a cell spanning the rows it combines; a step that uses an earlier step's output sits to its right.
- Oven temperature and time come from the step's own fields.
- A sub-recipe appears as one row that opens into its own ingredients and steps (or its lines and written method, when its steps record no inputs).
- A second use of a line or step ("the rest of the milk", "½ of step 1") gets a row of its own, and the first use says which later steps take some too.
- Recipes whose steps have no inputs recorded show the written method only.
- Quantities in the chart use the same conversion, scaling, units and flags as the rest of the app. On a phone the chart scrolls sideways with the ingredient column fixed.

## Offline copy and local drafts

Decided in #9; built in #51 (the offline copy) and #106 (revisions, the conflict screen and local drafts). Both live on the device, in the installed web app's service worker caches and browser storage, never on the server, so they need the HTTPS of ADR-0005 (or the mkcert fallback). The terms are in [`CONTEXT.md`](../../CONTEXT.md): offline copy, kept page, local draft, revision, conflict.

**Offline copy (#51)**

- The device keeps the app shell, the recipe list, and every recipe's and variant's default view (unscaled, in the device's units; past 500 recipes, the most recently changed). Recipes the cook pins (up to 20) or viewed recently (the last 10) also keep their photos and the scale last used.
- It refreshes on start, when the server is back or the cook returns to the app (at most every 15 minutes), 30 seconds after the last of a run of saved changes, and when the units change; a refresh drops what the server no longer has. A banner says when the app is offline and how old the copy is.
- Offline nothing is saved to the server: *New recipe* and *Edit* open a local draft instead (below), and setting a region or deleting a variant waits for the server. Other units, and scales the copy does not hold, need the server too. It never holds import originals, settings or search.
- A new version of the app never reloads the page under an open editor.

**Revisions and conflicts (#106)**

- Each recipe has a revision, one more with each write to its own data. A save, a region change or a photo change may send the revision it expects, and is refused with a 409 carrying the recipe as it is now if the recipe has moved on. `POST /api/recipes` takes an id the client minted, so a retried create is never stored twice.
- A refused save shows the conflict screen: each changed field as it was, in the edit and on the server now. The cook edits on top of the server's version, saves theirs over it, or keeps the server's. Nothing merges on its own.

**Local drafts (#106)**

- Offline, *New recipe* and *Edit* open a local draft, kept in the device's IndexedDB as the cook types and marked on every screen as not saved; an editor open when the connection drops offers to keep its work as one. Photos and step photos (each up to 10 MiB) are kept with it.
- The Drafts page lists them and uploads one only when the cook presses Upload, whenever the server answers (at home or, through Tailscale, away). A new recipe is created under its device-minted id; an edit is saved only at the revision it started from, else it shows the conflict screen. Photos upload after the recipe. A draft the server refuses keeps its errors beside the inputs; one whose recipe was deleted can be kept as a new recipe.

## Open questions and build phases

The build runs in five phases, each usable on its own. Open questions are tracked as decision issues under #1; phases are #2–#6.

**Open questions**

- [x] Which language is most comfortable: Python, TypeScript, or either? → Python (ADR-0001)
- [x] Is there an always-on device at home, or should this run on a rented server? (#8) → at home: the author's PC or a Raspberry Pi (ADR-0004), reached over HTTPS through Tailscale, from home or away, with plain HTTP on the host itself and an mkcert fallback that needs no Tailscale (#50, ADR-0005)
- [x] Does it need to work offline in the kitchen, or is a connection always available? (#9) → yes: the app and all recipes open offline (#51); a recipe written or edited offline is kept as a local draft on the device and uploaded by hand once the server answers, refused with a conflict view if the recipe was saved since (#106); see [Offline copy and local drafts](#offline-copy-and-local-drafts)
- [x] Is anyone else going to use it, even read-only? (#10) → not for now: one user, from a PC and a phone. Later, a few accounts the owner creates, as owner or reader, behind a login (#47: built; see [Access](#security-backup-and-safety))
- [x] Which diet and allergen tags matter enough to derive automatically? (#11) → see [Derived tags](#derived-tags)
- [x] Should a variant be able to build on another variant? (#12) → not for now: a variant patches a base only (ADR-0003)
- [x] Front end: SvelteKit or React? (#7) — **React** (TypeScript, Vite); see ADR-0001.

**Build phases**

1. **Core.** Data model, manual entry, unit conversion, scaling, and the recipe view on phone and computer.
2. **Composition and variants.** Sub-recipe lines, patches, resolution, and stale-patch handling.
3. **Search.** Resolved table, derived tags, full-text search, and filters.
4. **Import.** Websites first, then PDFs and photos, with the review screen.
5. **Hardening and extras.** Backups (#48), export (#49), the offline copy and local drafts (#51, #106), home deployment over Tailscale (#50), the flow chart (#52) and accounts with sign-in (#47) are built.
