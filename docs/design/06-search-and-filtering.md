# Search and filtering

Search reads only the resolved recipe table, so a base and each of its variants are separate hits with their own tags.

**Tags**

- Manual tags (type, cuisine, occasion) are set on the base and inherited; a variant can add or remove them. A
  sub-recipe passes none to the recipes using it: a layer cake using a buttercream tagged *frosting* is not a frosting.
- Diet and allergen tags are derived from the resolved ingredients, including sub-recipes; the list is under [Derived
  tags](#derived-tag).
- If any ingredient in a recipe is unclassified, a diet tag can read "no" or "unknown", never "yes".
- Optional ingredients count towards exclusion, shown as "contains optional nuts".

<a id="derived-tag"></a>**Derived tags**

<a id="flag"></a>Decided in #11. Each tag is computed from per-ingredient **flags**. A flag is recorded as *yes*, *no*
or *depends* (below); no record means unknown.

**Flags record the best case** (the author's decision on #233), as [hard rule
7](../../AGENTS.md#hard-rules-do-not-violate-without-the-authors-explicit-sign-off) states it:

> Diet/allergen tags are derived from ingredient flags and report the *best case*: what the recipe can be with
> suitable products (dark chocolate can be dairy free, so its `dairy` is *no*). Checking that a particular brand is
> suitable is the cook's job. A fact that holds whatever the product stays *yes* (butter is dairy, wheat flour has
> gluten). An unrecorded flag still makes a tag "unknown", never a positive claim.

So a chocolate cake of dark chocolate, flour and oil reads dairy free, and checking the brand covers the label, the
certification and traces. In detail:
- Facts that hold whatever the product include, beside those above, that wheat flour is chametz, vanilla extract has
  alcohol, gelatin is a slaughter by-product and pork is not kosher. What *defines* the ingredient counts as such a fact
  (pasta is wheat, beer is malted grain), while an additive some brands use does not (milk in dark chocolate, soy
  lecithin).
- A flag with no clear best case is left unknown, never guessed (the kosher status of gelatin; seeds whose kitniyot
  status authorities dispute).
- <a id="depends"></a>**Depends** (#234, migration 0036). A *no* that holds only with a suitable product, where
  products differ and checking the label is worth saying: milk in dark chocolate. It is the same claim as the
  best-case *no*, plus a reminder, so every tag, every filter and the kosher label read it exactly as *no*: no tag
  value and no search result changes. What it adds is a **check list**: a tag that reads *yes* names each ingredient
  (through sub-recipes, after a variant's patch, each once, in order of first use, optional ones marked) whose
  *depends* flags it reads would fail it if they were *yes*, with those flags ("Dairy free: check dark chocolate").
  Kosher reads dairy, but milk fails it only beside meat, so a parve cake's chocolate needs no kosher check; the
  meat/dairy/parve label names the ingredients whose *depends* meat or dairy would change it. A *no* or *unknown* tag
  names none: a recorded fact already rules it out, or the gaps list says what to record. A "Dairy free" filter still
  finds recipes that need a check (the best case). Only mark several flags of one ingredient *depends* when one
  product is free of all of them at once; otherwise the flag stays unknown (glucose syrup is wheat or corn). The cook
  records it as a fourth choice in the ingredient form and the import review's "New ingredients" step, labelled
  "Depends" (Yes / No / Depends / Unknown), with the hint "Counts as no; recipes using it may say to check the label";
  every save sends the list, so saving never turns it into a plain *no*.
  Stored as `'depends'` in `ingredient_flag`; the API keeps `flags` boolean (*depends* reads `false`) and lists these
  flags in `depends` beside it, and a recipe's `derived_tags` carry each tag's `check` and the label's
  `kosher_label_check`. Traces, cross-contact and kosher or
  halal certification are not marked *depends*: the disclaimer and the sourcing note cover them.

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
- **No:** a recorded *yes* triggers a fail rule. This may be shown even when other ingredients are unknown, because it
  rests only on recorded facts.
- **Yes:** every ingredient has every flag the tag reads recorded, and no fail rule triggers.
- **Unknown:** anything else, including a recipe with no resolved ingredient lines. An empty recipe never reads *yes*.

Further rules:
- **Sourcing.** Kosher, Kosher for Passover and Halal are judged on ingredients alone. They assume the cook sources each
  ingredient to that standard (certified cheese, halal meat). The recipe page says "assumes suitably sourced
  ingredients" beside them.
- **Method is not checked.** Steps are free text, so the app can't check a rule about method, such as matzah baked
  within 18 minutes. Flour from the five grains is therefore always chametz. Home-made matzah reads as not Kosher for
  Passover: wrong, but in the safe direction.
- <a id="kitniyot-setting"></a>**Kitniyot** is an app setting: on (Ashkenazi custom) by default, off (Sephardi custom).
  It is stored in the database (the `setting` table, one row per key, which later settings share) and included in
  export. Changing it rebuilds every resolved recipe. Owners change it on the Settings page
  (`GET`/`PUT /api/settings/kitniyot`, #339), under "Kitniyot at Passover", which says that with kitniyot excluded an
  ingredient not yet recorded as kitniyot or not can leave the tag unknown, so the Passover filter leaves the recipe
  out. A recipe page reads the tag guide afresh each time, since what Passover reads follows the setting, which another
  device may change.
- **Contents not written down.** A sub-recipe with no ingredient lines has unknown contents, not none: no tag of a
  recipe using it can read *yes* (a recorded *yes* elsewhere can still make it *no*).
- **Optional only.** A tag that fails only because of optional lines is stored as *no* with *optional only*, so the page
  can say "contains optional tree nuts". The meat/dairy/parve label counts optional lines with no such mark.
- **Seeded values.** Migration 0011 seeded only *yes* values certain from the ingredient's name (dairy for butters,
  milks and creams; egg; gluten and chametz for wheat and rye flours and oats; tree nuts; peanut; kitniyot for
  cornstarch, corn syrup and peanut butter; slaughter by-product for gelatin; alcohol for vanilla extract), each animal
  flag with `animal_derived`.
- **The curated catalogue** (#233, migration 0026). About 200 common baking and cooking ingredients with every flag
  recorded for the best case, kept as a reviewable data module (`recipeasy/curated_catalogue.py`): the seeded entries,
  matched by id, and the ones the catalogue lacked. The migration adds the missing ones (skipping, never merging, one
  whose name or alias the cook already has) and fills a flag of a seeded entry only while it is unknown and the entry
  still has its seeded name: never a value the cook recorded. `recipeasy-ingredients fill-flags` does the same for the
  cook's own ingredients, matched by name or alias: it previews what it would fill, and writes only with `--apply`.
  Migration 0036 (#234) then marked the curated *no* values that depend on the product *depends*, on entries still under
  their seeded id and name (even a *no* the cook confirmed by hand, which reads the same; the cook can set it back):
  milk and soy lecithin in dark chocolate and chocolate chips, cornstarch in powdered sugar and baking powder, whey in
  margarine, wheat in tamari, animal rennet in cheddar, mozzarella and feta, fining in wine and beer, grain in white
  vinegar, and wheat, soy and maltodextrin (and milk) in stocks. Not bone-char sugar: it would put a check on nearly
  every vegan bake. `fill-flags` writes a curated *depends* as *depends* where it fills.
- **A category's implied flags** (#233). Each curated category names the flags every ingredient in it has, for the best
  case (dairy: dairy and animal-derived yes, meat no; vegetables: no for what no vegetable has, kitniyot and soy left
  out for corn and edamame; seasonings and condiments, too broad, imply nothing). A cook's own ingredient filed there
  gets the same fill, so a flag a plausible member could break is left out, and every curated ingredient agrees with its
  category's (a test checks). `GET /api/ingredient-categories` returns them as `implied_flags`, found by id unless the
  cook renamed the category, else by name; a category of the cook's own implies nothing. The ingredient form fills them
  in when the cook picks the category, only where the flag is still unknown and the cook has not set it, and says so
  ("Filled in from the category: check and change if needed"); picking another category replaces only what the last pick
  filled and the cook left alone. It is form help only: the server infers nothing on save.
- **Stored and served.** Each resolved recipe whose derived tags show stores every tag's value and its kosher label (and
  their check lists, #234); one
  whose tags are hidden (a patch in its tree needs review, or a tree that cannot be resolved) stores none. The recipe
  and variant views return them (`derived_tags`, null when hidden), and `GET /api/derived-tags` lists the tags, the
  flags they read, the disclaimer and the sourcing note.
- **A tag that a stricter one implies is not listed** (#409). Vegan implies vegetarian, dairy free and egg free;
  vegetarian implies pescatarian, fish free and shellfish free (so vegan implies those too); Kosher for Passover implies
  Kosher. Each holds by definition: the stricter tag reads every flag the weaker one reads and fails whenever it does.
  Where a recipe's tags are listed, a tag is left out, and not counted, when a tag that implies it reads *yes*: a vegan
  recipe says "Vegan", not also "Dairy free". A stricter tag that is *no* or *unknown* hides nothing. Halal and alcohol
  free, and Kosher and shellfish free, are both listed, though one follows from the other. This is display only: every
  tag is still stored, filtered on and returned, each with `implied` saying whether a list leaves it out.
- **On the recipe page** (#338) a card sums the tags up. "Contains" names the allergens, and alcohol, that a recorded
  fact gives ("optional tree nuts" when only optional lines do), and a diet a recorded fact rules out is said beside it
  ("Not vegetarian", which covers vegan; vegetarian but not vegan is said as "Vegetarian" alone). Everything unknown is
  named as not known: each allergen, "whether vegetarian" (or vegan, or pescatarian, where only that is unknown) and
  "whether alcohol free"; tags that read *yes* are said "with suitable products", and Kosher, Kosher for Passover and
  Halal apart with their sourcing note. With every tag unknown it says so, and nothing else. *Details* lists every tag
  with its state, the implied ones too, and for the unknown ones each ingredient with the flags they read that are not
  recorded (`unrecorded_flags` in the view reply). Where a *yes* rests on a [Depends](#depends) flag, one line under
  the summary names each ingredient to check once, with its flags: "Check the label: Margarine (animal-derived,
  dairy), Dark chocolate (animal-derived, dairy)" for the curated entries ("optional" before one used only on optional
  lines). *Details* marks each such *yes* chip "!"
  (heard as "yes, check 2 ingredients", and explained in the legend), gives the kosher label's checks beside it
  ("parve (check: Dark chocolate)"), and lists each ingredient, a link to its page for a writer, with its flags and
  what rests on it ("Dark chocolate: animal-derived, dairy — for Vegan, Dairy free, parve").
- **On a search result** (#379) one line says what the recipe contains, in the card's words, and what of that is not
  known ("Contains: gluten, egg · Not known: soy"; more than three not known are counted). No tag that reads *yes* is
  named, and no line means one thing only: every one of them is recorded, and it contains none (a plain "contains
  nothing" would read as a promise). If the tag guide cannot be loaded, an error above the results says no tags are
  shown. A result whose tags are hidden, because a patch needs review or it could not be worked out, says "Contains: not
  known", as one with every tag unknown does. One line above the results says it is the best case, with suitable
  products, and to check brands and traces; with a diet filter in force it stands under the filters instead, whatever
  the search finds, even nothing. The count above the results is of results, each variant one of its own. With a
  diet filter in force, a card whose tag rests on a [Depends](#depends) flag adds a line for that filter: "Dairy free ·
  check: Margarine, Dark chocolate" ("optional" before one used only on optional lines); without a diet filter there
  is none, since a card names no tag that reads *yes*.
- **Flags are classified directly.** Apart from the `animal_derived` rule above, no flag is filled in from another; for
  example, `soy` = *yes* does not set `kitniyot`. A missing value reads unknown, so nothing unsafe follows.
- **Pescatarian fails on fish gelatin and isinglass** because they sit under `slaughter_byproduct`. That is wrong in the
  safe direction, and accepted.
- **Gebrochts** is not tracked.
- **Kitchen practice is out of scope:** separate meat and dairy equipment, waiting times, checking eggs.
- **Adding flags later is safe.** A new flag starts unknown for every ingredient, so tags that read it show unknown
  until ingredients are classified. EU-only allergens (celery, mustard, lupin, sulphites), low-FODMAP and keto are not
  derived for now.

**Queries**

- Free text over title, ingredient names, step text, and notes, using a full-text index (below).
- Include tags (all must match) and exclude tags (none may match), each with every tag under it in the type tag
  hierarchy.
- Include or exclude specific ingredients or whole ingredient categories.
- Limit by work time, total time, and complexity.

<a id="search-filter"></a>**Filters**

Built in #37, as query parameters of `GET /api/search`; they combine with each other and with the words (all must hold).
Each filter that takes several values repeats its parameter (`tag=…&tag=…`), at most 50 of each.

| Parameter | A hit must |
|---|---|
| `tag`, `exclude_tag` | Be under every included manual tag, and under none of the excluded: carry it or a tag below it in the type tag hierarchy (its final set, after a variant's add or remove). The hierarchy is walked when searching, so a link change needs no rebuild |
| `derived` | Read *yes* for each derived tag named. Unknown never matches, nor does *no*, optional only included; a row whose derived tags are hidden has none, so never matches ([hard rule 7](../../AGENTS.md#hard-rules-do-not-violate-without-the-authors-explicit-sign-off)) |
| `ingredient`, `exclude_ingredient` | Use every included ingredient, and none of the excluded, anywhere in its resolved tree (through every sub-recipe) |
| `category`, `exclude_category` | For each included category, use an ingredient in it or in a category under it; use none in or under an excluded one. The hierarchy is walked when searching, so moving a category needs no rebuild |
| `max_work_time_s`, `max_total_time_s`, `max_complexity` | Have that value recorded and at most the limit (inclusive); a row without the value never passes |

- **Added one by one** (#379, the author's choice of three designs). The search page has no filter panel: "Add a filter"
  opens a menu of the kinds (diet, tagged, not tagged, with or without an ingredient, with or without a kind of
  ingredient, which is a category, and at most a work time, total time or complexity), then a box to choose which. Each
  filter in force is a row that reads as a sentence ("Without · Hazelnuts") with a button to take it away, and the
  results update as each comes or goes. What is chosen in one of a with/without pair is not offered in the other. The
  whole search is in the address, so it survives a reload and can be bookmarked. A diet filter reads "Can be" ("Can be ·
  Dairy free"), its box says that the tag is what a recipe *can* be with suitable products and that one not known to be
  is left out, and one that assumes sourcing carries that note for as long as it is on screen.
- **Optional lines count, both ways.** A recipe that offers hazelnuts as an optional garnish uses them: "with hazelnuts"
  finds it and "without hazelnuts" drops it. This matches how derived tags count optional lines, and it is the safe
  direction for an allergy: the cook can still find the recipe by leaving the filter off.
- **Uncertain contents never pass an exclusion.** A row whose derived tags are hidden (a patch somewhere in its tree
  needs review) holds a best-effort ingredient list, so it never passes `exclude_ingredient` or `exclude_category`: an
  exclusion claims something is absent. What it does list still counts towards an inclusion.
- **A row that could not be resolved** (unreadable variant, tree too large) holds only its names: it matches words in
  them, and no filter at all.
- **A row whose contents are incomplete never passes an exclusion either** (#132). Each resolved row stores
  `contents_complete`: every recipe in its tree has at least one line, and every sub-recipe line resolved (the same rule
  that caps derived tags at unknown). A recipe with no lines yet, one whose only lines are empty sub-recipes, and one
  with real lines beside an empty sub-recipe (optional or not) all have unknown contents, not none, so "without
  hazelnuts" leaves them out until the sub-recipe is written down. A problem row is never complete.
- **Validation.** An id that names no tag, ingredient or category, a malformed id, an unknown derived tag, a negative or
  out-of-range limit, or too many values is a 422 naming the parameter and position, never an empty result.

<a id="search-text"></a>**Full-text search**

Built in #36, on SQLite FTS5 (`resolved_fts`, an external-content index over five columns of `resolved_recipe`, kept in
step by triggers on every insert, delete and update). `GET /api/search?q=…` returns ranked hits, each with its ids,
title, variant name, times, complexity, manual tags and derived tags (null when hidden); with no words in `q`, every row
by title.

| Column | Holds | Ranking weight |
|---|---|---|
| title | Title, the base's aliases (#268) and variant name | 10 |
| tags | Manual tag names (derived tags are not text: they are filters, #37) | 5 |
| ingredients | Through every sub-recipe: each sub-recipe's title and aliases, the name of the variant a line uses (#447), and each ingredient's catalogue name and aliases | 3 |
| notes | Description and notes | 1 |
| steps | The recipe's own resolved steps; a sub-recipe's are found through its own row | 1 |

- **Normalisation**, in Python and the same for indexed text and queries: casefold, NFKD, drop every mark (Unicode
  category M: accents, Hebrew niqqud and cantillation) and invisible format character, NFKC. "creme" finds "Crème", and
  a vowel-pointed Hebrew word finds the plain spelling. FTS5's `unicode61` tokenizer then splits words (letters and
  digits of any script); it would treat a mark as a word break, which is why marks go first. Marks are dropped in every
  script, so in scripts whose vowel signs are marks a query matches loosely rather than not at all.
- **Queries.** The typed text is cut into words where the tokenizer cuts them, and each word is quoted with a `*` (a
  prefix match; "choc" finds "Chocolate"); every word must match. Raw input never reaches FTS5's query syntax, so
  quotes, `NEAR(`, `-` or `col:` are searched as plain words, never an error or an operator. A query is at most 200
  characters.
- **Ranking:** bm25 with the weights above, which tilt the order rather than fix it (a word repeated in many steps can
  outrank a single mention in a long title); ties by title, each base before its variants.
- **Hebrew prefixes** joined to a word (ו, ה, ב, ל) are not split off, so "קמח" does not find "והקמח". Switch to the
  `trigram` tokenizer (substring matching, at least three characters, weaker ranking) only if that becomes a real
  problem.
- **Maintenance:** `recipeasy-rebuild` also rebuilds the index, before the rows, so an index out of step is put right.
- **Did you mean** (#392). When a search with words finds nothing, the page asks `GET /api/search/suggestion` (the same
  words and filters) and offers what it answers as one tap: "Did you mean chocolate cake?" runs that search. A word
  "finds nothing" when no indexed word starts with it; each such word is replaced by the closest word of the library's
  **names** (the title, tags and ingredients columns: titles, aliases, variant names, manual tags, ingredient and
  sub-recipe names; not notes or steps, whose prose would offer odd words), and the words that find something stay as
  typed (normalised, as the index holds them). Closest is by edit distance (one letter added, dropped, changed, or two
  neighbours swapped), in any script, so Hebrew is put right as English is; a word may be at most 1 edit off up to 5
  letters and 2 beyond, and one of 3 letters or fewer, or with a digit, is never corrected. The nearest wins, then the
  word the names hold most often, then the alphabetically first. Nothing is offered when every word already finds
  something (filters left nothing), when some word has no name close enough, when more than 5 words would change, or
  when the words put right would still find nothing with the filters in force, after trying the next closest names in
  turn (up to 3 a word, 5 queries in all, nearest in total first): a suggestion comes only from the library and always
  finds something. The words are read from the index itself through an `fts5vocab` table made in each connection's temp
  schema (the database file is not changed); the cost is one pass over the vocabulary (a few thousand words) and a
  bounded edit distance per name of near length, a few milliseconds per word, and it is paid only when a search finds
  nothing. Search needs the server, so this does too: offline there is no suggestion.
- **Before anything is typed** (#392, the author's option (a)). With no words (punctuation alone is none) and no filter
  the page asks for no search: it shows **Recently opened**, the recipes and variants opened on this device (a recipe or
  variant page that loaded, online or offline), most recent first, each once, at most 8, kept in localStorage as page
  keys only (`recipeasy.recentlyOpened`), and **Recently changed**, every recipe and variant by its `updated_at` (a
  variant by its own), newest first, at most 8. Both are named from `GET /api/recipes` and `GET /api/variants`, so a
  renamed recipe shows its new name and one that is gone is left out and forgotten on the device; the offline copy keeps
  both lists, so this shows offline too. Recently opened is left out while empty, and forgotten on sign-out or when
  another account signs in, as the shopping lists are. The API is unchanged: `GET /api/search` with no words still lists
  every row by title, as a filter with no words does on the page.
- **Recipe aliases** (#268, migration 0028 `recipe_alias`: recipe, position, alias and its `alias_key`, UNIQUE). A
  recipe may be known by up to 10 other names of at most 200 characters ("Wacky cake", "SMBC"), read and written as
  `aliases` on the recipe (a PUT that leaves the field out keeps the stored ones, for a client from before them). They
  are indexed in the title column, so they rank as the title does (build 5 of the resolved rows), and a hit names the
  alias it was found by (`matched_alias`: the first alias holding a query word its title and variant name do not), which
  the search results show; the recipe list and the recipe view show them under the title. **Uniqueness:** names compare
  by `recipe_name_key` (`fold`, as offers compare them: case, spacing, punctuation and accents, not plurals). Titles
  were never unique and still are not; an alias is refused (422 on `aliases.<n>`) when it is the recipe's own title,
  listed twice, or another recipe's alias or title, and a title is refused (422 on `title`) when it is another recipe's
  alias. The alias-to-alias rule is also the table's UNIQUE key; the rest are checked in the save's transaction. The
  form checks the same as it is typed, from the recipe list, and the server has the last word. Variants have their own
  names: the form does not offer aliases on a variant. An import suggests other names (#270): the model lists only those
  the document states, and a page's schema.org `alternateName` is read; the draft keeps them as `alias_suggestions`
  (checked as untrusted: text, a letter or digit, at most 200 characters, never the title or a repeat, at most 10),
  which the review offers as chips for the cook to add, never adding one itself.

**Results**

- Variants appear as their own cards with a "variant of" link to the base.
- The recipe list (the start page) shows them the same way (#283): each variant an entry among the recipes, by its own
  name, with its own photo or its base's and a "Variant of" line. The list is by name, each variant right after its
  base, the variants by name (#385); one whose base the tag filter leaves out sits where its own name falls. It reads
  `GET /api/variants`, every variant's resolved row (names and times after its patch) with its photo, beside
  `GET /api/recipes`, which stays recipes only for the pickers that choose a recipe. The ingredient picker of the recipe
  form, a draft and the variant editor reads both: it finds a recipe by its title or aliases, and a variant by its own
  name, alone or with its base's title or aliases, offered as "Ganache (Vegan ganache)" and picked as the base with that
  variant; picking "Ganache (recipe)" beside it is the base itself, without a variant. What matches exactly comes first,
  by name or alias, then what starts with what was typed, then what contains it, ingredients, recipes and variants
  ranked together; a match found by an alias closer than its own name says which ("Whole milk · also milk"). An import's
  review offers recipes only, so there picking the recipe a line already has keeps the line's variant. A variant's page,
  edit page and shopping list are headed by its own name alone; base and variant are named together ("Sponge · Oily")
  only where a variant is named inside another recipe.
- **Shelves** (#285) are the start page's default view: a shelf per top type tag, holding every recipe and variant whose
  tags reach it through the hierarchy (a variant by its resolved tags, which `GET /api/variants` lists), newest first by
  `updated_at`, and Untagged (shown as "Not sorted yet", #388) last. A recipe's cards sit together (#385): each variant
  right after its base, wherever the base sorts, the variants by name; a variant on a shelf its base is not on sorts by
  its own `updated_at`. The same holds on a tag's page; a shelf's title opens `/shelves/<tag>`, a shelf per child tag
  and "Other". The web app works the shelves out from the recipe, variant and tag lists; the server keeps only the
  cook's **shelf layout** (`GET`/`PUT /api/settings/shelves`: an `order` and the `hidden` shelves, by tag id or
  `untagged`), one JSON row `shelves` in the `setting` table, deleted when both lists are empty, ids of deleted tags
  dropped as it is read. Exported as `settings.shelves`, left out while unset. A shelf of one card has no 🎲 of its own
  (#388). The page's toolbar (#388) holds the Shelves / List / Matrix switch, **Filter**, which opens the tag filter in
  a sheet from the bottom and counts the chosen tags, each of which also shows under the toolbar with a × to take it off
  (the same on a tag's page), and, in the Shelves view for an owner, **Arrange**: the shelves themselves take a Show box
  and ↑ ↓ each, every top tag's shelf in the layout's order, counted from every recipe whatever the filter: those with
  recipes (hidden ones dimmed and marked "hidden", without cards), then those with none folded into one "N empty
  shelves" group, each still moving one place in the whole order; each tap saved at once, until "Done arranging";
  offline it says arranging needs a connection. The 🎲 draws on the device from the visible shelves within the tag filter
  (`?tag=`, shared with List and Matrix), avoiding the device's recent picks (up to half the pool, at most 20
  remembered, in localStorage); the view last used is remembered there too.
- An option groups variants under their base (#341): one entry per recipe, its own card when it matched or its name
  marked as not matching, then the cards of its variants that matched, then "N more variants that don't match", a button
  (named for its recipe for screen readers) that lists the rest by name (from `GET /api/variants`, read only while
  grouped). A variant that could not be read was found by its names only, so it is never said not to match: it is
  counted apart ("3 more variants: 2 don't match, 1 couldn't be read") and marked "(couldn't be read)". The count is
  then of recipes, not hits. If the variant list cannot be loaded, the matches show alone, with a line saying so.

**Freshness**

- A resolved row is rebuilt when its base, its patch, any sub-recipe it uses, or an ingredient's classification changes.
- Every write that can change a row goes through one library write (#366, see
  [architecture](architecture.md#library-writes-and-the-resolved-rows)), which rebuilds once at its end, in its own
  transaction: a recipe's or variant's save rebuilds that recipe's rows and those of every recipe using it, at any
  depth; an ingredient's, those of the recipes using it; a tag, a setting or a restore, every row. Each row holds its
  recipe's own times and complexity (after a variant's overrides), never summed from sub-recipes.
- A variant whose patch this version cannot read, or a tree too deep or too large to resolve, keeps a row holding only
  its names, with derived tags hidden, so it stays findable by title and is never guessed at.
