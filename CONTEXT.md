# Domain glossary

Use these terms, exactly, in code, tests, issues and UI copy. Update this file the moment a term
is settled or sharpened.

| Term | Meaning |
|---|---|
| **Recipe** | A stored, editable recipe: title, yield, ingredient lines, steps, tags, metadata. Also called the *base* when it has variants. |
| **Yield** | What a recipe makes: a quantity + unit (`1 kg`, `24 cookies`) or a label. Composition and scaling depend on it. |
| **Ingredient line** | One line of a recipe: the quantity and unit as entered, the normalised quantity, and *either* an ingredient *or* a sub-recipe. Has a stable id. |
| **Ingredient** | A shared catalogue entry (butter, flour) with aliases, density, weight per item, category, and diet/allergen flags. |
| **Sub-recipe** | A recipe used as an ingredient line of another recipe, optionally naming one of its variants. |
| **Normalised quantity** | A quantity converted to grams or millilitres; all conversion and scaling start from it. |
| **Unit** | What a quantity is measured in: mass (g, kg, oz, lb), volume (ml, l, tsp, tbsp, cup, fl oz, pint — US and UK distinct; unqualified means US) or count (piece, clove, egg). |
| **Density** | An ingredient's grams per millilitre; the only bridge between volume and weight. Missing means "can't convert", never a guess. |
| **Weight per item** | An ingredient's grams per counted item (one egg, one clove); the only bridge from a count to weight. |
| **Variant** | A named change to a base recipe, stored as a **patch**, never as a copy. Patches a base only, not another variant. |
| **Patch** | An ordered list of operations (replace/add/remove/rescale a line, switch a sub-recipe's variant, edit a step, add/remove a tag, override metadata) that target line and step ids, not positions. |
| **Resolution** | Applying a variant's patch to its base and resolving each sub-recipe line in turn, to give a resolved recipe. |
| **Resolved recipe** | The flattened result for one base or one named variant: final lines, derived tags, search text, times. The only thing search reads. Rebuilt on change. |
| **Needs review** | State of a variant whose patch targets a line or step the base no longer has. Its derived tags are hidden until it's fixed. |
| **Manual tag** | A tag set by hand (type, cuisine, occasion). Set on the base, inherited by variants, which may add or remove them. |
| **Derived tag** | A diet/allergen tag (vegan, gluten free, nut free) computed from the resolved ingredients. "Unknown" if any ingredient is unclassified. |
| **Import job** | One capture (URL, PDF, photo, typed text) plus its original, the extracted draft, and its review status. |
| **Draft** | The structured, unsaved form of an import, reviewed beside the original before saving. |
