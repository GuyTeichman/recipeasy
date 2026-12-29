# Units and scaling

Every quantity is stored twice: as entered, and normalised to grams or millilitres; all conversion and scaling works
from the normalised value.

**Conversion**

- Weight to weight and volume to volume use fixed factors.
- Volume to weight uses the ingredient's density. If the density is missing, the app says so instead of guessing.
- <a id="item-size"></a>Counted items (eggs, cloves) use the ingredient's weight per item for the line's size (or the
  ingredient's default size); a missing weight is reported, never guessed.
- <a id="region"></a><a id="weight-per-item"></a>**Regions** (#67). What "large" means depends on where the recipe comes
  from: a US large egg is 50 g out of the shell, an EU one 60 g. A recipe has a **region**, `us` or `eu` (EU and UK), or
  none when unknown, marked as inferred by the app or set by the cook. A weight per item is recorded either for every
  region (a garlic clove, a stick of butter) or for one region. A counted line takes its recipe's region's weight, else
  the one for every region; never another region's, and never a default region. With neither it has no grams: *region
  unknown* when the recipe has no region and the size has only regional weights, otherwise a missing weight. So a weight
  for every region serves every recipe, of any region or none, unless the recipe's region has a weight of its own for
  that size: a large egg the cook weighed at 52 g, with no regional large beside it, is 52 g everywhere. A sub-recipe is
  weighed in its own region; a variant in its base's, as no patch operation changes it. A typed weight ("2 eggs (110
  g)", "100 g egg") needs no region. Changing a recipe's region recomputes its lines' grams on save. Saving a recipe
  that has no region infers it from its **region clues** (the units its lines were typed in and its oven temperatures,
  below), and stores the result marked inferred; when the clues disagree or there are none it stays unknown, never a
  default, and is marked inferred too. An inferred region is kept until the cook picks one or asks again. The view flags
  an unknown region only when a line's weight depends on it, shows what the clues suggest, and sets either region in one
  tap; an inferred region is shown as inferred, to confirm or change.
  - <a id="region-clue"></a>*Region clues.* *Strong*: a line's unit as typed (cups, quarts, gallons: US; metric and UK
    units: EU/UK) and an oven temperature (°F: US; °C, gas mark: EU/UK); tsp, tbsp, oz, lb, pint, fl oz, the Israeli cup
    and spoons, and counts (a stick of celery too) say nothing, nor does a bracketed amount ("2 large eggs (100 g)") or
    a bracketed temperature ("350 °F (175 °C)" is US). *Weak*: an ingredient name only one side uses ("all-purpose
    flour", "caster sugar"), from an import's own text. Strong clues decide when all agree and none, strong or weak,
    disagrees; weak ones only with no strong clue, at least two agreeing and none against.
- Seeded egg weights (edible part, shell off): US S/M/L/XL 38/44/50/56 g, white L 33 g, yolk L 17 g (USDA FoodData
  Central SR Legacy); EU M 51 g and L 60 g, each the midpoint of its Regulation (EU) 2023/2465 band in shell (M 53–63 g,
  L 63–73 g) times 0.88, the edible share after SR Legacy's 12 % shell refuse. EU S and XL bands are open-ended, so they
  have no weight. EU white and yolk are derived from the EU egg with USDA's large-egg proportions (white 33/50, yolk
  17/50): L 40 g and 20 g, M 34 g and 17 g, each `source` saying so. An unsized egg is large in every region.
- Upgrading to regions (migration 0013) leaves existing recipes' region unknown, never guessed; the seeded egg rows
  become US where they are still exactly the seed's, and a weight the cook edited stays theirs for every region. Lines
  that counted an egg size whose weight became regional lose their grams until the recipe is given a region. An export
  (#49) carries each recipe's region and each weight's region; a later format without them would read as region unknown
  and weights for every region, the same rule as the upgrade.
- <a id="unit"></a>US and UK cups, pints, quarts, gallons and fluid ounces are distinct units; an unqualified cup, pint,
  quart, gallon, fl oz, tsp or tbsp means the US unit, and an import records which one the source meant.
- <a id="ingredient-line"></a>**A line's typed amount.** Typed quantity text that reads as a number or range must agree
  with the quantity (a range ends at it), or, in text that is no range and holds one bracketed amount, give it as that
  amount in the line's unit ("1 stick (113 g)" stored as 113 g, a **dual unit**). A bracketed amount comparable with the
  line's unit must agree with it, within 10 % across units since printed conversions are rounded ("2 cups (475 ml)"
  stored as 2 cups is fine; "(113 g)" stored as 200 g is stale); free text ("a pinch") is kept as is. A number typed
  with no quantity is a missing quantity.
