# Domain glossary

Use these terms, exactly, in code, tests, issues and UI copy. Update this file the moment a term
is settled or sharpened.

| Term | Meaning |
|---|---|
| **Recipe** | A stored, editable recipe: title, yield, ingredient lines, steps, tags, metadata. Also called the *base* when it has variants. |
| **Yield** | What a recipe makes: a quantity + unit (`1 kg`, `24 cookies`) or a label. Composition and scaling depend on it. |
| **Ingredient line** | One line of a recipe: the quantity and unit as entered, the normalised quantity, and *either* an ingredient *or* a sub-recipe. Has a stable id. Typed quantity text that reads as a number or range must agree with the quantity (a range ends at it), or, in text that is no range and holds one bracketed amount, give it as that amount in the line's unit ("1 stick (113 g)" stored as 113 g, a **dual unit**). A bracketed amount comparable with the line's unit must agree with it, within 10 % across units since printed conversions are rounded ("2 cups (475 ml)" stored as 2 cups is fine; "(113 g)" stored as 200 g is stale); free text ("a pinch") is kept as is. A number typed with no quantity is a missing quantity. |
| **Ingredient** | A shared catalogue entry (butter, flour) with aliases, density, weight per item, category, and diet/allergen flags. |
| **Stable id** | The id of a recipe, ingredient line, step, ingredient, category or tag: a lowercase uuid4 minted by the app, never reused, unchanged by reordering, edits, export or import. Patches and step inputs point at it. Order is a separate `position`. |
| **Name key** | The form names are compared and de-duplicated by: NFKC, invisible format characters (zero-width space, soft hyphen, BOM, …) dropped, then casefold, then trimmed with whitespace collapsed (`  CRÈME ` and `Crème` share one). One domain function computes it for every lookup. |
| **Flag** | A diet/allergen property an ingredient may have (`gluten`, `animal_derived`, `chametz`; the list is in the design doc's Derived tags section), recorded as *yes* or *no*. No recorded value means **unknown** — never *no* — and a new flag starts unknown for every ingredient. |
| **Leavening** | An ingredient that makes a dough or batter rise (baking soda, baking powder). Set once on the catalogue ingredient as yes/no, defaulting to no. It is not a flag, because "not a leavening" is a safe default. Scaling flags leavening lines because they don't scale linearly. |
| **Tin size** | Free text on a recipe naming the tin or pan it is made in ("23 cm round"). Scaling flags it for review whenever the factor is not 1. |
| **Item size** | The size of a counted item on a line: `s`, `m`, `l`, `xl`, or `each` for unsized items (a garlic clove). An ingredient has a weight per item size and may have a default size; a line with no size uses that default, else `each`. A missing weight is reported, never guessed. |
| **Sub-recipe** | A recipe used as an ingredient line of another recipe, optionally naming one of its variants (which must be a variant of that recipe). Scaling passes down: a sub-recipe is made (parent factor × the line's factor) times, and a sub-recipe whose factor cannot be worked out is shown unscaled and flagged, never guessed. |
| **Multiple** | A sub-recipe line's amount counted in whole batches of the sub-recipe ("2× sponge", "½ ganache"); it is the line's factor and needs no yield. Written `x`, `×`, `times`, `recipe(s)` or `batch(es)`, or as a bare number with no unit: on a sub-recipe line a bare number means batches, never pieces (a cook's "½ ganache" is half the recipe), unless its typed text names a unit ("3 pieces"), which is refused rather than guessed. A word that is also the sub-recipe's own yield unit is a share of that yield instead ("1 batch" of a recipe making 2 batches is half of it). Stored as `x`, the typed text kept. |
| **As needed** | A sub-recipe line with no quantity (an optional garnish). It has no factor: its sub-recipe is shown as stored, and the line is flagged when its recipe is scaled. |
| **Normalised quantity** | A quantity converted to grams or millilitres; all conversion and scaling start from it. |
| **Unit** | What a quantity is measured in: mass (mg, g, kg, oz, lb), volume (ml, cl, dl, l, tsp, tbsp, cup, fl oz, pint, quart, gallon — US and UK distinct; unqualified means US) or count (piece, clove, egg, stick; a stick of butter is weighed by the ingredient's `each` weight). "c" is a US cup. |
| **Density** | An ingredient's grams per millilitre; the only bridge between volume and weight. Missing means "can't convert", never a guess. |
| **Weight per item** | An ingredient's grams per counted item (one egg, one clove), recorded per **item size**; the only bridge from a count to weight. |
| **Variant** | A named change to a base recipe, stored as a **patch**, never as a copy. Patches a base only, not another variant (#12). Its name is unique among its base's variants. A base that has variants cannot be deleted until they are, nor a variant a sub-recipe line still uses. |
| **Patch** | An ordered list of operations (replace/add/remove/rescale a line, switch a sub-recipe's variant, replace/add/remove a step, add/remove a tag, override metadata) that target line, step and tag ids, not positions. Stored as JSON with its **patch format version**; the format is in ADR-0003. |
| **Patch format version** | The version of the patch format a variant's operations were written in (now 1). An older one is upgraded on read, one version at a time; a newer one is refused. |
| **Stale operation** | A patch operation whose target is gone: the base no longer has its line or step, or its tag or variant was deleted. It is not applied, and makes the variant **needs review**. |
| **Resolution** | Applying a variant's patch to its base and resolving each sub-recipe line in turn, to give a resolved recipe. |
| **Resolved recipe** | The flattened result for one base or one named variant: final lines, derived tags, search text, times. The only thing search reads. Rebuilt on change. |
| **Needs review** | State of a variant with a **stale operation**, e.g. one targeting a line or step the base no longer has. Its derived tags are hidden until it's fixed. |
| **Manual tag** | A tag set by hand (type, cuisine, occasion). Set on the base, inherited by variants, which may add or remove them. |
| **Derived tag** | A diet/allergen tag (vegan, gluten free, kosher, …) computed from the flags of the resolved ingredients. *No* when a recorded *yes* fails it; *yes* only when every flag it reads is recorded and none fails it; otherwise **unknown**. A recipe with no ingredient lines is unknown. Kosher, Kosher for Passover and Halal assume suitably sourced ingredients. |
| **Meat/dairy/parve** | A recipe's kosher label from the `meat` and `dairy` flags: meat and dairy (fails Kosher), meat or dairy (only when the other flag is recorded *no* for every ingredient), parve (both recorded *no* everywhere), else unknown. |
| **Kitniyot setting** | Whether Kosher for Passover also excludes kitniyot (rice, corn, legumes). On by default (Ashkenazi custom). |
| **Import job** | One capture (URL, PDF, photo, typed text) plus its original, the extracted draft, and its review status. |
| **Draft** | The structured, unsaved form of an import, reviewed beside the original before saving. |
