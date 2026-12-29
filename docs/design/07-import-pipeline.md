# Import pipeline

Every source is turned into the same draft format and nothing is saved until it has been reviewed against the original.

1. **Capture.** Take a URL, a PDF, a photo, or typed text, and store the original.
2. **Extract.** For websites, read the page's embedded schema.org Recipe data first, else its readable text by rules (as
   typed text is, #173). For PDFs, photos, and pages neither reading drafts, a vision-capable language model extracts
   into the draft format.
3. **Structure.** Parse each ingredient line into quantity, unit, ingredient, and prep note. Match ingredients to
   existing ones or propose new ones.
4. **Link steps.** Suggest which lines each step uses. This is optional and can be skipped.
5. **Review.** Show the draft beside the original, asking about low-confidence fields, unmatched ingredients, and
   unusual quantities.
   - **Asks only what it must** (#376). A summary at the top counts what needs the cook, each a link to its line; it is
     derived from the draft as it stands, so it reaches zero as things are answered. Every ingredient line stays in the
     original's order as one row (amount, name, "Edit"). A line is a *question box* with one-tap answers only for: no
     ingredient matched, a part or a whole line not read (*low*), an amount that is written but not read, a range (use
     its low end, its high end, or keep it, counted at the high end), or an unusual amount. "Edit line", like "Edit" on
     a row, opens the form's own inputs under the line as the original writes it.
   - **A line that says no amount is not asked about** ("Salt", "Oil for frying"): it is read as written. It is asked
     about only when its text holds a number, in digits or in words, or a word for an amount ("juice of half a lemon",
     "some parsley", English and Hebrew); the line parser decides, and serves it as `quantity` in `assumed`.
   - **An answer says what it does.** "Keep as written" is offered only where the amount's text is kept; with none, it
     is "Leave it without an amount", and the box says that none is saved. "It is right" vouches at once for every part
     read unsurely, so its sentence names every part. "Back to what was read", in the open inputs, puts the line back as
     the import read it, its answers taken back and its questions asked again, but for the group it is in. What was read
     is not stored apart from the draft, so on a line changed or answered in an earlier visit it is "Back to how you
     left it".
   - **A dot** marks a small guess that needs no answer: a unit the letters could mean another for ("T"), a bare count
     or a name that may hold more, a name put before its amount, an ingredient matched loosely; also a recipe field a
     page's data was read into with an assumption. It goes when the field is edited. *Medium* alone never sets it, since
     a model's and a typed text's drafts are medium throughout: `assumed`, the parts the line parser itself assumed
     something of, does. It and `range_low` are worked out when the draft is served and never stored. US cups and the
     like are said once in the summary, and so is who did the reading: a model, a model whose last reading failed
     (leaving what was there, a model's or our rules', which the import does not record), or our rules over typed text
     or a page's text. All of these say to compare with the original. Only a draft of a page's own recipe data is said
     to be as that data gives it.
   - Saving refuses what it did before: anything *low* not answered, and a line with no ingredient. A question about a
     range, an amount seen but not read, or an unusual one never holds it up.
   - On a phone the original opens as a sheet over the page with "Show source" (the "Original" button before #485; where
     the review has "Save draft", it is in the bar's "⋯" menu), at the line being worked on, the page behind it held
     still; from 64 rem it stands beside the form. A variant's own editor on the page of a base with variants keeps the
     older marks.
6. **Save.** Write the recipe and rebuild its resolved row.

**Notes**

- Manual entry uses the same review form with an empty draft.
- **An ingredient line** (#375) is one card wherever lines are edited (the recipe form, a draft, the variant editor, an
  import's review; `LineFields`): a row of amount, unit and ingredient, a row of prep note, "Optional" and "⋯", which
  opens in place on the size, adding an empty line just above or below it in its group with the cursor in it (#483),
  moving or removing, and, where the page has no heading to name it (the variant editor, a variant in an import's
  review), the group. Something set there is said on the closed card, and an error there holds it open. A sub-recipe's
  "Variant" choice stays on the card, and the picker offers variants by name too, in all of them (#425). In the recipe
  form a group's label is a heading above its lines: still only the lines' `group_label`, so a new heading comes with an
  empty line, naming it names every line down to the next heading, and moving a line past one moves it into that group
  without changing its place. A heading that saving would lose does not stay: once left, one without a name goes and its
  lines join the group above, and two in a row with one name are one (`settleHeading`), each with a note where it stood.
  Each group's lines are a list of their own, named after it. Typing an amount with a weight or volume unit ("250 g")
  sets the unit unless the cook chose one, and it stays while the text starts with it ("250 g (about 1 cup)"). Left, an
  amount that is only the number and that unit becomes the number ("250"), where storing, showing and exporting it come
  out the same (`tidyAmount`; `backend/tests/fixtures/amounts/tidied.json` holds both sides to that): an export writes
  an amount as typed, so "250 grams" and "250g" stay. An import's review keeps every amount as typed. The server still
  reads the number. The number stored is said under the amount only where the text does not already say it ("2-3", "1/2
  cup (120 g)").
- **Pasted lines** (#426). The recipe form (new or edited recipe) has "Paste lines" under its ingredients: plain text,
  one ingredient to a line, read by `POST /api/ingredient-lines/read` with the import's own line parser
  (`schema_org_draft.draft_line`) and matching (`match_draft`), no model asked, nothing stored or created
  (`domain/pasted_lines.py`; at most 100 lines, 20 000 characters). A list marker before a line is dropped (a bullet or
  dash, a checkbox, "a)", "2)", or "1." before an amount of its own: "1. 5 g salt"; never a leading amount, so "2 eggs",
  "1.5 kg" and "3. eggs" keep theirs), and a line that is only a marker is passed over. A heading names the group of the
  lines after it: a colon heading as the import reads one (`text_recipe.is_colon_heading`, "לקרם:" being "קרם"), or a
  short unreadable line; neither holds a number, ½ included. "For the icing: 200 g sugar" is that heading and then the
  line, but for a word saying how the line is used ("Optional:"). One naming the whole list ("Ingredients") is passed
  over, and a notes or method heading ("Notes:", "הערות:") is passed over and ends the groups. The text is only read
  (rule 8). What was read is shown first, each line ticked: amount, ingredient (the catalogue's name, or the name as
  written, marked as not in the catalogue) and note. A line it could not read is shown but cannot be added: "Back to the
  text" keeps the text to fix and read again. "Add these N lines" adds the ticked ones as ordinary line cards after the
  last line, under a pasted heading in its group and otherwise in the last line's; nothing joins the recipe before that.
  A line matched to no ingredient joins with none (saving asks for one), the focus on its ingredient box, which starts
  with the name proposed for a new ingredient as the import review offers it, and a note naming it, to choose or create
  there. Not in the variant editor or an import's review yet.
- The most likely errors are unit misreads (tsp as tbsp) and dropped fractions, so quantities get the most review
  attention.
- <a id="quantity-check"></a>**Unusual quantities** *(#143)*: `POST /api/quantity-checks` judges baking soda, baking
  powder, salt and active dry yeast as a share of the flour weight. The flour weight is the summed grams of the seed's
  all-purpose, bread, whole wheat, cake, self-rising and rye flours; cornstarch and oats don't count. Each line is
  weighed as saving weighs it (an amount retyped as text is read by the same reader), with the catalogue's current
  density and item weights. The typical ranges are kept in code (`domain/quantity_checks.py`) with their sources, keyed
  by seed ingredient id, so there is no schema change:

  | Ingredient | Typical | Hint above |
  | --- | --- | --- |
  | Baking soda | 0.9–1.8 % (¼–½ tsp per cup of flour) | 3.6 % |
  | Baking powder | 1.8–4.6 % (½–1¼ tsp per cup) | 9.2 % |
  | Salt | up to 2.5 % | 5 % |
  | Active dry yeast | up to 3 % | 6 % |

  A line is a hint above twice its typical high, so a tsp read as a tbsp (×3) is caught and ordinary variation is not.
  The hint asks "Did the source mean 1 tsp?" only when the same number in the next smaller unit of the same system
  (tbsp→tsp, cup→tbsp, and the Israeli כף→כפית, כוס→כף) lands in the typical range, with a 10 % margin. At half the
  flour weight or more, the flour may be what is wrong, so the hint names the flour lines too, with no question. Salt is
  judged only beside a leavening or yeast (a dough or batter), since flour for dredging or thickening says nothing about
  how much salt a stew takes. Too little is not a hint, and neither are cook-created ingredients. A line with an amount
  but no known weight (a free-text unit, no density) is listed in `unweighed`, so the review can say it was not checked.
  One flour line of unknown weight (a free-text unit, no density, an amount that cannot be read) or no flour at all
  leaves every line unchecked, and the response gives the reason so the review can say so. A hint is text for the cook
  (rule 7): it never changes a value, is never stored and never blocks saving, and the question is never a one-tap fix.
  The review shows a hint under its line with "Looks right" to hide it (for that amount only: a retyped amount is judged
  again), and says on a line when its amount could not be weighed. It checks again 400 ms after an edit, and sums up at
  the top: "2 amounts to check", or "Amounts not checked: no flour weight" (or a failed check).
- The model's output is validated against the draft schema; anything that fails is shown as raw text to fix by hand.
- Sub-recipes and variants are not linked automatically on import: a line naming a recipe is only offered it, and a
  draft becomes a variant only when the cook saves it as one (#275, below).
- **How full a measure is** (#384). A word between an amount and its unit saying how full it is ("1 heaped tbsp", "1
  level tsp", "2 scant cups", also heaping, rounded, generous), or right after a Hebrew spoon or cup ("1 כף גדושה",
  "כפיות שטוחות", "כף מחוקה": heaped, level, in each gender and number), is read past: the line is read as "1 tbsp
  sugar" would be, and the word is put first in the note ("heaped"), so nothing written is lost and the amount converts
  and scales. One such word per line; without a number before it the English word stays where it is. A line still unread
  once the word is left out ("1 heaped tbsp", "1 כף גדושה", "1 heaped tbsp, sugar") stays unparsed, as "1 cup, packed
  brown sugar" does.
- <a id="parsed-line"></a>**A parsed line** (#42) is an ingredient line split into quantity, unit, ingredient and prep
  note, each part with a confidence: *high* (read as written), *medium* (read with an assumption the text does not
  state: an unqualified cup taken as US, a bare count, a one-letter "T") or *low* (written but not read, so left unset).
  A **dual unit**'s metric amount is preferred when it is one bracketed number, the other kept as the alternate; "1 (14
  oz) can" is one can, the bracket (here not metric) the **package size** of each. Text that cannot be read without a
  guess (two amounts added, "1 cup plus 2 tbsp", an unreadable range, no ingredient) is an **unparsed** line, kept whole
  to fix by hand.
- **Amounts in brackets** (#438). After an amount, a bracketed metric one is preferred, as in Units and scaling. Three
  more readings are assumptions, so amount and unit are *medium*. (1) A bracket holding only an amount with a unit is
  the line's amount when the rest of the line says none, in digits or words: "cream (200 ml)", wherever the bracket
  stands; not in a step ("Pour over the cream (200 ml)"). (2) A bracketed metric amount that contradicts a cup, spoon or
  other non-metric volume wins, as the more precise figure, and the cup is kept in the amount's text: "1 cup (200 ml)"
  is 200 ml. A weight ("1 lb (300 g)"), a metric amount or a range it contradicts is still left unread. (3) One
  container (a can, jar, packet, bag, tub, "tasse", פחית, חבילה, מיכל, גביע, …), written with "1", "a" or "one", is the
  metric amount beside it, wherever it stands: "1 can tomatoes (400 g)", "1 (400 g) can tomatoes" and "1 x 400 g can
  tomatoes" are 400 g, since a can has no usual size. The container, with a size word, goes from the name to the
  amount's text ("1 can (400 g)"). With no bracket, an amount that ends the line right after the name, a comma or a dash
  at most between them, is read the same way with the name *medium* too ("מיכל שמנת 250 מ"ל", "1 pack butter, 50 g"; not
  "1 bag potatoes, cut into 50 g"). The "1" of a mixed number is no container count: "1 1/2 kg bag flour" is 1.5 kg.
  With no count, a Hebrew container word, or an English one before "of", is read the same way with the name *medium*
  too; any other English one stays in the name, also *medium*, since it may be the food's own word ("pack choi (200 g)"
  is 200 g of pack choi, "can tomatoes (400 g)" 400 g of "can tomatoes"). Several containers, and one with no single
  metric amount, are counted as before; a tub's words are no unit of their own. A bracket saying one amount in several
  units ("14.6 oz / 423 g", split by "/", "=", a comma, "or" or "או") is read as its metric one in these rules and after
  a cup or a weight, when exactly one is metric and each other agrees with it within 10 % (an "oz" beside a volume is
  taken as a fluid ounce: "13.5 oz / 400 ml"); beside a metric amount, a range, or a weight it contradicts it stays a
  note. The amount's text keeps only the metric one, so that saving reads it. Anything else in the bracket ("200 ml
  each", "200 g / 1 cup", "1 kg, 200 g") leaves it a note.
  - In pasted text and a page's plain text, an amount only in a bracket does not make a line an ingredient by itself,
    since steps and equipment have them too ("Dust with flour (20 g)", "Loaf tin (900 g)"). Such a line counts only
    inside a list: right under its heading or another of its lines, or before the method's heading, and never when it
    starts with a step's verb. The verbs known only for this rule do not end a list at a line without an amount ("Glaze
    for the cake").
- **Hebrew lines** (#181) are read by the same line parser: Hebrew unit words (the Israeli measures and metric aliases,
  above), package words as free-text units (פחית, חבילה, שקית, קופסה, …), קורט as an amount with no number, like "a
  pinch"; number words (חצי, רבע, שליש, and only the construct שלושת רבעי and שני שליש, since "3 רבעי עוף" is three
  chicken quarters; one to ten in every gender and construct form) and "וחצי" (and a half) after a whole number, read by
  the save-time quantity reader too, so a typed "חצי" with no quantity saves as ½, but never checked against a quantity
  sent with it (such text was free text before, so older lines and exports still load); a unit word in the singular with
  no number is one of it ("כוס סוכר", "כוס וחצי" is 1½, "כוס ורבע" 1¼), its quantity text kept as written. "(לא חובה)",
  "(אופציונלי)" and "(רשות)" mark a line optional, as "(optional)" does. "X או Y" keeps X as the name, so it can match
  the catalogue, at medium confidence since a match brings X's diet tags and Y's are not seen, and "או Y" opens the prep
  note; an English "or" is left in the name as before. A number after its noun ("ביצה אחת") is not read, and "או", "עד"
  or "ועוד" after a number, or a part joined to its unit ("כוס וכף", "2 כוסות ורבע"), make the amount unreadable, as
  "or", "to" and "plus" do.

<a id="import-job"></a>**Import jobs, originals and drafts** *(decided in #39)*

- **One job per capture**, in the `import_job` table: created in *review*, then either saved (the only transition) or
  discarded (the row and its original deleted). A failed capture (a refused URL, an unreadable upload) makes no job: the
  request answers 422, 413 or 415 with the reason, and nothing is left behind.
- **Capture runs inside the request**, in the server's thread pool, and so does extraction by our own rules; at most 4
  URL imports run at once, and a fifth is refused (429) rather than queued. Model extraction (#45) ran inside the
  request too, until #360 made it a background job (below, *A reading as a background job*): a minute or more in one
  request was lost to a phone that slept, a proxy's time-out or a reload, after its cost was paid.
- <a id="original"></a>**Originals** are files under the data dir, `imports/<random hex>.<ext>`. The server picks every
  name and takes the extension from the content, never from the client's file name or the URL; a CHECK constraint and an
  app-side pattern both hold the name to that shape, so even a tampered row cannot point outside `imports/`. Each is
  written to a temp file and renamed, before its job is inserted; a failed insert deletes it, and a start-up sweep
  deletes originals no job refers to (and temp files) once they are an hour old.

  | Source | Accepted when | Limit | Stored as |
  | --- | --- | --- | --- |
  | URL | the fetcher returns an HTML or XHTML page | 5 MiB (the fetcher's) | the bytes as fetched |
  | PDF | its first bytes are `%PDF-` | 64 MiB (what `import_job.size_bytes` allows) | the bytes as uploaded, streamed to disk in 1 MiB chunks; never opened by the pipeline |
  | Photo | a JPEG, PNG or WebP signature | 10 MiB, and the photo pixel limits | re-encoded upright, at most 4096 px (so a cookbook page stays legible), metadata stripped |
  | Typed text | not blank | 100 000 characters | UTF-8 |

  Anything else is refused (415), HTML included: a page is only ever fetched. The hash (SHA-256) is of the bytes as
  received.
- **Duplicates are flagged, not refused**: a job lists the other jobs with the same hash or the same final URL.
- <a id="draft"></a>**The draft is versioned JSON, not tables.** A draft is transient, edited whole, never searched, and
  deliberately looser than a recipe, so tables would duplicate every recipe table with each rule relaxed. Draft version
  1 mirrors the recipe body the API takes, field for field: the recipe's fields (each may be empty), region with whether
  it was inferred and its clues, tags, lines (the text as written, parsed or unparsed, and the parsed parts, each
  optional) and steps, with a confidence (*high*, *medium*, *low*) per part; a part with no entry is high. At most 500
  lines, 200 steps and 50 tags; text fields at most 10 000 characters, titles and names 200, a line 500. Every string is
  cleaned: control characters other than tab and newline, and the bidi embeddings and overrides (U+202A–U+202E),
  removed, CRLF made LF, NFC applied; the marks and isolates Hebrew uses are kept. A new optional field keeps the
  version; a breaking change bumps it, with an upgrade on read. A draft of a version this Recipeasy does not know is
  shown as raw text and never overwritten.
- **Save draft (#220).** The review can store its form as the job's draft (`PUT /api/imports/{id}/draft`) and leave the
  job in review: the edits, the step inputs the cook confirmed or ticked (`input_lines`, `input_steps`, `portions`, by
  index, as a recipe body has them), the suggestions still open, a measured weight, and which parts the cook has
  checked. A part is *checked* once the cook says it is right or changes it, kept in a `checked` list beside each
  object's `confidence` (the recipe's, each line's, each step's). Checking never raises a confidence: `confidence` keeps
  how sure the import was, `checked` says the cook confirmed it, so neither claims what the other knows (rule 7). A
  checked part carries no mark when the review is opened again, and an ingredient the cook picked or confirmed reads as
  picked by them, never as matched by the import. A line the cook added has no text as written and every part checked.
  All of these are optional fields of draft version 1, so a draft stored before them reads with nothing checked and no
  inputs. Leaving the review asks first only about what changed since the last save of progress. The bar keeps one row:
  "Save recipe", "Save draft" and a "⋯" menu (More actions) with what is used less: "Show source" on a phone, and
  "Discard changes", listed always and usable only while something is unsaved, so that the bar does not change. While
  something is unsaved, "Discard changes" (#485) asks first, then starts the review afresh from the draft as last saved:
  the server's, or the one this page last had from it while offline or when the server does not answer; the review is
  held meanwhile. It deletes nothing; "Discard import", apart at the top, deletes the import. ("Save draft" was named
  "Keep for later" before #485.)
- **New ingredients (#532).** Once "Save recipe" (or a save with its variants) has saved the recipe, the review asks
  the server which ingredients the recipe's lines and its variants' patches use that have no category and no recorded
  flag (`GET /api/recipes/{id}/ingredients-needing-details`, in the order they are first used). The page cannot tell
  by itself: a line's "Create" makes the ingredient at once. If any, the review goes on to an optional last step at
  `/imports/{id}/new-ingredients`, a short card for each, category first: picking one fills in its flags as the
  ingredient form does (#233), the commonest allergens (gluten, dairy, egg) and every flag filled in yes shown, the
  rest folded with a count of how many are filled in. Each card is saved by the ingredient page's own full `PUT` and
  form rules (animal-derived filled in or refused alike), which works the recipe's diet tags out again (#366): the
  ingredient is asked for again first and only the card's category and flags put onto it, so a change made elsewhere
  meanwhile is kept, and one given a category or a flag elsewhere meanwhile is left as it is ("Already filled in
  elsewhere"). A card refused keeps its error and the others stay saved. The list is always the server's answer of
  the moment, never a cached one, and the save waits at most 5 seconds for it before opening the recipe. "Skip, open the recipe" loses nothing, and the step says that
  left empty, the recipe's diet tags read "unknown" (rule 7). With none to list, or no answer, the save opens the
  recipe as before; the saved import's page offers the step again while any still needs details.
- **A photo while reviewing (#220).** The cook can add, replace or remove the recipe's photo on the review screen,
  before the recipe exists (`PUT`/`GET`/`DELETE /api/imports/{id}/photo`). It goes through the recipe photo pipeline
  unchanged (`photos.prepare` and `photos.save`: the size and pixel limits, upright, at most 2048 px, sRGB, metadata
  stripped) and is stored as `import_job.photo` (migration 0024), owned by the job while it is in review: one owner per
  file (a unique index), and a CHECK keeps it to the stored shape and off a saved job. Saving the import creates the
  recipe with that photo and clears the job's column in the same transaction, so the file has one owner at every moment;
  a save the recipe rules refuse leaves it on the job. Discarding the job, or reading its original again (which discards
  the sibling imports still in review), deletes their photos once the delete has committed. Saving progress leaves it
  alone. The start-up sweep and a backup keep it through `photo_paths()`, as they do a variant's (#176). Import jobs are
  not exported, so the export format is unchanged.
- **A suggested photo (#220).** The review can offer a photo the import found: `import_job.suggested_photo` (migration
  0025, the same shape CHECK and one-owner index as `photo`, and never the same file), with `suggested_photo_note`
  saying in a line why a page's photo could not be offered. It is only offered:
  `POST /api/imports/{id}/suggested-photo/accept` moves it to `photo` (the photo it replaces deleted after the commit),
  `DELETE` dismisses it, and saving or discarding the job deletes one never taken. Like `photo`, writing it leaves the
  draft's `updated_at` alone, so it never discards a model's reading in flight; `photo_paths()` keeps it. Where it comes
  from, each through `photos.prepare` (rule 8):
  - *A model's reading of a photo or a PDF.* The output schema has an optional `photo` per recipe: the page, the frame
    size as the model saw it, and the box's edges in pixels from the top left (asking for its own frame, since the
    provider resizes images and rasterises PDF pages at sizes we never learn). `photo_box.read_photo_box` keeps a box
    only with exactly those fields, whole numbers, inside the frame and each side at least 5% of its shorter side (#246:
    on a tall screenshot 5% of the height is a fifth of the width); anything else is dropped, the recipe kept. A box
    whose frame is not the shape of the image or page (to 10%: seen turned, or a confused model) gives none. A photo's
    box is cut from the stored original as fractions. On a PDF page (#246) the PDF worker lists the Image XObjects the
    content draws and where (the matrix from `q`, `Q`, `cm` at each `Do`; text, paths, colour and clipping only surround
    or hide an image and are passed over), following a form into its own content only with its own resources, at most 3
    deep; a `Do` that would draw from resources not its own, a restore with nothing saved, a malformed operator, more
    than 200 images, or a turned page gives the page up. The parent maps the box from the frame (which must have the
    crop box's shape) to page points and takes the topmost image holding at least 70% of it; if that one is drawn
    turned, mirrored or skewed, none. The worker then reads that image's bytes (a JPEG as stored, anything else decoded
    to PNG; device, calibrated, ICC or indexed colour only, no stencil and no `/Decode` but the identity, capped in
    bytes and pixels), never rendering, and the box's part on the image is cut. Cutting one reading's photos stops after
    120 s in all (each worker run has its own limit too). A box given but not cut is logged with why at info level,
    never the image. Known limit: the topmost image is taken, so a decorative overlay drawn as its own image over a
    photo would be cut instead. A reading split into parts counts pages in the whole PDF. Each page is read by the
    worker once, whatever the number of boxes on it, and the last 4 images read are kept: the step photos (#310) are cut
    in page order, so an image holding several is not read again for each. The crops are stored before the transaction
    that stores the reading and deleted if it fails; a crop that fails for any reason is no suggestion, never a lost
    reading.
  - *A URL import's page photo.* The photo the draft names (`image_url`, only ever the Recipe data's `image`), else the
    page's own (#433, `domain/page_photo.py`), the first usable http(s) address of: the link preview tags `og:image`,
    `og:image:secure_url`, `twitter:image`, `twitter:image:src`; the `image`, `primaryImageOfPage` or `thumbnailUrl` of
    its JSON-LD `Article`, `BlogPosting`, `NewsArticle` or `WebPage`, `@id` references followed; the first photo its
    article shows after its main heading and before its method or recipe card, not in a section named for something else
    (in English or Hebrew), whose address names an image file, and never one that shows a step: better no photo of the
    dish than a step's. A page nothing could be drafted from gets one too. The page's own address is not stored, a
    model's reading keeps the photo offered at capture, and that photo is offered for no step. It is fetched at capture,
    so the cook sees what was stored before taking it, through `fetcher.fetch_image`: the page fetcher's rules (public
    addresses only, each redirect re-checked, time limited) with image media types and the photo byte cap. A failure
    leaves a note and never fails the capture. A batch import (`recipeasy-batch-import`) fetches them the same way
    (#250): the server and the CLI share `photo_suggestion.fetch_page_photo`, so their limits are one.
- **Suggested step photos (#310).** The review can offer photos for the recipe's steps, at most 6 a step and 40 an
  import: rows of `import_step_photo` (migration 0030: id, import, stored file, *offered* or *accepted*, whether the
  pairing is a best guess), owned by the import as its other photos are, and kept by `photo_paths()`.
  - *One place says each thing.* The draft alone says which step a photo is for (`steps.N.photos`, ids in order, each
    once in the draft), so a photo stays with its step when steps are moved, inserted or removed. The table alone says
    whether it was accepted. So accepting (`POST /api/imports/{id}/step-photos/{photo_id}/accept`, or
    `…/step-photos/accept` for several, named by id: "Use all step photos" leaves those on no step as they are) and
    dismissing (`DELETE …/{photo_id}`, an accepted one too) never write the draft or its `updated_at`: edits not yet
    saved, and a model's reading in flight, stand. Moving a photo is a draft edit.
  - *One that is the dish itself* can be made the import's own photo (#437:
    `POST …/step-photos/{photo_id}/make-import-photo`), accepted or not. In one transaction its row goes and the
    import's `photo` names the same file, so the file has one owner at every moment; the photo the import had, and a
    dish photo still offered, are deleted after the commit. Like dismissing, it leaves the draft and `updated_at` alone.
  - *Nothing is lost without a word.* An id the import has no photo of (dismissed since, or another import's) is dropped
    when the draft is read or written. A photo whose step was removed stays the import's, listed in its `step_photos`
    but on no step, to be moved, made the recipe's photo or dismissed.
  - *Saving* takes the steps' `photos` from the body, since the form may be ahead of the stored draft. The accepted ones
    become the steps' photos in the same transaction; the rest are deleted after the commit. It is refused (422 at
    `step_photos`) while an accepted photo is on no step. A base saved with its variants keeps its own by its stored
    draft. **An import saved as a variant keeps none**, accepted ones too, since a variant's own steps can't hold
    photos: the review must say so first.
  - *A client that does not know of them* sends a draft's steps without `photos`: each keeps those stored at its place
    while there are as many steps, else they are on no step.
  - *Where they come from.* A model's reading of a photo or a PDF: an optional `step_photos` list per recipe, each entry
    a step's index, `best_guess`, the page and a box as one list of six numbers (as six named fields, Claude refused the
    whole schema as too large to compile), checked by `photo_box` and cut the same way. An entry off the rules is
    dropped, the recipe kept. The dishes are cut first, all within the one 120 s budget. Photos are paired by the
    numbers the text cites (or by captions) when there are any; otherwise by their look and order, marked as a best
    guess; an unsure one is left out. The schema stays under Claude's limits (16 fields of two types, 24 optional ones;
    a test counts them), which is why a step photo's page is always a number. *A web page's* are found when it is
    captured (`import_capture`), while the draft is still in the page's own words: the photo the recipe data names for a
    step (`schema_org.step_images`; one named for several steps, or for the dish, shows none; a step made of directions
    has its own beside the first), else those the article shows beside its words, less any the data names for the dish
    (`domain/article.py`, never marked a best guess: a pairing that is not clear is not offered). They are fetched as
    the page's photo is, 4 at a time, for at most 20 s in all, and photos use at most 4 of the process's 8 DNS lookups,
    so hosts that hang leave room for the next page; one that fails or is late is left out, never failing the capture,
    and none is offered if the draft changed meanwhile. Any source stores its photos through
    `photo_suggestion.offer_step_photos`, right after the draft is stored: it writes the draft, so never while a cook
    may have it open.
  - *Reading again* replaces a photo's or PDF's step photos with the draft they were on, accepted ones too. A page's or
    text's reading brings none, so the import keeps those it had: on the same steps, by place, only when the reading
    found one recipe (the first of several may be another), its draft has as many (a translation does) and the stored
    draft's steps are still, in order and words, those the photos were matched with (`import_capture.captured_steps`
    drafts the stored original again, free). The model reads the original's order, so after a step was moved, reworded
    or replaced the same place may be another step. Otherwise, a second reading by the model included, they are on none,
    for the cook to place. The question asked first says which happens.
  - *In the review*, which step a photo is on is an edit like any other, kept by step key and stored with "Save draft"
    and "Save recipe"; using one, dismissing it or making it the recipe's photo (a choice in "Move to…", asked first
    when that deletes a photo the import has or was offered) is stored at once, and only the photos are taken from the
    answer, so unsaved edits stand. Everything is held while a model reading or a photo change runs. Saving stops,
    beside the photos, while one in use is on no step.
- **The article's introduction (#311).** On a recipe site the real description is in the article above the recipe
  card; the recipe data's `description` is often a short summary for search engines. `domain/article.py` (the reader
  the step photos use) takes the paragraphs between the main heading and the first section, ingredients or recipe card,
  leaving out bylines, dates, ratings, affiliate notices and newsletter or share prompts: plain text, cleaned like any
  imported text, its paragraphs parted by a blank line, at most 3,000 characters. No model and nothing stored: when a
  page is captured with no description in its recipe data (or is drafted from its text), the introduction is filled in,
  marked medium (unsure, but never stopping the save); otherwise the data's description stays. The page is decoded and
  its article read once at capture, with the charset stored on the job, which is the one the review reads it with
  again. The review asks `GET /api/imports/{id}/introduction` for the introduction and the recipe data's own
  description, both read again from the stored original (null where there is none, or for an original that is no
  page), so a draft saved with the introduction in it can still go back. It offers "Use the article's introduction"
  under the description while the two differ; while the introduction is the description, "Use the recipe data's
  description" and, when it was something else again (the cook's own words), "Use the description you had" bring the
  others back. The second is kept by the screen only, until it is closed. A variant's review offers none: a variant has
  no description of its own. A model's later reading, perhaps translated, leaves the introduction in the page's own
  language.
- **Saving takes the reviewed form as a recipe body**, exactly as creating a recipe does, so every recipe rule applies
  unchanged. In one transaction the recipe is created and the job marked saved with its draft cleared; a second save is
  refused (409), and a save the recipe rules refuse leaves the job in review. The job and its original stay as
  provenance and are deleted with the recipe.
- **Serving an original** always sends `X-Content-Type-Options: nosniff`. A page goes out as `text/plain` (with its
  declared charset, if that is a plain token), never as HTML, so it cannot run script on the app's origin; images and
  PDFs go out as their own type. Readable page text for the review comes from the extractor's HTML-to-text step (#41),
  and the review screen shows the original as text or an image, never as raw HTML (#44). A PDF is shown a page at a
  time (#344), never in the browser's PDF viewer: a page with text as the text the PDF worker reads from it (the same
  read as for a model on this PC, #442, cleaned like a draft's text), with "Page N" above it and the line being
  reviewed marked; a scanned page as its picture, which the worker reads out (none whose declared size is over
  40 MP) and the server decodes and re-encodes as a photo upload, under the photo pipeline's own limits on what it
  decodes (120 MP for a JPEG, 40 MP for a PNG or WebP; at most 2048 px a side, metadata stripped). Anything that is
  not a plain JPEG, PNG or WebP once read out, or is over a limit, is a 404; so is a scan the worker cannot decode
  plainly (JBIG2, an unusual colour space), which the review says "could not be shown". The picture is served with
  `nosniff`, a sandboxing CSP and `Cache-Control: private`. Both are read on demand (`GET /api/imports/{id}/pages`,
  `…/pages/{n}/picture`): two reads at once (worker and decode), one past them waits 3 s and is then refused with 429
  and `Retry-After`, and a page number no PDF has starts no worker. Nothing is stored, so an import from before this
  shows its pages the same and the export and backup are unchanged. A text page is never drawn as a picture (no
  renderer reads the file). "Download the PDF" stays.
- **Model extraction (#45)** gets the document only as data, inside clear delimiters, with a fixed system prompt saying
  it is untrusted; its output is forced into a schema and validated before use; the model has no tools that act (no
  fetching, no database, no files); and nothing is saved without the cook's review. Details below.
- **Export and backup:** drafts and originals are not exported (a draft is unfinished work, and an original is a copy of
  someone else's page or book that a shared export would pass on); the recipe's source URL is. Backups copy the whole
  data dir, so jobs in review and originals are backed up.

**Saving a draft as a variant** *(#275 backend and API; #290 the review page)*

A draft that is a variant of another recipe (a card with a base and its variants, a page that is a known recipe with
changes) can be saved as a variant of it rather than as a recipe of its own. The patch format is used as it is
(ADR-0003, ADR-0007); there is no schema change.

- <a id="variant-proposal"></a>**Proposal** (`POST /api/imports/{id}/variant-proposal`, `{base_recipe_id}` or
  `{base_import_id}`): a pure comparison (`domain/variant_proposal.py`) of the base with the draft as the review would
  save it gives the operations, how each line and step was paired, and the problems. It writes nothing. With no base
  given, the draft's `variant_of_import` is the base: its recipe once saved, else its draft.
- **Reading the draft.** A line is compared only as the review could save it: a line kept unparsed, one naming no
  ingredient or recipe yet, one with a part read *low* and not checked, or one whose amount text cannot be read or whose
  amount a line cannot hold (0, say) is a **problem**, left out and reported, never guessed (rule 7). A base line whose
  ingredient has the name of such a line (folded, a final *s* aside) is kept, not removed or swapped: either would be a
  guess, and while any draft line is left out no removal is certain. A step with no text is left out; one with a low
  part is kept and reported, and a time over a year is left empty and reported. A portion typed in the draft is read
  against its line, as saving reads it. A quantity the import took from brackets ("1/2 tsp (3g)" as 3 g) is read with
  the plain number as its text, "3", as the review form saves it (#403).
- **Pairing lines.** Lines pair by ingredient id (or sub-recipe id) in the same group, in order: *certain*. A recipe
  used on several lines is told apart by its variant (#446): the line of the same variant wins, for a line with no group
  in a changes-only draft in whatever group it is (then a *guess*; when several groups have it, the first of them, so
  the review asks about one of the lines it may be rather than another variant's in no group, #471). Without one, the
  first of that recipe in the group still pairs, a *guess* when it is not the only line it could be: another there, or a
  line in the same variant in another group, which may have moved. The removal of another line of a recipe paired by a
  guess is a guess too. Then the same ingredient in another group (or a line with no group in a changes-only draft),
  when it is the one candidate both ways: a *guess*; with two candidates, nothing pairs. Then a **swap**: an unpaired
  base line and an unpaired draft line in the same group, in the same place between paired lines (the same count of
  unpaired lines there on both sides, taken in order) or with ingredients in the same top category, each the other's
  single best candidate: a guess, written as `replace_line`, so steps keep using the line. A tie is never chosen.
  Everything else is a `remove_line` and an `add_line`, the added line after the draft line before it.
- **A paired line** with the same amount, unit (a known unit by its name, a sub-recipe multiple as `x`), size, note,
  group and optional flag gives nothing; one differing only in amount gives a `rescale_line` (a range only when its low
  end scales by the same factor, and within the format's 0.001 to 1000); anything else a `replace_line`. A sub-recipe
  line choosing another variant adds a `switch_sub_variant`.
- **Pairing steps.** The same text, folded: certain. Then a word-level similarity of at least 0.6, or 0.3 in the same
  place between paired steps, each the other's best: a guess. A paired step whose text, time, temperature or inputs
  differ is a `replace_step`; the rest are `add_step` and `remove_step`. Inputs point at the base's line ids, or the ids
  of the lines the patch adds.
- **Silence is not a claim.** A draft step with no inputs keeps the base step's (less what the patch removes, an amount
  of a line the patch rescales scaled with it), and a time or temperature it leaves empty keeps the base's; a tag the
  base has and the draft lacks is kept. A draft tag the base lacks is an `add_tag` when the library has it. A new one is
  a problem, which says where to create it, unless the cook pressed "Create tag" for it (#448): the review sends those
  names as `create_tags`, the proposal gives them back as `new_tags`, and each save takes them and, in its one
  transaction, creates each tag (a name the draft has no tag of is a 422) and adds it. Which were asked for is kept on
  the device with the cook's other choices, not in the draft: on another device the tag is a problem again.
- **Metadata.** The title is the variant's name. Work and total time, complexity, measured weight and servings (a pair)
  are one `set_meta`, of the fields the draft gives and the base has otherwise. What the proposal does not set (yield,
  extra yields, tin, description, notes, and a new order of lines or steps) is listed in `not_expressed`: the variant
  keeps the base's. Patch format v2 can hold the details and yields (#287); the proposal sets them in a later PR.
- **Changes only.** A model transcribes a variant beside its base as its changes only, so a draft with
  `variant_of_import` and not `variant_complete` is compared that way by default (`draft_holds: changes_only`): what it
  does not list is kept, a swap pairs by category only, a line it writes without a group takes its base line's, and a
  new line or step with no draft line before it goes after the base's last of its group (or last), a guess. Each change
  the source words (`variant_changes`) is a problem (`changes_text`) for the cook to check against the proposal: a
  removal said only in words ("leave out the walnuts") is not in a changes-only draft, and what that draft leaves out is
  kept.
- **Written out in full** (#320). A version the source writes out in full (a vegan one beside the original) is a
  **complete** variant: its draft has `variant_complete` and every line and step, and is compared as a whole recipe
  (`draft_holds: whole_recipe`), so a base line it leaves out is removed: kept, a vegan version would still have the
  eggs. A draft stored before the field reads as changes only, as does one whose link to its base was dropped but that
  has `variant_changes`. Nothing goes missing unseen: the cook has a problem to check when the document cuts the version
  off (`cut_off`, from the draft's `variant_cut_off`), when a version the model read as whole has at most half as many
  lines or steps as its base (`mostly_removed`: no method, or "make as above"; counted, so a swap or a reworded method
  is not asked about), when a version not read as whole says no change, yet ingredients it does not list would be kept
  (`kept_unsaid`: a full list with "method as above"), and for each change the source words (`changes_text`), the best
  sign that it was not whole. The import's page shows what each variant leaves out. The cook can still save it as a
  recipe of its own.
- **Apply check.** The proposal is applied to its base as resolution applies a patch; an operation that would be stale
  is reported as a problem (`does_not_apply`), never saved silently.
- **Saving** (`POST /api/imports/{id}/save-as-variant`, `{base_recipe_id, name, operations}`): the cook's operations
  (the proposal, possibly edited) go through the variant path every variant takes, every rule applying, and in the same
  transaction the import is marked saved. A saved job links to a recipe only (`import_job.recipe_id`), so it records the
  variant's **base**: the job and its original live as long as the base. The draft's source becomes the variant's own
  (#286). The photo added in the review becomes the variant's own (`variant.photo`), its column on the job cleared in
  the same transaction; a suggested photo never taken is deleted after the commit.
- **A base still in review** (`POST /api/imports/{id}/save-with-base`,
  `{base_import_id, operations?, base_updated_at?}`): proposing against an import reads its draft as a **stand-in**
  base, whose line and step ids are worked out from the import's id and each one's place (a lowercase uuid4 from a
  hash), so the operations target the ids the base keeps when saved here. In one transaction the base draft is saved as
  a recipe under those ids (refused, 422 under `base_import`, if it has a problem or a recipe rule fails) and this
  import as its variant; if either fails, neither is saved. Without operations the proposal is made then and saved,
  refused if it has problems. With operations, `base_updated_at` names the base draft they were proposed against, and
  one edited since is a 409. Both jobs then record the base recipe: deleting it deletes both, and their shared original
  with them.
- **The cook's pairings** (`line_pairs`, `step_pairs` on the proposal, #290): a draft line or step the cook pairs with a
  base one (or with none) is paired so before anything else, *certain*, basis `cook`; the rest pair as above. A pairing
  naming a draft line the reading left out, a base line there is not, or either twice is a 422 at its place. The server
  proposes again; the review never works out a patch itself.
- **A base with its variants** (`POST /api/imports/{base}/save-with-variations`,
  `{variations: [{import_id, name?, operations?}], base_updated_at?}`, #290): as `save-with-base`, for several variants
  of one base import in one transaction: all are saved, or none (a refusal is a 422 at `variations.<index>`, or a 409).
  `save-with-base` is this with one variant. The import list names each draft's `variant_of_import`, so the base's page
  finds its variants and the list shows them under it.
- **One page for an import with variants** (#378). `/imports/{base}` shows a base with variants in review as one page:
  the recipe (how much it holds, how many things need the cook, "Review"), then a card per variant with a tick to save
  it (on by default), its changes as *was* and *now*, and "Edit this variant". One button saves the recipe and the
  ticked variants (`save-with-variations`), or the recipe alone with none ticked (`save`, the body its review would
  send); one left out stays in review. It is held, with the first reason beside it leading to the place, while the
  recipe or a ticked variant needs something. What the reading says beside each draft (`draft_problem`: pages of a
  scan left out, #585, text it cut, …) is shown on that draft's card, as its review shows it, so none is saved unseen.
  - *What is asked.* Only a pairing the server guessed (`certain` false, a base line or step with a draft one) in a
    changes-only draft: *instead of*, or *as well*, sent as the cook's pairing. When the base has lines in more than one
    group, the question names the base line's ("in Icing", "in no group"), as does the list for pairing by hand, so two
    lines alike are told apart (#471). A guessed place alone, and a whole recipe's pairings (what it does not list is
    left out either way), ask nothing. A proposal's problems, the source's words among them, still need the cook's tick.
    "Medium" confidence is no reason for either: a model is never surer than that, so only *low* counts.
  - *Editing in place* changes the variant's own draft, as its full review would, and the server proposes again; the
    page never writes an operation. A line of the base opened to be changed is put in that draft, paired with the one it
    came from. So a changes-only variant cannot leave out a base line here (its draft has no way to say it): that is
    done in the variant's editor once saved.
  - *The recipe's review* is `/imports/{base}/recipe`: the ordinary review with "Done" in place of its save buttons. A
    variant's full review (`/imports/{variant}`: times, servings, tags, photos, discarding, saving it apart or on
    another recipe) leads back too.
  - *Kept as it goes.* On these pages the draft is stored by itself shortly after each change and before leaving, one
    save at a time; also as the page is hidden or put away, which a phone does without asking; a refused one is said,
    stays in the form, and is tried again at the next change, once the connection is back, or when asked. A save whose
    answer never came is looked up on the import before anything is said of it. Imports without variants keep "Save
    draft".
  - *Changed elsewhere.* Storing a draft and saving it as a recipe take the `updated_at` they go on from (`?updated_at=`
    on `PUT /api/imports/{id}/draft`, in the body of `POST .../save`; optional, unchecked when absent): a draft stored
    since, on another device or in another tab, is a 409 `import_changed`, unless it is the very same draft sent again.
    The review pages always send it, and send a save whose answer was lost again before the next, so that it is known
    for their own. Refused, or seeing a version they did not store, they stop storing, keep what is typed on screen, and
    ask: reload the other, or keep what is here in its place. Nothing is merged.
- **One draft as a variant of a saved recipe** (#290). A review opens "Save as a variant" at its top when the draft was
  read beside a base saved since; on any other it is folded away, to pick a saved recipe. The proposal is shown line by
  line and step by step, each guess marked, with "Wrong pairing?" to pair one by hand; with problems, the cook ticks
  that they have checked them. It is made from the draft as last saved. After a save the cook lands on the base recipe,
  which lists its variants.
  - *The base's own state.* A proposal against an import gives `base.problems`: what a save of that base would be
    refused for now, worked out by the checks the save runs. The page shows them and holds the save.
  - *The cook's choices* (pairings, picked base, ticks, the name typed on a variant's full review, and names ticked to
    become aliases) are kept in the browser's `localStorage` by import id, until the import is saved or discarded or the
    user signs out. A draft's lines are known to the server by place, so a pairing is kept by what its two lines are (a
    draft line: the source's words and its ingredient; a base line: its ingredient; a step: its text), so an edited
    amount keeps it, and dropped once either is gone or no longer told apart: it is never given to another line. A base
    line goes to one draft line, the one paired last; the other pairing is dropped. An edit in place takes the pairings
    of the lines it changes along. A dropped one is told of, and holds the save, until the cook ticks the proposal or
    pairs that line again; pairing or editing another line does not answer for it. The tick stands only for the very
    proposal it was given for, of which only a hash is kept. Choices for an import no longer in review are dropped once
    the list of imports loads.
- **Limits.** A job saved as a variant records its base, not the variant, so re-reading the original skips a sibling
  saved as a variant by the base's variant names. And when the default base (`variant_of_import`) was itself saved as a
  variant, its job names the recipe it is a variant of, so the default compares with that recipe: the proposal names its
  base for the cook to check (a variant cannot be a base: a patch applies to a recipe). Telling the two apart would need
  a link from job to variant (a schema change).

<a id="schemaorg-data"></a>**Reading a page's schema.org data** *(decided in #41)*

- **What is read.** A fetched page is decoded by its byte-order mark, its declared charset, a `<meta>` charset, else
  UTF-8. Its schema.org Recipe is taken from JSON-LD (a single object, an array, or an `@graph`; `@id` references are
  followed) and, only when JSON-LD holds none, from microdata. The first Recipe with ingredients or instructions wins,
  else the first one. One pass of the standard library's HTML parser finds both; it builds no tree, so its time follows
  the page's length.
- **How it maps** into draft version 1:
  - name, description and author (into the notes, as "By …", followed by any `HowToTip`);
  - `recipeYield`: a number with a servings word ("Serves 4–6", "6 servings") is servings; a number with any other word
    ("24 cookies", "1.5 kg") is the yield; a bare number is servings only when nothing else is given, at medium
    confidence; anything else is the yield label. Each "or" after the yield ("6 cups, or enough for 30 cupcakes") and
    each further amount after the first ("1 loaf", "12 slices") is an **extra yield** at medium (#259), split only when
    every part after the first reads as an amount and a unit of at most three words, or a range of one: a range is never
    made a number, its text is that extra yield's note at low for the cook to set. Words before the amount ("enough
    for", "enough to frost", "about") are its note, and a bracket naming a tin ("(muffin tin)") its tin;
  - prep time as work time (medium: prep is the nearest schema.org has to hands-on time), total time, or prep + cook
    (medium) when no total is given. Only ISO 8601 durations of weeks, days, hours, minutes and seconds up to a year are
    read; anything else (years, months, "30 minutes") is left empty and marked low;
  - `recipeCategory` as type tags and `recipeCuisine` as cuisine tags (comma-separated values split). A value naming a
    derived tag (by its key or label, compared as name keys with hyphens and underscores read as spaces: "Vegan",
    "Gluten-Free", "dairy-free") is dropped, since diet and allergen tags are derived from the ingredients and never
    taken on a page's word;
  - `image` as an http(s) address in the draft's optional `image_url`, kept as text, and fetched only as the import's
    suggested photo (#220);
  - each ingredient through the line parser (#42), its parts' confidences below high carried over. A line with any low
    part, or an unparsed one, must be fixed by hand before it is saved. A line ending in a colon ("For the icing:")
    becomes the group label of the lines after it. Each name is then matched to the catalogue (#43, below);
  - instructions as text (a line or block per step), `HowToStep`s, nested lists and `HowToSection`s, whose name heads
    their first step ("Icing: Beat the butter…");
  - the source is the final URL; the region is inferred from the lines, the steps and the ingredient names as the page
    writes them, and marked inferred.
- **A site's metric option.** A page whose recipe plugin offers its amounts in a second unit system is drafted in the
  metric one, with no setting (metric is the default). Only WP Recipe Maker is read: its JSON-LD gives the site's
  default system, its `window.wprm_recipes` script each ingredient's amount in the others (`converted`). The metric
  system is the one whose unit button is labelled "Metric", else the only one whose units are metric; a site that is
  metric by default is left as it is. Each plugin ingredient must match the line in its place (the same count; the line
  starts with the ingredient's amount and unit and holds its name); a matched line is redrafted from the metric amount
  and unit plus the rest of its text, its text as written kept for the review, and a line with no metric amount keeps
  its own. Anything uncertain leaves every line as the page writes it, never part converted, and the notes say why;
  where lines were converted, the notes say the amounts are the site's. The script is never run: the object after
  `wprm_recipes =` is read as JSON (1 MiB, 20 recipes, 500 ingredients), and a metric amount or unit is used only if it
  is plainly one. The region is still inferred from the lines as the page writes them.
- **Untrusted.** Every string has its markup removed and its entities decoded, is cleaned like any draft string and is
  cut to its field's limit (a cut field is marked low); nothing a page names is fetched. JSON-LD is read up to 50 blocks
  and 2 MiB a page (a block past that is dropped, not cut), its walk up to depth 32 and 20 000 values; instructions up
  to depth 32 and 20 000 entries, a node already on the path (an `@id` cycle) skipped; microdata up to 256 nested
  elements, 1 000 items and 500 000 collected characters a page, with HTML's implied end tags (an unclosed `<li>` or
  `<p>`) honoured. Escaped markup (`&lt;p&gt;`) is removed as markup too. A block that is not JSON is skipped. A draft
  still over the 1 MiB limit is kept as raw text, as any extractor's output that fails validation.
- **No Recipe data:** the page's readable text is read instead, as typed text is (below). Only when that finds no
  ingredient list does the job keep no draft, with the reason in its problem, for the cook to fill in by hand or have a
  model read (#45). Should an extractor itself fail, the job is kept the same way, with a reason, rather than the
  capture failing.
- **Readable text.** `GET /api/imports/{id}/text` gives a page's title and body as plain text, without markup, scripts
  or styles (and typed text as typed), for the review to show beside the form.

<a id="model-extraction"></a>**Model extraction** *(decided in #45; built)*

- **When.** Only when the cook asks (`POST /api/imports/{id}/extract`), one extraction at a time on the server, as a
  background job (#360); never on capture. Any import in review can be read; one with a draft, or raw output, only with
  `replace` (the review asks first, as it throws away edits). PDFs and photos are its main use; a page or typed text
  whose text draft found nothing is the fallback.
- **Which model** is configuration (`RECIPEASY_EXTRACT_PROVIDER`): `none` (the default: off, imports work exactly as
  without it), a cloud model (`anthropic`), or a local one (`ollama`: Ollama's chat endpoint on a loopback address only,
  with the schema as its structured `format`, a time limit and size caps instead of cost caps). The provider is an
  interface in the domain layer (`domain/extractor.py`) with its transport injected, so every provider is tested over a
  fake transport.
- <a id="model-reader"></a>**Choosing the reader** *(#442)*. Claude and the local models are both there once reading is
  on (`services/readers.py`): the setting above is only the default, and `none` still turns both off. The default is
  chosen in Settings, and the cook can pick the other for each reading. `GET /api/readers` lists them, the default
  first, each with why it cannot be used now, from Ollama's `/api/tags` on this machine and whether Claude has
  credentials; the answer is kept 30 seconds, or asked afresh with `fresh`. A reading and a tag suggestion must name
  their `reader`, the one the page showed: a default changed elsewhere meanwhile must not send an import to a cloud, or
  charge for it, under words that said otherwise. Only an estimate, which sends nothing, may leave it out for the
  default. Without the local model for pictures, the one for text still reads text and suggests tags
  (`picture_problem`). `PUT /api/readers` stores what it is given of the default and the two local models in the
  `setting` table, and leaves the rest; they say what is installed on this server, so an export leaves them out. A model
  is accepted only if Ollama here has it. **The app never goes from one reader to the other by itself**: that would send
  an original to a cloud, or give a worse reading, unasked. After a Claude failure the page says that the local one can
  be used. One reading at a time holds for both, and the cost caps for Claude.
- **A local reading** *(#442)* has a smaller prompt and schema (`domain/local_reading.py`): a small model asked for
  photo boxes, step links and unsure fields returned junk or never finished. `completed` puts the missing fields back,
  so its reply goes through the same parser. Pictures go to one model (`RECIPEASY_OLLAMA_MODEL`) and text to another
  (`RECIPEASY_OLLAMA_TEXT_MODEL`), or both to one; a text model not installed is stood in for by the image model, which
  the draft says. A PDF is read by the isolated pypdf worker, never rendered: as the picture each page is when every
  page is one upright, solid image over at least 85% of it with nothing visible drawn over it, or one that is all the
  page holds however little of it it covers, all of it showing (none off the page or clipped; no other ink, no text seen
  or hidden, not faded, no annotation but a link that draws nothing: the last page of a long screenshot a browser saved
  holds only its tail, #578); as text when every page has some; else refused unsent, naming the pages it is refused for
  (a page that is neither, scans beside pages of text, a scan whose picture cannot be read plainly, turned pages,
  right-to-left text, whose order a PDF does not keep; over 40 000 characters). Of a scan over 10 pages the first 10
  are sent (the checks are of those), and each draft says which pages were not, or the reading that found none does
  (#585): a recipe may go on past them, which the cook checks in the Original. Text that is not seen (a scanner's own,
  in render mode 3, with no opacity or under the picture) is never a page's text; white text is not told apart. One
  character without a meaning on a line with a number or a unit refuses the PDF, since it is often a fraction; elsewhere
  it is dropped, as an icon. Ingredient lines that copy the rows of a narrow column are joined where
  one can't stand alone (`domain/wrapped_lines.py`), else left. A translated reading takes two passes: the document
  copied in its own language, then its text translated in numbered pieces with each ingredient's amount and unit held
  back. The answer must number the pieces 1 to n, each once, and repeat how each starts, or none of it is used (a small
  model merges lines, which moves every later name to another amount); it is asked for once more in halves. Then
  `domain/translated_measures.py` compares the numbers of each piece, in digits or words, with the unit after each and
  in order within a kind (amounts, times, temperatures, lengths). A piece with fewer sentences than its original, or far
  shorter, is refused too, since a small model drops whole sentences. Every refused piece is asked for once more,
  sentence by sentence: not at first, because that makes three times the pieces to number and copy, and whole paragraphs
  read better. A piece that still differs, an ingredient whose egg size does, or one not in Latin script keeps its
  original and is marked unsure. Names are not checked. An amount or step that rests on a small fraction in a picture,
  with no weight beside it, is always marked unsure, because no model tried could tell ⅓ from ½; in text, one over 1
  such as 11/2 is, since a PDF makes that of 1½. The answer is streamed, so that one repeating itself is stopped early;
  one that is all thinking, or that does not arrive whole, is an error. The time limit holds for the whole reading. A
  model on Ollama's own servers (`:cloud`, `-cloud`) is refused in the settings.
- **What is sent**: the original exactly, and nothing else. A photo as stored (re-encoded, metadata stripped), a PDF as
  uploaded (with whatever metadata it carries, such as an author or the program that made it: the app never opens a PDF
  to strip it; one too long for a request, over 100 pages or `RECIPEASY_MODEL_MAX_INPUT_TOKENS`, goes to a paid model in
  parts, split by pypdf in a separate process with a time limit, and memory and CPU limits on POSIX, each part sharing
  its edge page with the next, at most 50 parts, counted and capped together, and the recipes joined in page order, the
  two copies of a recipe on a shared page kept once, the fuller, or of two as full the one linked to its base), a page's
  readable text (its title and body, never its markup) or the typed text, both cleaned like a draft's strings and
  wrapped by `document_for` itself inside `<document>` delimiters nothing in it can close (invisible format characters
  dropped, look-alike brackets escaped). With it go only the fixed system prompt, the fixed instruction and the reply's
  JSON schema. No other recipe, catalogue entry or setting.
- **The model only transcribes.** It returns `{"recipes": [...]}` (`domain/model_draft.py`): per recipe, its fields as
  written (title, description, yield and servings text, times in minutes, tin size, notes), ingredient lines as text in
  groups, steps as text, and `unsure`, the paths of what it could not read clearly. A variant is `kind: variant` with
  `variant_of` (its base's index) and its differences from the base as `changes`, or, when the document writes it out in
  full, all its lines and steps and `complete: true` (#320; optional, and anything but `true` is no); a different recipe
  that shares only a theme or a use stays `recipe`, as does a full version that a changes-only variant builds on (a base
  is never a variant); a recipe cut off at the document's edge says so (`starts_before_document`,
  `continues_after_document`), for joining page ranges. It never gives an ingredient, a quantity number, a tag, a source
  or a picture.
- **Validated before use** (rule 8): unknown fields and wrong types refuse the reply; at most 50 recipes, 50 groups and
  500 lines a recipe, 200 steps, 100 changes, 500 unsure paths, and 1 MiB in all; strings are cleaned like any draft's.
  A refused reply is kept as raw text with its first problem. Text in a field that reads like an instruction stays text.
- **Our code structures it** (rule 7): each line goes through the line parser (#42) and matching (#43), the steps
  through step suggestions (#46), yield and servings through the schema.org yield reader (#41), and the region through
  our inference, marked inferred. Every field the model filled is at most *medium*, one it listed as unsure *low*, and a
  line's parts take the lower of that and the parser's level. A text cut to fit its field is *low*.
- <a id="translated-import"></a>**Translated into English** *(#294; on by default)*. An app-wide setting, "Translate
  imported recipes into English" (`GET`/`PUT /api/settings/translate-imports`, the `setting` table's
  `translate_imports`, stored only when `off`; a missing or unreadable value reads as on), picks one of two prompts,
  read when a reading starts (`model_draft.system_prompt`, `user_instruction`, `output_schema`; since `PROMPT_VERSION`
  7). Off, the request is exactly the one from before: transcribe as written, in the document's language. On, the model
  writes the title, other names, group labels, ingredient lines, steps, notes, description, changes, yield and servings
  in natural English, names each ingredient as an English-speaking cook would, and keeps every number, amount and unit
  exactly as written, the unit in the document's own words ("2 כוסות סוכר" is "2 כוסות sugar"), so our line and yield
  readers read each as the document means it: a Hebrew כוס stays the Israeli cup (240 ml), where an English "cup" would
  be read as the US one (236.6 ml); a document already in English is copied as written, nothing reworded. The reply
  gains a top-level `source_language` ("Hebrew"; null when it was already English), required by that schema but read
  leniently (rule 8): one left out, not text, longer than 40 characters, or not a language's name (words of letters
  joined by a space, hyphen or apostrophe) is none, never a failed reply, and English in any form is none; off, it is
  ignored. Each draft of a translated reading records it as `source_language` (a new optional field: draft version 1
  stays, and an older draft reads it as null), and the review shows "Translated from Hebrew — check names and amounts
  against the original", linking to the original the job keeps. The note is the review's only: the save body
  (`RecipeIn`) has no such field, so it never reaches a recipe. Only a model translates: a page read from its schema.org
  data or its text, and typed text, are drafted by our own rules in their own language, and with the setting on and a
  model configured, their review says the draft was made without the model and is not translated, and reading it with
  the model translates it. Detecting a language to send only foreign pages would need a detector, and sending them
  unasked would spend money the cook did not choose to. A library import (an export) is never a model's reading, so it
  is never translated. A unit kept in a language the line parser does not read ("2 tasses") stays text, read as no unit,
  for the cook to set; never guessed. **Limit:** reading an original again skips a recipe already saved from it by its
  title, so switching the setting between readings (a French PDF read untranslated, partly saved, then read again
  translated) gives the saved recipes English titles that match nothing, and they come back as drafts in review, to
  discard; nothing is saved twice. The setting is exported as `settings.translate_imports`, left out while on
  (docs/export-format.md).
- <a id="sibling-import"></a>**Several recipes, several imports.** The first fills the job that was read; each further
  one gets a sibling job sharing the same original file (`extracted_from`, migration 0021, which also drops the
  original's uniqueness). A sibling is not listed as a duplicate. A file is deleted only with the last job using it. A
  variant's draft names its base's job (`variant_of_import`) and keeps its `variant_changes` as text; the cook can save
  it as a real variant of that base (#275, below). A line whose name is a sibling's title, or an existing recipe's title
  or alias (#268; compared as matching folds names), is offered it (`recipe_offers`, at most five), never linked: exact
  title matches first, then exact alias matches, then loose matches of either (a leading "the" or "recipe", a trailing
  "recipe", a possessive), each recipe once. A line "1 Recipe Chocolate Cake" is offered "Chocolate Buttermilk Cake"
  when that recipe has the alias "Chocolate Cake". Re-reading a job with `replace` discards the siblings it made that
  are still in review.
- **The buttons** (web): the review has one per reader, with the model, where the original goes (or "runs on this PC"),
  the likely cost from `GET /api/imports/{id}/extract/estimate` (worked out locally from the original's size and pages;
  nothing is sent) and the month's spend; re-reading asks before replacing the draft, and the form is rebuilt from the
  new draft. A long reading shows the time gone by. The page follows a reading by polling `GET .../reading` every 2 s,
  here or after a reload, and reads the import again when it ends; the form is held meanwhile. When the request's answer
  is lost on the way, the page asks the server whether a reading started, and follows it if one did. A failed reading
  shows its reason with "Try again" (#360). Settings has the reader used when the cook asks for one ("When you ask for a
  model, use"; #484: imports are read by rules unless the cook asks), the two local models and Claude's spend this month
  (`GET /api/model-usage`).
- **Logged per call**: the import's id, the provider and model, the outcome, the token counts and the number of recipes;
  never the document or the reply (a bug reading a reply logs its exception's type and frames, not its message).
- **A sibling is read through its original import**: extracting a sibling is refused (409 `is_sibling`); once the
  original import is discarded, the sibling stands alone and can be read again, which reads the whole file and may draft
  its other recipes again.
- **What each job records**: `model_outcome` (`ok`, `invalid_output`, `no_recipe`, `refused`, `truncated`) and when, so
  a batch never sends a document twice by accident. A call that failed (unreachable, busy, key refused), or a document
  the provider will not take (refused unsent), changes nothing of the job's draft: the reading ends `failed`, with the
  reason and its code (`model_unreachable`, `model_busy`, `model_auth`, `document_refused`, `over_budget`, …).
- **A reading as a background job** *(decided and built in #360)*. `POST .../extract` checks what it can at once (the
  reader is there, the import may be read: 409 `has_draft`, `is_sibling`, a saved one; 409 `extraction_running` while
  any reading runs on the server), takes the server's one extraction slot and claims the import's reading with one
  atomic `UPDATE … WHERE` it is neither queued nor running, and answers **202** with the reading's state. A thread of
  the server's own then holds the slot and the file lock (`services/reading_jobs.py`) and reads it. The state is on
  `import_job` (migration 0034): `reading_state` (`queued`, `running`, `done`, `failed`; NULL for an import never read
  this way), the reader asked, `replace`, when it started and ended, and why it failed (`reading_error`,
  `reading_error_code`). `GET .../reading` gives it, a few columns, for the review to poll; `GET /api/imports/{id}` has
  it as `reading`, so a reload picks the reading up again. A second request (a double tap, a second phone, a reload)
  gets `extraction_running` and follows the one running. Only the request's checks and the claim run in the request; the
  model call and the file work (photos cut, PDF pages) never run inside a transaction: each of the job's writes (the
  claim, each reply kept, the drafts, the end) is short, so a cook's write elsewhere waits at most for one of them
  (busy_timeout).
  - **Locked while it reads** (option (a)): while queued or running, the import can't be edited, saved, discarded or
    given photos (409 `import_reading`), nor can the imports found in it (its siblings, which reading it again with
    `replace` discards or rewrites), and the review shows "Reading with the model…" with its form out of reach; other
    imports and recipes stay editable. The snapshot check (`ChangedError`) stays as a backstop for a write that does not
    go through the API.
  - **No double charge.** Each reply is stored on the job (`reading_replies`, by a digest of everything the call sent)
    in its own write the moment it arrives, before it is parsed. "Try again" (`POST .../extract/retry`, the same reader
    and `replace`) after a failure past that point reads the kept reply again: nothing is sent or charged for it
    (`retry_sends` is `nothing` only when every reply the reading needs is kept for the same reader, models and
    translating setting, and its step-inputs question was asked: the review then says "nothing is sent, and it costs
    nothing more"; `steps` when only that question is left; `original` otherwise, as after another model or setting was
    chosen). A failure before any reply sends a new call, and the review says so, with the likely cost. A question the
    reading had not reached yet (the step inputs, #484) is asked then, at its own cost. The replies are let go once the
    drafts are stored, and when a new reading starts. The cost ledger is unchanged.
  - **Stopped or crashed.** At start-up, readings left queued or running are marked `failed` (`interrupted`), whoever
    holds the extraction lock (only the server claims a reading; a batch run never does), and `settle_abandoned` settles
    their reservations under the lock. A reading said to go on while this server's extraction slot is not held for it
    (its end could not be written, even on a second try, or its thread never ran) is marked interrupted when it is next
    looked at (`ReadingJobs.reconcile`, on the reading's GET, the import's and a new start); a thread that cannot start
    undoes its claim the same way. A normal stop waits for a reading up to 20 s, then marks it interrupted: what it
    reads later is not stored (the store checks it is still running, in the same transaction), though a reply that
    arrives is kept for a retry. The waits of a stop are lined up (`main.STOP_WAITS_S`): open requests 10 s (uvicorn's
    `timeout_graceful_shutdown`), a reading or a tag run 20 s, a backup 60 s, together under the service's
    `TimeoutStopSec=120`. On Windows, `Stop-ScheduledTask` ends the process at once, so a reading then is marked
    interrupted at the next start.
  - **An import gone mid-reading** (only past the API): nothing is stored, and the call's cost is still settled.
  - **Tag suggestions** run in the background as well, as a run of batches (#584, *Suggesting type tags* below).
- **Who read it** *(#462)*: `import_job.read_provider` and `read_models` (migration 0032) hold what was used, not what
  is chosen: Claude's by the name its answer gives, or on this PC the model that read and those that then translated
  (`ModelReply.translated_by`; none when no translation could be used). They are written in the transaction that stores
  the draft, for each import a reading fills, by the part of a long PDF it came from; a reading that leaves no draft
  changes neither. A draft the cook keeps over a newer reading (*Changed elsewhere*) is not that reading's: every save
  from the review says the reading it goes on from (`model_read_at` on `PUT .../draft`, optional, empty for none), and
  when another has ended since, the name is cleared, as the earlier one is no longer stored (#465).
  `GET /api/imports/{id}` gives them as `read_by`, and the review says "Read by qwen2.5vl:7b and translated by
  gemma3:12b, both on this PC". Names are cleaned, cut to 200 characters and shown as text. An import read before this
  has none, nor has a kept draft whose name was cleared, which may be typed by hand: the review then says only to
  compare it with the original, and not who read it. Not exported, as no import is.
- **The cloud's cost caps** (`services/model_budget.py`, migration 0023's `model_usage` ledger): a monthly cap, a
  per-import cap and an input-token cap, in `.env`. Each call's exact input is counted (free), then its worst case (a
  full reply, and the named fallback model's too) is reserved in the same write transaction as the cap check, so the
  server and a batch run never pass a cap together; after the reply it is settled at its usage, or kept at the
  reservation when that cannot be known (a time-out, a reply cut off, a crash, a fallback answer), or at 0 when the
  provider refused it, failed before any output or was never connected to (#361). A local model has no caps.
  `docs/model-extraction.md` is the user's account of all this.

<a id="tag-suggestion"></a>**Suggesting type tags** *(built in #288; a background run since #584)*

- **What it is for.** Most recipes saved before the type tag hierarchy have no type tag, so they sit on the Untagged
  shelf (shown as "Not sorted yet"). On `/suggest-tags` (opened from that shelf and from Categories and tags; owners
  only, off offline) the cook has the configured model suggest tags for them, then ticks, edits or skips each. Untagged
  is the shelf's own rule: no tag of kind *type*, whatever others there are. Variants take their recipe's tags, so only
  recipes are asked about.
- **Through the same door.** Each call goes through the `Extractor`, with a `ModelTask` on the document in place of the
  transcription prompt: its own prompt, reply schema and reply limit (4,000 tokens, which is what the caps reserve). It
  takes the one extraction slot, is counted, reserved and settled in the `model_usage` ledger as an import's reading is,
  with no `import_job_id`, and the per-import cap applies to each call. On this PC its reply is not checked for a
  model stuck repeating itself (`ModelTask.alike_entries`, #577): a right one is an entry a recipe, alike but for
  their numbers, which the check took for a loop. Its reply limit there is the batch's instead, 200 tokens and 50 a
  recipe (a right answer takes 25 to 50), so one that runs on stops in a minute or two and says to try again or use
  another model. On `/suggest-tags` each reader has its own button and its own estimate, with what it sends and the
  likely cost of the recipes with no suggestion waiting, as on the import review; one whose estimate fails says so on
  its own row and hides no other.
- **What is sent** (`domain/tag_suggestion.py`): per recipe a number, its title and the names of its ingredients and
  sub-recipes (a cake made only of sub-recipes has little else to go by), each cleaned and cut, at most 30; the type
  tags, numbered, with the numbers of the tags directly above. As JSON inside the `<document>` delimiters, under a
  prompt saying it is data. Nothing else, not even ids.
- **What comes back** counts only as numbers that were sent: an unknown recipe or tag, or a second entry for a recipe,
  is dropped on its own. So is a tag above another one suggested, and any past three; the model may suggest none for a
  recipe. A reply that is not the schema's JSON is unusable, paid for, and said in the run's `failures`. No suggestion
  is shown as just that.
- **Batches.** `GET /api/tag-suggestions/estimate` splits the untagged recipes with no suggestion waiting into calls (at
  most 30 recipes and 15,000 characters each) with the likely cost of each, worked out locally: nothing is sent. A
  failed call loses only its own batch. After an unusable reply the run goes on, as the next batch may go well, but two
  in a row end it (`unusable_replies`), since each is paid for; any other failure (the cap, the key, a time-out) ends it
  at once, keeping what was read. What was not read can be asked about again. Nothing is retried on its own.
- **A run in the background** *(#584)*. `POST /api/tag-suggestions/runs` sends the estimate's batches and answers 202
  at once; refused, nothing sent, with 409 `extraction_running` (and `busy`) while the model is in use, 409
  `run_going_on`, 409 `no_type_tags`, 402 `over_budget` when the first call's worst case has no room this month (the
  estimate's `over_cap` rule), 503 `extraction_off`. One run at a time, claimed with one INSERT under the extraction
  slot (`tag_suggestion_run`, migration 0037). `services/tag_runs.TagRuns` runs it in a thread of its own beside
  `ReadingJobs`. It holds the slot and the file lock for each batch, not the whole run, named in the slot with its batch
  (`busy.batch` of `busy.batches`). Between two batches it lets go: a reading started then goes first, and the run
  waits for it (`GET /api/tag-suggestions/run`'s `waiting`); one asked for mid-batch gets the usual 409. A batch skips
  the recipes tagged, deleted or suggested for since the run was planned. Each batch's suggestions are stored the moment
  its reply is read, in a short transaction of their own. The page polls `GET .../run` (state, batches done of how
  many, the batch asked about, failures), so a reload or another device finds the run and its suggestions so far.
  Claiming a run lets ended runs past the latest 20 go, but for one whose suggestions still wait.
- **Stop** (`POST /api/tag-suggestions/run/stop`): the thread looks before each batch. On this PC the call in progress is
  cut off too: the run's call gets a copy of the provider with an HTTP client of its own (`CancellableExtractor`),
  which raises `CallCancelledError` at its next look at the answer, and Stop closes that client, which ends a request
  still waiting for its answer to begin. Nothing of that batch is kept, and it cost nothing. Claude's call is let
  finish: cutting it off would still be charged, and the ledger would keep the worst case. Its suggestions are kept,
  and nothing more is sent. A stop of the server asks the run to stop, then shares the reading's 20 s wait (only one of
  them can hold the model), and marks it interrupted after.
- **Interrupted.** At start-up a run left queued or running is marked failed, `interrupted`, beside the readings; so is
  one found going on with no thread of this server running it, when it is next read (`TagRuns.reconcile`). Its
  suggestions stay. A paid call left unsettled is settled by `settle_abandoned`, as any call is.
- **Accepting** (`POST /api/tag-suggestions/accept`) adds existing type tags and changes nothing else of a recipe but
  its revision. Its `updated_at` stays, as when a tag is merged or deleted: tagging old recipes in bulk must not put
  them first on the newest-first shelves (nothing else reads it to notice a change: the offline copy fetches every
  recipe again, and saves compare revisions). Each recipe comes with the revision its suggestion was made for: one saved
  since, deleted, or given a tag that is gone is left alone and reported, and the others get theirs; one that has all
  its tags already counts as added, with nothing written, so a retry after a lost answer is told the truth. All in one
  transaction with one rebuild of the resolved rows.
- **What waits** (`tag_suggestion`, migration 0037): one suggestion a recipe, the revision it was read at and its tag
  ids, until the cook accepts it (accepting lets it go in the same transaction), skips it
  (`DELETE /api/tag-suggestions/{recipe_id}`) or clears them all (`DELETE /api/tag-suggestions`). Its recipe deleted,
  it goes too. `GET /api/tag-suggestions` lists them by title: one whose recipe has a type tag by now is left out and
  let go; a tag deleted, merged or no longer a type tag is dropped (`lost`); a recipe saved since is `changed`, and
  accepting it is refused until it is asked about again. Not library data: the export is unchanged (a test holds it to
  that), and a backup carries them as it carries the whole database. Before #584 nothing was stored: the page posted
  each batch to `POST /api/tag-suggestions` inside the request, and leaving the page lost them. That call is gone; a
  page cached from before gets a 404 until it is reloaded.
- **The page** (`/suggest-tags`, #584): it reads the run and the suggestions waiting when it opens, so leaving or
  reloading it finds the run where it is. It polls `GET .../run` every 2 s only while the run is queued or running,
  and reads the suggestions again as each batch is done. It says the batch asked about ("batch 2 of 5"), what the run
  waits for ("Waiting for the model before batch 3 of 5: …", with no timer then), the failures and recipes skipped,
  and how it ended: done, stopped, interrupted or failed with its reason after so many batches. Its Stop says what it does: "Stop now" on this PC,
  "Stop after this batch" with Claude. Asking about the rest is a new run from the estimate, which leaves out what
  waits; a start reads the estimates again, and a button is off while its price is read again, so no stale price is
  shown or sent. The cook's ticks and edits live on the page only (leaving with some warns); each row can be skipped
  (one request, however often it is pressed), and Clear all, off while a run goes on (a later batch would still store
  its own), lets them all go. A recipe `changed` since says so and offers "Let go, to ask again": it only lets the
  suggestion go, so the recipe is back in the estimate and asked about again through a priced button. Every paid
  start goes through one.

<a id="text-draft"></a>**Reading a recipe from plain text** *(decided in #173)*

Typed or pasted text, and the readable text of a page with no schema.org data, are read into a draft by rules, with no
model call. The text is data, never instructions.

- **Ingredients** are found in blocks:
  - after an ingredients heading (Ingredients, מצרכים, רכיבים, חומרים), or
  - after a short colon line with no digit ("For the icing:", "לקרם:") that is followed by a line with an amount.
  - A colon line inside a block starts a new group, labelled by it; Hebrew's leading ל ("for") is dropped before a word
    naming a part of a dish, so "לפבלובה:" is "פבלובה", but "לימון:" stays as written: a label has no confidence to flag
    a wrong cut.
  - A block runs while its lines have an amount: a number, an amount word, "to taste", or a measure the line parser
    cannot read ("1 cup plus 2 tbsp flour", an unparsed line).
  - **Lines without one, in typed text** ("salt", "juice of half a lemon"). Typed text is the cook's own list, so they
    are kept up to a sentence, an instruction with no stop ("Blend until smooth"), a step label ("Step 1"), a notes
    heading or a blank line. After a blank line they are kept when an amount or the method follows, or, for up to 8
    lines, a step. Before a method heading they are kept whatever they look like, so stray prose there becomes lines to
    remove.
    An instruction or sentence in the list ("Serve with rice") does not end it where an amount follows in the same
    paragraph: it is kept, to check.
  - **Lines without one, in a page.** Up to a method heading, the lines after the ingredients heading are the list: all
    are kept but sharing links and menu entries ("Print", "Share this recipe"), sentences, counts of time and nutrition
    facts ("Fat 12 g"). With no method heading to come, the page's menus and footer run on from the list, so at most 3
    in a row are kept, and only before a measured amount (a unit or a size: "10 best cookies" proves nothing) or
    nutrition facts; a single line right before any amount is kept too.
  - **What is left out is said.** The lines of a typed text that are nowhere in the draft ("Serves 6", a description, a
    count of time), and those of a page between its first ingredient and its method heading, are counted and named in
    the review, in the job's `draft_problem` beside the draft: "3 lines of the text were not used: …", the first 8 by
    name. Saving progress keeps the note, and a later model reading that fails adds its reason after it. What a page
    with no method heading leaves out is not named: most of it is not its recipe.
  - A count of time, money or readers inside a block is never kept. The list goes on after it when an amount or the
    method follows; in a page with no method heading it ends the block, except right under the heading ("4 servings").
  - A line counting time, money or readers ("24 minutes", "22 שקלים", "11.4K views") has no amount here, so it starts no
    block.
  - With no heading at all, three lines in a row with a unit or size start a block; in typed text, with the lines right
    above them, except the text's first line (its title).
- **The method** comes after a method heading (Method, Instructions, Directions, אופן ההכנה, הוראות הכנה …) that follows
  the ingredients. A recipe of parts may give each its own method after its own ingredients; each such section is read,
  in order.
  - Numbered steps are read in order from 1. A line between two numbered steps joins the one before. Nothing after the
    last is read.
  - Otherwise each line that reads as a sentence (it ends in a stop or has four words or more) is a step, up to the
    first that does not.
  - A part's colon sub-heading is passed over, and numbering may restart at 1 after one. A notes or tips heading ends
    the method. Another colon heading under the method ("Storage:") is taken for a part, so its sentences become steps,
    marked medium like every step.
  - With no method heading, the lines straight after the last ingredient are read more strictly: each must end in a stop
    and have four words or more, up to 30 steps. In typed text an instruction with no stop is a step too: a cooking verb
    first, three words or more, and a word such as "until" or "the" among them. A step label ("Step 1") is passed over,
    and the line under it is a step.
  - In typed text under a method heading, with no numbers, every line up to a notes heading or the end is a step,
    whatever its words or language.
- **The title** is the page's first `<h1>`, else its `<title>`. For typed text, it is the nearest line before the first
  ingredient that is short, with no digit, no heading and no closing stop, so a date or a view count is passed over. A
  title longer than a recipe's may be (50 characters, `MAX_TITLE`) is kept whole, from any source, with an error in the
  review asking the cook to shorten it.
- **Unsure by construction.** Every field filled is marked medium, or low where the line parser says low or a step was
  cut to fit. The region is inferred as for schema.org data, and marked.
- **Matching and step suggestions.** Lines are matched to the catalogue (#43) and steps get suggested inputs (#46), as
  for a schema.org draft.
- **No ingredient block** gives no draft, and the job's problem says so.
- **Not read:** servings, yield, times and temperatures, and a method written before the ingredients. The cook adds them
  from the original beside the form.
- **Bounded.** At most 200 000 characters and 3 000 non-blank lines are read. Only lines of 200 characters or less are
  parsed as ingredients or headings. A test holds hostile inputs to a time bound.

<a id="ingredient-match"></a>**Matching ingredients to the catalogue** *(decided in #43)*

- **When.** Right after a page's draft is extracted, every parsed line that names an ingredient and has none chosen is
  matched against the catalogue as it is then; unparsed lines and sub-recipe lines are left alone. A draft the cook
  edits is not re-matched. The matcher is pure domain code (`domain/ingredient_matching.py`) over the catalogue's ids,
  names and aliases; the repository only reads them.
- **Tiers.** The first tier that finds anything decides:
  1. the same name key as a name or alias: *high*;
  2. the same once spelling is folded: apostrophes removed, other punctuation read as a space, and the last word's
     English plural or singular taken as the same word (`-s`, `-es` after s, x, z, ch, sh or o, `-ies`/`-y`,
     `-ves`/`-f`; on both sides, so a catalogue's "Bitters" also takes "bitter"): *high*. This is how "eggs" finds Egg
     without a stored plural (#124);
  3. the same once marks are dropped too (accents, Hebrew niqqud): *medium*, since "rose" may not be Rosé;
  4. the same once harmless modifiers are left out of the line's name (never the catalogue's), first preparation words
     (chopped, diced, sliced, grated, melted, softened, sifted, beaten, cubed, halved, quartered, peeled, pitted,
     cooled, finely, roughly, coarsely, thinly, lightly, firmly, loosely, packed, freshly), then ripeness and size words
     (ripe, large, small, jumbo): *medium*, highlighted for review. Preparation words go first so "chopped fresh thyme"
     finds Fresh thyme.
- **Words that are not harmless** (unsalted, salted, ground, minced (British for ground), dried, whole, toasted,
  crushed, frozen, fresh (fresh pasta and fresh yeast are other products), medium (medium-dry sherry), …) are never left
  out: whether "unsalted butter" is Butter is the catalogue's to say, with an alias (the seed's Butter has one) or an
  ingredient of its own.
- **Never guessed** (rule 7). A tier that finds two or more ingredients ("pate" folds to both Pâte and Pâté) matches
  none of them. Below the tiers, ingredients whose name or an alias is only similar, by trigram Dice score (each word
  padded as `"  word "`, at least 0.4), are offered as candidates with their score, at most five, best first: a
  suggestion, never a match. An unmatched line's ingredient confidence is *low*; a match is no surer than the line's
  parsed name.
- **New ingredients** are proposed, never created: an unmatched name proposes its own text, harmless modifiers left out
  and capitalised ("chopped dragonfruit" → "Dragonfruit"), for the cook to accept or change in the review. How much the
  name says is left out too (#384): a bracketed amount anywhere ("(400 g) coconut cream"), and a leading amount, unit,
  container or measure word ("Heaped tbsp glimmer sugar" → "Glimmer sugar", "2 x 400 g tins of coconut milk" → "Coconut
  milk", "(15-ounce) cans chickpeas" → "Chickpeas", "כף גדושה ..."), read from the unit table. A grade or blend is no
  amount ("00 flour", "80/20 ground beef"). A unit's word with no amount before it is kept unless it is a spoon's or in
  the plural ("Cups butter", "כוסות קמח"), as it may be the food's own ("gram flour", "pound cake", "cup cakes"). The
  review creates it only once the cook has seen the name: "Create “<name>”…" opens the name, chosen and editable, with
  Create and Cancel (Escape).
- **In the draft** (version 1, new optional fields): `ingredient_id` for a match, the line's `confidence.ingredient`
  (*medium* or *low*; none is high), `candidates` (`ingredient_id` and `score`, at most five) and `new_ingredient_name`.
  Reading a draft drops a candidate whose ingredient has since been deleted, and a deleted match reads as unmatched,
  *low*.
- **Bounded.** A name over 200 characters (or over 400 once folded) is not read. Scoring visits only catalogue names
  sharing a trigram with the name; a draft of 500 hostile 200-character names against 6 000 names and aliases matches in
  about 1.5 s. Should matching fail, or leave a draft that no longer validates (matching adds to every line of a draft
  that may be near 1 MiB), the draft is kept unmatched.
- **Hebrew names** (#181, migration 0019). The seed catalogue carries Hebrew aliases for common baking ingredients,
  singular and plural where a recipe counts them (ביצה/ביצים, חלבון/חלבונים, חלמון/חלמונים, סוכר, קמח, קורנפלור, קמח
  תפו"א, שמנת מתוקה, חמאה, שוקולד מריר, אבקת אפייה, סודה לשתייה, מלח, תמצית וניל, מיץ לימון, דבש, סילאן, …), and two
  ingredients Hebrew baking needs: potato starch and date syrup, with no density (no cited source gives a volume
  portion). Like 0004, the migration yields to the cook's own names, and the import's seed catch-up adds them to an
  export from before it.
- **Corrections as aliases** (#177). When the cook picks a different ingredient for a line than the one matched (or
  picks one where none matched), the review offers "Remember '<line name>' as <ingredient>": a checkbox, off by default,
  never done silently, shown only when the ingredient does not already answer to that name (compared by the server's
  name key) and the name says no amount (#384: no bracketed amount, and no leading amount, measure word or spoon, read
  as a new ingredient's proposed name reads them, so "gram flour", "00 flour" and "80/20 ground beef" are still
  offered), and ticked for one ingredient only: picking another leaves the new offer unticked. Ticked aliases are saved
  when the recipe is saved, first, through the ordinary ingredient update (`PUT /api/ingredients/{id}`, the stored
  ingredient with the alias added), so the server's checks apply unchanged: a name that is another ingredient's name,
  alias or plural is refused, the reason shown beside the line, and the recipe is not saved until the cook unticks it or
  picks another ingredient. An alias the ingredient already has is not sent again, and one saved for a recipe that is
  then refused is taken back (or, if that fails, the cook is told it was kept).
- **Hebrew plurals** (#179). Tier 2 also reads a Hebrew last word's regular plural endings, on both sides, for matching
  only (never for display), and a match found only that way is *medium*, for the cook to check, since a rule this blunt
  can turn an irregular plural into another word: ים comes off, the letter left taking its final form (תפוחים is תפוח,
  לימונים is לימון), and ות becomes ה (עגבניות is עגבניה) (`inflection.hebrew_singulars`). Conservative: only a word of
  Hebrew letters alone and of four letters or more, so a short word whose "ending" is most of it is never folded (מים is
  water; תות, a strawberry, never becomes תה, tea). A known irregular plural that the rule would turn into another
  kitchen word is never folded (פירות, fruit, is not פירה, mashed potatoes). Other irregular plurals (ביצים of ביצה)
  still need a stored plural or alias. Never guessed (rule 7): a Hebrew name that a fold joins to an ingredient other
  than the one its spelling finds matches neither, even if it is that one's name exactly, and both are offered. Names
  that differ only in punctuation are not joined by this check. Step-input suggestions read the same folds, also as
  *medium*. Matching does not split off a joined prefix; step-input suggestions do (#484): a word not found whole is
  looked up without ו, ה, or ה after ו, ש, מ, ב, ל or כ (`ingredient_matching.hebrew_unprefixed`, longest first, at
  least two letters left), and a ה prefix counts as a determiner ("והסוכר", and the sugar).

<a id="suggested-input"></a>**Suggesting step inputs** *(decided in #46)*

- **When.** Right after matching, every step of a page's draft is read for the lines it names. Pure domain code
  (`domain/step_inputs.py`) over the draft's lines and the matched ingredients' names and aliases. A draft the cook
  edits is not re-read. Should suggesting fail, or leave a draft that no longer validates, the steps are kept without
  suggestions.
- **Names.** A line answers to its parsed name and its matched ingredient's name and aliases (*high*), compared as
  matching folds them (case, punctuation, accents, the last word's plural or singular), and less surely (*medium*) to
  that name without harmless modifiers ("walnuts" for "finely chopped walnuts") or to its last word alone ("sugar" for
  caster sugar), unless that word names something a recipe makes (mixture, batter, dough, filling, sauce, wash, glaze,
  syrup, paste, …: "soy sauce" is never "the sauce"). A name taken less surely counts only right after a determiner, a
  linking word, an amount or unit, a harmless modifier, or the sentence's first word: "lemon juice" is not the orange
  juice, "cocoa powder" not the baking powder. At each place in the text the longest name wins, so "brown sugar" is not
  also "sugar".
- **Never guessed** (rule 7). A name two or more lines answer to (two sugars, or the cake's sugar and the icing's) is a
  choice between them, *low*, for the cook to pick one or none; more than five is no suggestion. A name that starts a
  sentence, or is followed by "the", "a", "an" or "your" with no determiner before it, is read as a verb ("Butter and
  flour a tin", "cream the butter", but not "add the eggs a little at a time"); one followed by a word for a made thing
  ("the egg mixture", "the egg wash") describes that thing. Neither is suggested.
- **Portions.** A fraction is suggested as the input's portion only when it stands right before the name, with at most
  harmless modifiers between: "half the butter", "half of the softened butter", "a third of the sugar", "¼ of the milk"
  (½, ⅓, ⅔, ¼, ¾; hyphenated words and the fraction slash too: "two-thirds", "1⁄2"). "The remaining butter", "the other
  half of", an amount ("2 tbsp of the butter"), or a line named twice in the step ("half the butter … then the rest",
  also through a name it shares with another line) suggest the line with no portion: the whole, or whatever is left.
- **From the recipe's order** *(#484; `domain/step_order.py`, run right after the names, on every draft: rules-read and
  model-read alike)*. A step that names a part of its own ("For the glaze", a group's label or a made thing; never "For
  the best results"), or whose lines are all of other groups than the step before's, starts a new part. A set-up step
  only gets the oven or a tin ready, and uses no line whole. What the words found is settled, and earlier steps are
  offered, by how a recipe is written:
  - *A line is used once, unless split.* A choice between lines ("sugar" beside two sugars) becomes the first in the
    list not used yet, nor taken in this step (*medium*, "first unused sugar"), or the one in the group the step names;
    when each is used already it stays a choice, *low*. A line already used whole is offered again only *low* ("already
    used in step 4"), unless the step splits it ("the rest of the butter", "the egg whites").
  - *Every step but the last is used exactly once, or more when split.* A step that carries on (no part named, no
    "Meanwhile") takes the latest earlier step no one has taken (*low*, "follows on from step 2"); the last step takes
    every step still untaken ("the last step takes what is left").
  - *A set-up step* (heat the oven, line a tin) feeds the step that puts something in that oven or tin ("bake", "pour
    into the tin"; *low*, "set up in step 1"), never the one after it by order alone.
  - *"Meanwhile", "In another bowl", "בינתיים"* start a new part: the step takes no earlier step by order.
  - *A named part links to that part's latest step*: "the egg mixture" to the step that first used the eggs, "the
    filling" to the latest step of the group "For the filling" (*medium*, "named").
  Each suggestion says why, in the app's words, as `reason`; the review shows it beside the suggestion. Nothing is an
  input until the cook confirms it (rule 7). On the invented bench of eight recipes (`tests/domain/test_step_order.py`),
  lines found right went from 63 % to 91 % and step links from none to 45 of 46.
- **A model's second reading** *(#484; `domain/step_input_reading.py`)*. When a model reads an import, it is then asked
  one more, smaller question over the draft it read: its lines and steps by id (`L1 [group]: …`, `S1: …`, as text only;
  the original is not sent again), which lines and earlier steps each step uses. Every id is checked (an existing line,
  an earlier step, at most 50 uses a step; a fraction only a kitchen one, 1 meaning the whole; the words kept only if
  the step says them), then merged with the rules' suggestions: what both name, taking as much of it, is raised one
  level ("…; the model agrees"; another fraction is offered beside the rules', *low*); a choice the model settles
  becomes its pick, *medium*; where they differ on the same name, both are offered as a choice, *low* ("the rules and
  the model differ"); what the model alone names is offered at *medium* ("the model's reading"), or *low* if an earlier
  step took all of that line ("already used in step 2"); a choice the model names each of stays one choice. It runs for
  Claude and the model on this PC alike (there, on the text model, within 5 minutes of its own: `ModelTask.timeout_s`),
  is reserved, capped and settled in `model_usage` as any call, its reply allowed 4 000 tokens and 400 a step up to 16
  000 (on Claude about a cent for a typical recipe; the likely cost and the batch dry run count it once), and its
  failure (refused, cut off, unreadable, over a cap, no connection) only leaves the rules' suggestions: it never fails
  the import. The transcription prompt no longer asks for step links (`PROMPT_VERSION` 10); a reply from before that
  carries `step_uses` is read with it ignored. A reading of several recipes asks once per recipe.
- **In the draft** (version 1, a new optional field): each step's `suggested_inputs`, at most 100, each with `lines`
  (indexes into the draft's lines, one to five, distinct, each one the draft has) or `steps` (earlier steps), `mention`
  (the words that named it, empty for a step suggested by the order alone), `portion` (one of the fractions above, or
  null), `confidence` and `reason` (#484; optional, at most a name's length: a draft stored before it reads with none).
- **In the review** *(#484)*. A step with suggestions opens its "Uses" on them, first: each suggestion of one line or
  earlier step is ticked but dashed, with its reason ("named", "follows on from step 3", and the words when they named
  it loosely), and is not an input until the cook presses **"Accept these N"**, which takes them, each exactly as
  ticking it would (the suggested fraction as its "how much" unless one is typed); unticking one drops it at once (so
  "Save draft" never stores it to come back ticked), and **"Clear"** drops them all. A name several lines answer to
  still asks which one, as chips. A suggestion left ticked but not accepted is never saved (rule 7); "Save draft"
  stores it as still open. A suggestion loses each line that is already an input of the step or that the cook removed,
  and goes when none is left. "Skip all suggestions" drops every one, and a step with none accepted saves as plain text.
  Focus moves to what is left to settle, else to the first input the step now uses, else to its "Uses". Known limit: a
  reason that names a step ("follows on from step 3") keeps the number it was read with if the steps are then moved.
- **A step's "Uses" list** *(#484; the recipe form and an import's review alike)* is grouped so the likely inputs come
  first (`recipe-form/usage.ts`): **In this step** (what it uses, a wrongly ticked later step too, to untick), then
  **Ingredients not used yet** (lines no step uses, and the step just before while nothing uses its result), then
  **"Show the other N ingredients and M steps"**, a disclosure (`aria-expanded`) holding the rest; each is marked with
  the other steps it is used in ("used in step K"). The middle group is "Not used yet" when it holds a step. A line or
  step shown as a suggestion is not listed again below it. Each box stays in the group it was in when "Uses" was opened,
  so a tick never moves it (the focus stays on it, and an unticked one never hides behind the disclosure); the groups
  are worked out again when "Uses" is opened and when suggestions are accepted or cleared, never when one is unticked. A
  line with no ingredient picked is named as the import read it (its name, or while it has no amount its words, "zest of
  2 lemons"), and a blank one as the list numbers it ("Ingredient 7"). "Uses" starts closed, its summary counting what
  the step uses ("Uses (3)"), so a saved recipe's steps stay short *(#576)*, in the recipe form and the variant
  editor's "Change step N" alike; it opens on its own only when the step has suggestions waiting (again when more are
  waiting, as one comes back with a step moved back above it) or an error, and otherwise stays as the cook left it
  (unticking the last box never shuts it).
- **How the steps use the ingredients** *(#484; `usageNotes`)*. Each ingredient, and each step but the last, should be
  used once, or in parts that make the whole. Above the review's method, a note names what breaks that: the ingredients
  no step uses yet (not an optional or a blank line), the steps no later step uses, what two steps use whole ("200 g
  Butter is used whole by steps 2 and 5"), what is used whole (typed as 1) and in part too, what is used only in part
  ("Only ½ of 100 g sugar is used"), and parts that add up to more than the whole. Portions are read as the server reads
  them (`domain/portions.py`): a blank one is the whole, or what is left beside other uses, so "half the flour" then
  "the remaining flour" is all of it, once, and only two or more blank (or whole) uses with no part are "used whole"
  twice; a shortfall is named only when no use is blank. Only plain fractions are added up: a portion given as an amount
  ("1 tbsp") says nothing of the rest, so nothing is claimed of it (rule 7), and decimals within 2 % of the whole
  ("0.33" three times) count as the whole. Two unused lines of one name read "salt, twice". The note changes as inputs
  are ticked or accepted. Read where it stands, not announced (no live region). A reminder only: saving with some unused
  is allowed.
- **Bounded.** One pass over each step's words, looking up only names that start with the word at hand (at most eight
  words long); a fraction is looked for in at most 120 characters before a name. A draft of near 1 MiB of hostile step
  text against 500 lines is read in under a second.