- <a id="compound-amount"></a>**An amount in two units.** "1 lb 2 oz" is one quantity, 1.125 lb: the sum, in the larger
  unit, wherever an amount is read (a typed line, an import, a step's portion; `ranges.compound_amount`), so scaling,
  conversion and shopping use all of it. Only two units of one measure and one system, the larger first, with less than
  one of it in the smaller. Shown as entered it is as typed; scaled, it stays in both units where they say it well ("2
  lb 4 oz"), else in the larger alone as any other amount in it (`display.py`). A shopping total with such a part is
  shown the same way. A step's portion is read in its line's measures: "1 pint 5 fl oz" of a line in UK pints is 1.25,
  and "1 pint" of it a UK pint, unless the text names its system ("1 us cup"). Anything else that holds two amounts is
  no sum: other measures ("1 lb 2 cups"), two systems, three parts, a range, a word between them ("1 cup plus 2 tbsp"),
  or a second amount that may only say the first again ("⅓ cup 5 tbsp"). Typed, it is refused with the reason, never cut
  to its first part; on import the line is left as before (unparsed when the two are of one measure, else the second
  stays in the name, marked to check). The same amount said again ("1 cup 240 ml") is read once. A line saved when only
  its first number was read keeps that number, whatever else of it a recipe edit or a variant changes, until the cook
  types in its amount or taps the form's offer beside it ("Read as 1 lb when it was saved." "Read as 1 lb 2 oz (1.125
  lb)"). An import drafted then offers the same, and is not saved short: its save is refused on the amount.
- **Israeli measures** (#181). A Hebrew recipe's כוס is the Israeli cup, 240 ml, and its כף and כפית the 15 ml and 5 ml
  spoons: units of their own (`il_cup`, `il_tbsp`, `il_tsp`), in a measuring system of their own (`il`), named by their
  Hebrew words (the spoons by their French ones too, below). A system of their own, rather than `metric`, keeps them
  apart in the unit menu ("cup (IL)") and keeps the parser from taking an Israeli cup for the metric amount of a dual
  unit (nor an English "cup" for an Israeli one), so "1 כוס (240 מ"ל)" stores the millilitres as "1 cup (240 ml)" does.
  No schema change: units live in code. Display labels them "Israeli cup(s)", "tbsp" and "tsp" (the spoons are within
  1.4 % of the US ones); they give no region clue. Hebrew words for metric units (גרם, ג', גר', ק"ג, קילו, מ"ל, ליטר,
  ל') are aliases, with an ASCII or Hebrew geresh and gershayim; so are the abbreviations with one mark or none (מ'ל,
  מל, גר, ק'ג, קג; #438), but no single bare letter (ג, ל), which is as likely a list's letter or a prefix.
- **French spoons** (#296). "c. à soupe" (also "c. à s.", "cs", "càs", "cuil.", "cuillère(s)" or "cuillerée(s) à soupe")
  is the 15 ml spoon and "c. à café" ("c. à c.", "càc", "à thé") the 5 ml one, with or without accents, dots and spaces.
  They are aliases of `il_tbsp` and `il_tsp`, which are exactly those sizes and give no region clue; units of their own
  would be equal ones to keep apart, and the US spoons are 1.4 % smaller. Because both languages use them, the unit menu
  labels them by size, "tbsp (15 ml)" and "tsp (5 ml)", not by country. "cc" and "c.s." are no aliases (also a cubic
  centimetre, and "1 c. s.r. flour" is a cup); "cs" (perhaps a case), "cas" and "cac" are read at medium confidence. An
  unaccented "c. a s." is a spoon only with a foreign "of" or nothing after it. A "tasse" has no single size, so it is a
  free-text unit, never the US cup. A one-letter "c" or "t" is no US cup or teaspoon when what follows is recognised as
  foreign (`ranges.is_foreign_letter`, shared by the parser and the form's check of typed text): an "à", an "of" ("de",
  "di", "d'") straight after it or after a word that says which spoon or how full ("rasa de", "sopa de", "da tè di"), or
  a second letter written with it ("c.c.", "c/s"). The line keeps the words in its name, its unit at medium confidence,
  for the cook to set. This is a list of what recipes write, not a language detector: an unlisted abbreviation still
  reads as a cup, at medium confidence as every unqualified cup, because English names hold a "de" too ("1 c crème de
  cassis", "1 c. De Cecco pasta"). A foreign "of" is dropped from the name only after a metric unit, one of these spoons
  or a tasse, so "1 lb de Cecco pasta" keeps its name. A range with "à" ("1 à 2 c. à soupe") is unparsed, as other
  ranges the reader cannot read are. Unit names ignore accents ("pièces" is `piece`), and "gr" is a gram at medium
  confidence, from 5 up ("2 gr. onions" may be green ones).
- Display is a per-device choice (metric weight, `metric_weight`, labelled "Metric"; imperial; metric volume; or as
  entered), kept in the browser's localStorage, with sensible rounding. It stayed per device when accounts came (#47).
  The default is metric weight: grams scale and weigh cleanly, and a line that can't be converted falls back to its
  entered form with a note.
- **Step temperatures** (#455, `domain/temperatures.py`) follow the same choice, in the recipe view only: °C under both
  metric choices, °F under imperial, as written under as entered. This covers a step's temperature field and the
  temperatures in its text, ranges included. The stored step, and so the edit form, patches, search, region clues and
  exports, keeps what was written.
  - *Whole or not at all.* A wrong or half conversion is worse than none (rule 7), so a step is converted only when
    every number in it is accounted for, and otherwise text and field both stay as written. A number with a scale must
    be a level, not a difference ("25°F lower", "minus 20°C"). From 100 °C up, which no kitchen difference reaches, it
    is one unless a word of change stands beside it; below, the words before it must say so ("to", "at", "the core is"),
    and one up to 30 °C (55 °F), the size of a difference, must also be said of something cool or warm ("chill to 4°C").
    A number without a scale must be counted ("20 minutes", "200 g"), a gas mark, or too small: under 90, or under 15
    where the step has a temperature below 100 °C. "180°C (or 160 in a fan oven)" and "45°C, then cool to 27" stay. "2
    c" and "100 c rice" are cups.
  - *Both scales.* A text that gives both ("350°F (180°C)") stays as written, and the field shows the source's own 180
    °C (but not a fan's number: "350°F (170°C fan)"). A text in one scale over a field in the other, for one temperature
    (within 8 °C from 120 °C up, 2 °C below that and for sugar), are each other's conversion: "Bake at 350°F" over 180
    °C reads 180 °C in both places in metric and 350 °F in imperial. Close but not that close, or a range, and both stay
    as written.
  - *Rounding.* To the nearest 5 from 120 °C (248 °F) up where the nearest word in the sentence says oven and not sugar
    work ("baking sheet" is no oven); any other to a whole degree. Both ends of a range are rounded alike, and to whole
    degrees if they would otherwise read the same.
- <a id="shown-as-a-count"></a>An ingredient bought by the piece can be *shown as a count* (eggs are, from the seed):
  under metric weight its lines entered as a count read count first with their grams after the name, "3 large eggs (150
  g)", since grams alone are awkward for eggs. It is set per ingredient, not per unit: a stick of butter is a count, but
  butter reads fine in grams. Display only; a line typed in grams shows as typed, and one whose weight is unknown shows
  as entered with its note.
- <a id="measured-as"></a>**Measured as** (#169). Metric weight shows each amount as a baker with a scale and a marked
  jug measures it, set per ingredient (`measured_as`): *weigh* (grams; the default, and sticky liquids such as honey,
  syrups and molasses, and spooned dairy such as sour cream, yoghurt and cream cheese), *pour* (millilitres: water,
  milks, creams, oils, juices, liquid extracts, alcohol) or *count* (shown as a count, above; it replaced
  `display_as_count`, which is still read from older clients and exports, so an ingredient can never be both poured and
  counted). A poured weight with no density stays in grams, and a weighed volume with no density shows as entered with
  its note, as before. Display only: grams, scaling and totals do not change, and the other display choices are
  unaffected.
  - *Small amounts.* Any weight or volume under 15 ml (1 US tbsp, 14.8 ml, is under, and an Israeli or French one, 15
    ml, counts as it does; a weight by its density) shows the nearest measuring spoon with its grams after the name, the
    way eggs show a count: "¾ tsp baking powder (3 g)". Spoons are the unit table's US tsp and tbsp, whatever the
    kitchen region (a metric 5 ml teaspoon is 1.4 % larger, far inside the tolerance): ⅛ tsp to 3 tsp on the
    measuring-spoon grid (whole plus ⅛ ¼ ½ ¾), 3 tsp read as 1 tbsp. The spoon is derived from the grams through the
    density; with no density a small volume stays as typed with the missing-density note, and a small weight with none
    is just grams. The grams are the real amount, rounded by the usual rules ("1 tsp vanilla extract (4.5 g)": 4.33 g),
    never the spoon's.
  - *Tolerance: 20 %.* The nearest spoon is shown only if within 20 % of the real amount, else the grams alone. 20 % is
    the largest gap in the grid from ½ tsp up (⅝ tsp is 20 % from both ½ and ¾), so every amount from ½ tsp to a
    tablespoon gets a spoon; below ½ tsp the spoon sizes double (⅛, ¼, ½), and an amount between them (⅜ tsp, 33 % from
    either) shows grams alone rather than a spoon a third off. It also covers the example the rule was agreed on, 3 g
    baking powder as ¾ tsp (15 % off by USDA's density), and is within what levelling a spoon varies by; anyone who
    needs precision has the grams beside it.
  - A range shows a spoon at both ends ("1–2 tsp (4.5–8.5 g)") or grams; a scaled line is judged at its scaled amount.
    Step portions and the flow chart show a spoon portion with its grams (`PortionView.weight_text`). On the shopping
    list a total is a line like any other (poured totals add up in millilitres), and a recipe's share is shown as a
    small amount (a spoon where one fits) only when its total is one, so the shares of a total in millilitres or grams
    read in millilitres or grams too.
  - *Imperial* (`imperial`, #169 follow-up) is the same rule in US units, everywhere Metric's applies (recipe view
    scaled or not, step portions, flow chart, shopping list totals and shares, copied text). US customary sizes
    throughout, since the unit table has them and a UK cook rarely uses UK cups for baking; choosing UK sizes by the
    kitchen region (#67) is a possible follow-up, not built.
    - *Weigh*: ounces to 0.1, half up ("8.8 oz" for 250 g). A tenth of an ounce (2.8 g) is what an imperial kitchen
      scale reads, and finer than a cook can level by hand; whole ounces would be up to 14 g off, too coarse for butter
      or sugar. From 16 oz it reads pounds and ounces, "2 lb 3.3 oz" (1000 g = 35.3 oz), "1 lb" when the ounces are 0,
      as a scale switched to lb shows it. A nonzero amount under 0.05 oz is "<0.1 oz".
    - *Pour*: US cups, when the nearest of whole plus 0, ¼, ⅓, ½, ⅔, ¾ (at least ¼) is within 10 % of the volume ("1
      cup" for 240 or 250 ml, "1⅔ cups" for 375 ml); otherwise US fluid ounces, rounded as millilitres are (whole from
      10, to 0.5 from 1, to 0.1 below), "7 fl oz" for 207 ml, where ¾ and 1 cup are both 14 % off. 10 % rather than the
      spoons' 20 %: the cup grid steps by at most a quarter, so 10 % already covers most amounts from ¾ cup up, and a
      quarter cup a fifth off is a real error at cup scale, which a jug in fl oz avoids.
    - *Small amounts*: below the same 15 ml, the same spoon grid and 20 % tolerance as Metric, but the spoon is shown
      alone: an amount under a tablespoon weighs under half an ounce, and "(0.2 oz)" beside it says nothing a cook can
      measure. With no spoon within 20 % it shows its weight in ounces to one decimal; with no density a small volume
      stays as typed with its note.
    - *Count*: a line counted first (eggs) shows its ounces beside the count, "3 large eggs (5.3 oz)"; the
      kitchen-region translation is unchanged, its brackets holding the same ounces. Another count with a known weight
      per item is weighed in ounces, as Metric weighs it in grams.
    - *Never without a ratio* (rule 7): a weighed volume with no density, a count with no weight per item, a free-text
      unit and a multiple stay as Metric shows them, as typed with their note. A poured weight with no density is shown
      in ounces, which needs no ratio.
- <a id="plural-name"></a>**Plural names** (#124). Where a count is followed directly by the ingredient's name (a bare
  count, the unit `piece`, or a count unit that is the name's own noun), the name takes its plural above 1, the count as
  shown after rounding and scaling deciding: singular at 1 or less ("1 egg", "½ egg", "<½ egg"), "1½ eggs", a range by
  its high end ("1–2 eggs"). Any other unit carries its own plural ("3 cloves garlic"). The plural is the ingredient's
  stored `plural_name` when it has one, used as stored, else the English rules on the last word
  (`domain/inflection.py`): a small table of irregular nouns (leaf, loaf, half, knife, potato, tomato, mango), a word
  already ending in s kept ("Walnuts"), consonant + y → ies, s/x/z/ch/sh → +es, otherwise +s; a name not in the Latin
  script is never inflected. A count unit that is the name's noun is said once: "2 eggs" typed with the unit `egg` on
  Egg reads "2 eggs", "3 cloves" on Garlic clove "3 garlic cloves", while "3 cloves" on Garlic keeps the unit. Every
  ingredient line lower-cases a plain sentence-case name ("200 g butter", "3 large eggs"); proper names keep their
  capitals. <a id="line-name"></a>A one-word proper name looks plain too ("Nutella" → "nutella"): accepted, since the
  rule cannot tell it from a common noun. Headings, pickers and the catalogue keep the stored name; a sub-recipe line
  shows its title as written, then the variant it uses, if any, in brackets: "Ganache (Vegan ganache)". The view sends
  this as each line's `display_name` (a translation and a step portion get their own, from their own count) beside the
  catalogue `name`. A stored plural that is another ingredient's name or alias is refused on save, so matching (#43)
  never finds two ingredients for one word. Matching reads a stored plural as it reads an alias, and reads plurals back
  with the same rules (`inflection.singulars`), irregulars included ("palette knives" is Palette knife).
- <a id="kitchen-region"></a><a id="translation"></a>**Kitchen region and translation** (#67). The cook can set a
  *kitchen region* (`us` or `eu`; unset by default), the eggs they buy; it is an app-wide setting
  (`GET`/`PUT /api/settings/kitchen-region`, on the Settings page) and affects display only: it decides what a line is
  translated into and which counts get a region tag ("2 extra large (US) eggs"); stored grams never change, and unset,
  nothing is translated or tagged. Under metric weight, a line of an ingredient shown as a count is *translated* into
  the kitchen's eggs when its grams are known and it was typed in a weight ("150 g egg", whatever the recipe's region,
  even unknown, since grams are the same everywhere) or it is a count weighed in its recipe's region and that region is
  not the kitchen's (a sub-recipe's lines in its own region; scaled lines from their scaled grams). For each size the
  kitchen has a weight for, the grams are rounded to a whole count (no half eggs; 0 is no count); a count is kept only
  if its weight is within 5 % of the grams, inclusive. The default size (large) wins whenever it is kept, as the egg a
  cook most likely has; otherwise the smallest error wins, a tie going to the default size. The line then reads "≈ 3
  medium eggs (150 g)", the brackets holding the recipe's own grams, and hovering or tapping the amount shows what the
  recipe says ("3 large (US) eggs"): the line before translation, at the scale and in the units shown, in the recipe's
  own sizes and region, nothing estimated ("6 large (US) eggs" at 2×). It does so in the ingredient list and the flow
  chart alike (#345): the amount is a button, so a tap, the keyboard and a screen reader reach it, not a hover title
  alone. A shopping list row given in the kitchen's eggs says the recipes' own amounts in the details its button opens
  ("Added up as the recipes have it: 6 large (US) (300 g)"). With no count close enough it stays as entered, with its
  region tag and grams, "2 extra large (US) eggs (112 g)": the app never shows a count it cannot stand behind. Ranges,
  volumes, counts of unknown region, counts already in the kitchen's region and counts weighed with a weight for every
  region (the cook's own figure) are never translated. Worked through: a US large egg (50 g) is an EU medium (51 g, +2
  %); 6 US large (300 g) are 5 EU large (300 g, 0 %); 2 US extra large (112 g) fit no EU size (2 M −9 %, 2 L +7 %); 2 EU
  large (120 g) are 3 US small (114 g, exactly −5 %); 3 EU medium (153 g) are 3 US large (150 g, −2 %; 4 small at 152 g
  would be closer, but large fits); 4 US whites (132 g) are 4 EU medium whites (136 g, +3 %). A US kitchen has white and
  yolk weights for large only, so translates them to large only.

**Scaling**

- A scale factor multiplies every line and passes down through sub-recipes.
- <a id="free-text-unit"></a>A line in a **free-text unit** (one the units table does not know: "2 cans", "3 sprigs", "1
  bunch") scales like a count (#158): "2 cans" ×2 is "4 cans", "2–3 sprigs" ×1.5 is "3–4½ sprigs", a range at both ends.
  It is shown rounded as a count is, whole or ½, since it is an amount a cook counts out (a free-text *yield* keeps
  0.01, "31.25 biscuits", because it reports what the arithmetic gives rather than what to measure), and a result that
  is not whole is flagged like a fractional egg. The unit word is kept as typed ("½ cans" until unit plurals land), and
  a free-text unit still never converts to grams or millilitres. An amount with no number ("a pinch", "a handful") has
  nothing to multiply and stays as typed.
- <a id="yield"></a><a id="multiple"></a>Composition and scaling depend on a recipe's **yield**. A sub-recipe line can
  ask for a multiple ("2× pound cake") or an amount ("400 g buttercream"); the amount is converted to a factor using the
  sub-recipe's yield. A multiple may be written `x`, `×`, `times`, `recipe(s)`, `batch(es)`, or as a bare number ("½
  ganache" is half the recipe, but "3 pieces" typed with no unit is refused); all are stored as `x`. "1 batch" of a
  recipe that yields "2 batches" is half its yield, not a multiple. Which of the two a line means is worked out from the
  sub-recipe's yield unit at each read, so an edit of the yield that would turn one into the other ("24 cookies" would
  make that "1 batch" the whole recipe) is refused, naming the recipes and variants that use it, as one that leaves an
  amount unconvertible is. It is accepted when the line takes as much either way: "1 batch" of a recipe making 1 batch
  is the whole recipe, and still is once it makes 24 cookies. A sub-recipe line may have no quantity ("as needed"): it
  is shown unscaled, and flagged when its recipe is scaled.
- <a id="measured-weight"></a>When the sub-recipe's yield is not a weight ("2 layers", a volume such as "1 l", a label,
  or none), a weight amount ("400 g") is converted through its **measured weight**, what the whole recipe weighs: 400 g
  of a sponge weighed at 1200 g is ⅓ of it. A line choosing one of the sub-recipe's variants takes that variant's
  measured weight, which its `set_meta` may override, so editing that variant's weight is checked against those lines
  (and against patches switching a line to it) too. A weight yield is used first, and a volume or count amount never
  uses the measured weight. With no measured weight the factor stays unknown and flagged, never guessed; saving refuses
  such a line, and removing a measured weight that a line or a variant's patch line relies on is refused like a yield
  change. So is an edit that moves a line between a yield and a measured weight already stored and so changes what it
  takes (#407): 250 g of a recipe making 500 g and weighed at 1000 g is half of it, and would be a quarter once it makes
  "2 layers". Two such weights within 1% of each other count as one (1 lb, and 454 g on the scale). Setting a variant's
  weight beside an extra yield by weight is checked the same way, and so is clearing it, which leaves the line to that
  yield or to the base's own weight. The refusal says both weights, and the one that keeps the amounts when there is one
  that would be saved. A new number for the yield or weight the line is already taken from is the cook's to give, and is
  saved. The form nudges the cook to weigh a recipe whose yield is not a weight or a volume; the nudge stays in sight
  while the weight, the yield label and the tin size are folded under "More details" (#388), which opens by itself when
  a recipe has any of them, when a new error or note lands on one even after the cook shut it, and when something in it
  takes focus; complexity stays out of it. In the form a sub-recipe line has a switch (#388): *Batches* (no unit or a
  multiple, the word after the amount "batch" or "batches"), the sub-recipe's counted yield by its own word where it has
  one (its main yield, else the first extra yield, in a free-text or counted unit: *Biscuits* for "16 biscuits"; a line
  in that word is that yield even when it is a multiple's word, "1 batch" of a recipe making 2 batches, as the server
  reads it), and *Weight*, offered only when a batch's weight is known, the amount is empty (to say what is missing) or
  the line is already in a weight. Any other unit ("3 cups") has the unit picker, as does a unit with an error. The
  other ways are read back beside it ("= ½ batch · 4 biscuits · 300 g") with what the sub-recipe makes and weighs, from
  its view (its variant's, for a line choosing one): a batch weighs its yield in a weight unit, else its measured weight
  where the server takes a weight through it, else an extra yield by weight. Switching rewrites the amount and unit as
  the cook could type them, rounded as the read-back is (a fraction to twelfths, else three significant digits, never 0;
  grams whole from 10 g): 2 batches of a 450 g genoise → 900 g; 300 g of a 600 g chantilly → 1/2 x; ¼ of 16 biscuits → 4
  biscuits. Where it cannot, it says what is missing and changes nothing. One polite live region per line says the
  read-back once typing settles. The server reads and checks the line as before. Scaling to a target weight works the
  same way: the scale control (recipe view, variant view and both shopping lists) offers *To weight* in g, kg, oz or lb
  whenever the recipe has a measured weight and its yield is not itself a weight (that one scales to a weight through
  *To yield*), and says why it is off otherwise. A 2-layer sponge weighed at 1.2 kg scaled to 1.5 kg is ×1.25. The
  target is kept in the URL (`?weight=1.5&weight_unit=kg`, or `w1.5kg` in a shopping list entry) so it can be bookmarked
  (#175).
- <a id="extra-yield"></a>**Extra yields** (#257). A recipe's main yield may be followed by up to 5 extra yields, in the
  cook's order, the same batch in other terms: a buttercream that makes "1 batch" also makes "6 cups" or "30 cupcakes"
  (to frost); a batter that makes "2 layers" (8″ round) also makes "18 cupcakes" (muffin tin). The view reads "Makes 2
  layers (8″ round) · or 18 cupcakes (muffin tin)". Every yield scales with the recipe; one counted in items that stops
  being whole is flagged as the main yield is ("22.5 cupcakes"), and every tin is flagged whenever the factor is not 1.
  A free-text unit is one word in the singular and the plural, so "6 cookie" of "24 cookies" is ¼ of it. A sub-recipe
  line may ask for an amount in any of them: "3 cups" of that buttercream is ½ of it, "18 cupcakes" of that batter ×1.
  The order is fixed and nothing is guessed: a multiple as before; then a weight against the measured weight (when the
  main yield is not a weight); then the main yield; then the extra yields in list order, the first that converts. Each
  yield is in its own measure, so at most one ever converts and the order never picks between two: two yields in the
  same word, singular or plural ("2 layers" and "3 layers", "24 cookies" and "12 cookie") or in units of one kind ("1.5
  l" and "6 cups", where "3 cups" would be 0.47 or 0.5 of the batch) are refused on save, and so is an extra yield by
  weight beside a measured weight, which takes a weight first. An amount that fits none is refused on save and flagged
  when shown, as before, and the save message names every yield. Removing or changing an extra yield is checked as a
  main-yield change is: refused when a line (of another recipe, or a variant's patch) took an amount from it that no
  yield can now give, or, in an older recipe that holds two yields it fits, would now take a different amount ("6
  cookie" of "12 cookie", once only the "24 cookies" are left), allowed otherwise (changing "6 cups" to "8 cups" makes
  "3 cups" ⅜, as changing a main yield would, and "1 loaf" to "2 loaves" makes "1 loaf" ½). Scaling to a target yield
  offers every yield (36 cupcakes of that batter is ×2), on the recipe and variant pages and in both shopping lists
  (#342). An extra yield needs a main yield, and is never in a multiple's word (`batch`, `x`, `recipe`): a line in that
  word is a multiple or a share of the main yield, so the extra yield could never be used. Servings stay apart: "Serves
  8" is never an extra yield. A `PUT` of a recipe that leaves `extra_yields` out keeps the stored ones, so a client from
  before them cannot erase them; `[]` removes them. *Variants:* a variant has its base's yields, extra ones
  included, unless its patch sets its own (patch format v2, [ADR-0007](../adr/0007-patch-format-v2.md)). One that
  sets its own main yield gives its own extra yields too (`[]` for none), since the inherited ones described the
  base's batch, and they are never scaled by a ratio its new yield may not hold to; it may give extra yields alone,
  keeping the base's main yield. A line choosing the variant, or switched to it, is taken against the variant's yields
  and measured weight (12 cupcakes of a variant making 24 are ½, where of its base's 18 they are ⅔; "1 batch" of a
  variant making 2 batches is ½), and scaling the variant to a target yield offers its own (36 of its 24 cupcakes is
  ×1.5). Its yields obey the recipe's rules as it resolves, and changing them is checked against the lines taking it,
  as a recipe's yield change is; a base's yield change no longer concerns a line whose variant sets its own, and a
  base edit that would break a variant's own yields under those rules (a measured weight beside its own extra yield by
  weight) is refused, naming the variant.
- Servings ("Serves 8", or "8–10") and the measured weight scale with the factor. Servings show as whole numbers, each
  end rounded *down*, so a scaled recipe never claims more servings than it makes: 8–10 at ×1.5 is "Serves 12–15", 8.33
  at ×1.5 is "Serves 12". A low end under one shows only the high end ("up to 1"), and both under one is "less than 1".
  Fractional servings are not flagged: rounding down already says nothing untrue.
- <a id="leavening"></a>Quantities that do not scale cleanly are flagged, not silently changed: eggs and other counts (a
  free-text unit included) that stop being whole, leavening (it does not scale linearly; set per ingredient as yes or
  no, and no diet flag, since "not a leavening" is a safe default), tin size, times, and a yield counted in items that
  stops being whole ("2.5 layers"). A share of a sub-recipe in its own free-text yield unit ("6 cookies" of a 24-cookie
  batch, ×1.25 is 7½ cookies) is not flagged as a count: it is a share of the batch, whose own lines are flagged if they
  need it.
- Step text does not scale: a number typed into it stays as written. Once the recipe is scaled, a step is flagged to
  check only when it says a time, a heat or an amount, in its text or in its own time and temperature fields (#381,
  `domain/step_checks.py`): a warning on "Shape into balls" would hide the one on "Bake 30 minutes". Any number counts,
  in
  digits or words, and so do words alone for a time, a heat, a measure or a vague amount ("overnight", "over low",
  "כוס",
  "some milk"), in English and Hebrew. What is unsure is flagged, and so is any text that shows no sign of being in
  either
  language: a common English word not shared with German, Dutch, French, Spanish, Italian or Portuguese, or a short step
  made only of common English cooking words ("Simmer.", "Line a tin."). A few plain non-amounts are not: "one at a
  time",
  "cut in half", "remove from the heat", "return to the heat", "the mix from step 2" (but a step number beside words
  about
  a hob is flagged), בבת אחת, כל עוד, משני הצדדים. Hebrew joining letters are read in their order (ו, ש, then one of ב,
  כ,
  ל, מ, or ה), so "הבלילה" (the batter) is not read as "night". "An onion" is not caught. One banner on a scaled recipe
  says that what its steps say is not scaled.
- A closed sub-recipe line names what is flagged inside it, by recipe, each linked to that recipe's page at the scale it
  is
  made here: "Vanilla sponge: check the tin size and step 2 (times, heat or amounts)". With nothing flagged it says
  nothing.
- <a id="portion"></a>An input from an earlier step takes a fraction only; an input with no portion uses the whole, or
  whatever is left. Only a step's portions of its input lines scale: an amount ("reserve ½ cup") scales with the line, a
  fraction ("half the filling") stays that fraction and shows what it comes to ("½ of the filling (≈ 200 g)"). An amount
  scales by its own line's ratio, so "1 can" of
  "2 cans" ×2 is "2 cans" of "4 cans". Portions of one line or step that add up to
  more than the whole (past 1 %) are flagged on save and in the view, not refused; an amount of a range is measured
  against its high end.
- <a id="where-worked-out"></a>**Where it is worked out.** The server scales, converts and words every amount
  (`domain/scaling.py`, `display.py`, `recipe_display.py`); a client shows the text it is sent. For the offline copy,
  the web app is to scale and word amounts itself from a scalable copy the server prepares (everything except
  multiplying and wording amounts, already worked out), with `display.py`'s rules, the factor for a target yield or
  weight and the flags that depend on the factor (`scaling.py`) mirrored in TypeScript and kept in step by a generated
  corpus both sides run: decided in [ADR-0008](../adr/0008-scaling-on-the-device.md) (#413), not built yet.
  Online the server's answer is the one shown.

<a id="shopping-list"></a>**Shopping list** (#66)

- From a recipe or variant page, at the scale and units shown: the resolved, scaled tree (every sub-recipe in the
  variant its line chooses) is walked and each ingredient's lines are added up from their normalised quantities,
  so 45 g + 120 g + 25 g butter is 190 g. Grams and millilitres of one ingredient add up through its density; without
  one they stay two totals.
- Eggs (any ingredient weighed by region) are merged in grams, never as one count across regions: a US large egg (50 g)
  and an EU large egg (60 g) are different eggs. Every part with grams is summed in grams. With a kitchen region set, a
  part of a recipe of unknown region is taken as the kitchen's own size (2 large of no region in an EU kitchen are 2 EU
  large, 120 g) and merged; that is an assumption, the author's decision on #66, so the total always says it ("2 assumed
  to be EU/UK sizes"), on screen and in the copied text. With no kitchen region there is nothing to assume, so such
  parts are a count of their own beside the grams, "1 large (region unknown)", never folded in (rule 7); so is a part
  whose size the kitchen has no weight for (an extra-large egg of no region in an EU kitchen).
- Under metric weight, a merged egg total is given in the kitchen region's eggs by the translation rule (L first within
  5 %, else the smallest error, a tie to L), unless every part is a count of the kitchen's own eggs, in any sizes (2 EU
  large + 1 EU medium in an EU kitchen stay 171 g: they are its eggs already). A total may land between eggs, so where
  no whole count fits it is rounded to the nearest half by the same rule, and where even a half is more than 5 % off, to
  one decimal in the default size: worked through for an EU kitchen (M 51 g, L 60 g), 2 US large + 1 EU large = 160 g
  are 3 medium (153 g, −4.4 %); 1 US large + 25 g of egg = 75 g fit no whole egg (1 L −20 %, 1 M −32 %) and are 1½
  medium (76.5 g, +2 %); 2 US large + 2 large of no region taken as EU = 220 g fit no whole egg (4 L +9.1 %, 4 M −7.3 %)
  and are 3½ large (210 g, −4.5 %); 1 US large + 1 EU large = 110 g round to 2 L (+9.1 %) and 2 M (−7.3 %) whole or by
  halves, so are 1.8 large (108 g). The summed grams are always beside the count ("≈ 1½ medium (75 g)"), so no amount is
  lost. A total including a range is not translated, as for a line.
- Adding parts of one unit needs no conversion, so it is no guess: other counts with no weight per item are summed as
  counts of one count unit (a bare number is a piece; unit names read through the units registry, so "clove" and
  "cloves" are one) and one item size: 3 lemons + 4.5 lemons is 7.5 lemons. Different sizes or count units stay separate
  counts, never one number. Grams are shown beside such a count only when every part of it has them, never a partial
  gram sum. A free-text unit, scaled as a count (#158), is summed by unit, folded by `inflection.fold_unit` (case, the
  irregular nouns of #124 such as "bay leaves", and a plain plural ending) so "can" and "Cans" are one unit, and shown
  in a spelling typed for that number ("1 can" + "1 can" read "2 cans"): 2 cans + 4 cans are 6 cans, a can and a jar, or
  a small and a large can, stay apart, and none converts to grams. Amount words with no number ("a pinch", "a dash", "a
  handful", "a splash", "a knob", "a drizzle": the ingredient parser's vocabulary) are summed by word, "2 pinches, 1
  dash", counted as written and marked not scaled, as scaling leaves them.
- Nothing is guessed (rule 7): any other line with no normalised quantity (to taste, no amount) is listed beside the
  total with why, and so are the lines of a sub-recipe whose amount is unknown ("as needed", no yield), which is
  flagged, as is a sub-recipe with no lines.
- Optional lines, and everything under an optional sub-recipe line, are a total of their own, kept out of what the
  recipe needs: whether to buy them is the cook's call. A range counts at its high end, the most needed.
- Totals show as lines do: eggs count first when every part is one size from one region; no packaging. Grouped by the
  ingredient's top-level category (#178): the groups alphabetical by name, the uncategorised last under *Other*, each
  group's items alphabetical; a list with no categories at all is one alphabetical list. The response sends each item's
  top-level `category` with the items in that order. Copy as plain text (each group under its heading) or print.
- **To shop with** (#380): one flat list of rows to tick, in that order, or the same rows *By aisle* (the groups, each
  folding, counting what is left in it). A ticked row goes to *In the basket*, or stays, muted, in its aisle.
  - A row says what to **buy**. A total that reads as a fraction of a whole item (a unit the units registry knows as a
    count: a bare number, a clove, an egg, a stick) is rounded up, with the need beside it: "2, needs 1½", "4 large,
    needs ≈ 3½ large (220 g)". It is rounded from the number shown, so 2.1 lemons, which every page reads as 2, are 2 to
    buy; the row then says "needs a little over 2" (`needs_over`), and the note under the list says only that some
    amounts are rounded up. A weight, a volume or a free-text unit ("1½ cans": any word can be typed there) is never
    rounded, and no pack size is claimed. The server says it (`buy_text`); a recipe's share, being a need, has none.
  - Caveats go beside the amount, never in it: its weight, "the most needed, from a range", "not scaled", "region
    unknown", "2 assumed to be EU/UK sizes", "+ to taste". Why a total is not in the chosen units is said once under the
    list, naming the items. A part whose share is unknown is never the amount: the row reads "amount unknown", with "150
    g as written" beside it. An optional amount is a note ("optional: 50 g"), or, for an item only optional lines ask
    for, the amount, noted "optional".
  - **Probably at home**, folded to names below the list and left out of its count, starts with the seeded catalogue's
    water and salt (*staples*), by id, so renaming or translating them changes nothing. The cook moves any row there and
    back.
  - **On the device only** (localStorage, versioned keys, ignored where unreadable): the ticks, what is at home, and the
    layout. A tick keeps what each recipe on the list needed of the item when ticked (`needs` of its share: unrounded,
    the same in any units, in grams wherever a density gives them) and what its row said to buy. It covers only what the
    recipes still on the list needed then, and holds while that covers what is needed now or, until one of them leaves,
    while the row reads the same to buy (2 lemons for 2 and for 2.2). A recipe and its variant are two entries, and two
    copies of one are told apart by their place, and by their scale once one leaves or comes. A stored tick without each
    recipe's needs is dropped. More to buy, or a new kind of amount, brings the row back with "more than when you ticked
    it"; less leaves it ticked. So the flour ticked for a cake is not ticked for the tart (or the cake's own variant)
    that replaces it, and a recipe added to a ticked list brings back what it needs more of. Each recipe's own list has
    its ticks, and so has my list across recipes: one set, whatever recipes are on it (#472). The 20 lists ticked last
    are kept. What is at home is for every list.
    Signing out, or in as another account, forgets the ticks and what is at home, as it does the chosen recipes. Syncing
    them between devices would need a table and is not built.
  - **When the list cannot be read again** (it is not in the offline copy), it stays as last loaded, to tick, copy and
    print, and says so. The recipes, scales and units, folded above it, open by themselves only when there is no list to
    show or the server refused what they ask for.
  - Copied text says what is left to buy, without what is ticked; what is at home is named in a last line ("Not listed,
    probably at home: Salt, Water"). Paper shows every row, folded aisles included.
- **Across several recipes** (`/shopping-list`, reached from the header's *Shopping* link, which counts the recipes on
  it): the cook picks recipes and variants, each with its own scale (a factor, a target yield or a target weight), and
  gets one list summed by exactly the rules above, sub-recipes included. Each row opens to where its total comes from
  ("Butter 475 g: Cake 375 g, Cookies 100 g"), each recipe's share summed by the same rules on its own lines (a count
  the whole list sums with no grams is counted in each share too, so the shares read as the total does: "Lemons 7.5:
  Cake 3, Tart 4.5"; and where the total is given in the kitchen's eggs, each share is given in the same size and steps,
  whole, halves or tenths, the total's count apportioned by the shares' grams, each rounded down and the steps left over
  going to the largest remainders, so the shares always add up to the total: 2 US large (100 g) and 2 large of no region
  taken as EU (120 g) are ≈ 3½ large, Cake 1½ and Tart 2; three US recipes of 1 large egg each, 150 g, are 3 medium, 1
  each, not 0 each); a line not added up says which chosen recipe (and sub-recipe) it is in, and so does a flag. The
  same recipe may be chosen twice, each at its own scale; a variant and its base may be chosen together. Variants
  needing review are listed once, wherever in any tree they are. At most 30 recipes (`POST /api/shopping-list`, 422
  above): a read sent as a POST, because each chosen recipe is a record with optional fields that repeated query
  parameters would carry only as parallel lists.
- **Nothing is stored on the server** (no schema): the selection lives in the page URL
  (`?r=<recipe>[_<variant>][_x<factor>|_y<yield>[_u<unit>]|_w<weight><unit>]`, repeated; bookmarkable; `_u` names the
  extra yield a target is in, none for the main yield), and in the browser (localStorage), which remembers one list,
  *my list* (#472): the header link opens and counts it. A recipe or variant page's *Add to list* adds it, at the
  scale shown, to my list, whatever list another tab shows, and stays on the page (#390): it says so there ("Added to
  your list, which now has 4 recipes"), with *Open your list* and *Undo*, including when the recipe was already on it
  (it is then on it twice, both added up), or that the list is full. Pressed again at the same scale it adds nothing.
  *Undo* takes off only the copy that press added, and is not offered once that copy was removed or rescaled in
  another tab. An address that holds what my list does, in any order, opens my list: from then on its history entry's state marks
  it, and what the browser remembers wins over the address: Back, a reload and a tab left open all show what was added
  since. Only Back and Forward among the changes just made on the list page itself undo and redo them. Any other
  address is a *list from a link*: it is shown, with Copy and Print, beside my list, which it never changes or
  replaces by itself. It says so ("This is a list from a link. Your own list (3 recipes) is kept as it is."), its
  ticks are off ("Make it your list to tick things off"), and it offers *Make it my list*, which replaces my list at
  once, *Add to my list*, which adds its recipes after mine (a recipe on both is then on it twice, added up; a full
  list takes what there is room for and says how many it did not) and opens my list, each with *Undo* while my list
  is as it left it (it brings back my list and its ticks, keeping those made since, and the list from the link),
  and *Open my list*. An address with no recipe it can read says so and offers only *Open my list*. Changed on
  the page, it stays a list from a link until it holds what my list does. So the address is for opening a list, from
  a bookmark or on another device; it is not where the list is kept. A saved, named menu would need a table and is not
  built.
