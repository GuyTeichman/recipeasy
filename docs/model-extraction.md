# Model extraction

A model can read an import that no rule could: a PDF, a photo of a recipe card, or a page or typed text with no
recipe data. The model only transcribes. Recipeasy's own parser, matcher and rules then build the draft, which you
review like any other. Every field the model filled is at most *medium* confidence, and *low* where the model said
it was unsure. An import's tags and diet or allergen claims never come from the model. Apart from imports, the model
can suggest type tags for recipes you already have, when you ask: see *Suggesting type tags*.

The model copies a stated yield as written. Our rules read it ("Yield 1 Qt (3 1/2 cups) enough to fill an 8" cake"
is 1 Qt; "Makes two 8" layers" is 2 `8" layers`), and any text that reading leaves out goes into the notes. Each
"or" after it is an extra yield, the same batch in other terms: "Yield 6 cups, or enough for 30 cupcakes" is 6 cups,
and 30 cupcakes noted "enough for" (#259). A range ("or 18 to 24 cupcakes") is never made a number: its text waits in
that extra yield's note, at low confidence, for you to set. An
assembly line ("1 Recipe Chocolate Cake", "½ batch Ganache") is a portion of the recipe it names. The draft offers
that recipe, existing or found in the same document, as a sub-recipe for you to link; it is never linked for you.

The model lists the other names the document gives a recipe ("also known as Wacky cake", "a.k.a. SMBC"), and only
those (#270). Each is checked before it reaches the draft and dropped, never the draft, if it is not text, has no letter
or digit, is over 200 characters (never cut: a cut name is another name), or is the title or an earlier name as recipe
names fold; at most ten are kept, and a variant gets none (it shares its base's names). The review shows them under
"Also known as" as suggestions: none is added until you tap it, and one that is already another recipe's title or other
name says so and cannot be added. A page's schema.org `alternateName` is read the same way. Free text that says "also
known as" on a page without recipe data is not searched for names: a phrase match in running text is a guess.

After a reading, the model is asked one more, smaller question (#484): over the draft it read, its lines and steps by
number, which lines and earlier steps each step uses ("fold in the egg mixture" uses step 1). Each answer is checked
(a line or an earlier step the draft has, a kitchen fraction, words the step says) and merged with what the app's own
rules suggest: both agree, it is offered more surely; they differ, you choose. Each suggestion says why. It is counted
and capped like any call, and if it fails the reading keeps the rules' suggestions. None is used until you tap it.
A reading on this PC makes this second request too, to the text model, with a time limit of its own: 5 minutes at
most (or `RECIPEASY_OLLAMA_TIMEOUT_S`, if that is shorter), after the reading's.

Extraction is **off** by default (`RECIPEASY_EXTRACT_PROVIDER=none`), and imports work as before. Once it's on,
it runs only when you ask: the **Read with …** button on an import, or `recipeasy-batch-import --extract`
([`bulk-import.md`](bulk-import.md)). It never runs on its own.

## Choosing who reads

Once it's on, both readers are there: **Claude**, and **the models on this PC** (Ollama). `RECIPEASY_EXTRACT_PROVIDER`
only says which one is the default; `none` turns both off, whatever Settings says.

- **An import** offers both beside each other, the default first, each with where the original goes and what it costs.
  One that cannot be used says why instead of offering a button: no credentials for Claude, Ollama not running, a model
  that isn't on this PC. **Suggest tags** has the same choice, and so has the batch command (`--reader claude` or
  `--reader local`).
- **Without its model for pictures**, the reader on this PC still reads text (pasted text, web pages, a PDF with text in
  it) and suggests tags with its text model. A photo or a scan then says which model is missing: choose another in
  Settings, or pull it.
- **Recipeasy never goes from one to the other by itself.** If Claude can't read an import, for want of credits for
  example, the page says the model on this PC can do it, and you press its button.
- **Settings**, *Reading imports with a model*, changes the default, and which of the models Ollama has here read
  pictures and text: two, or one for both. Beside each is its size as Ollama gives it, the least memory it needs; what
  does not fit on the graphics card goes to ordinary memory, and is slower. These choices belong to this server: they are in its database and its backups, but not in an
  export. Until you choose, the values in `.env` hold.
- To see what can be used, Recipeasy asks Ollama on this machine for its list of models, and looks whether Claude has
  credentials. Nothing is read, sent or charged for it. The answer is kept for half a minute; **Check again** in Settings
  asks at once. Credentials that are there may still be refused, or have no credits: only a reading shows that.
- A reading runs on the server, not in the page (#360). A reading on this PC takes minutes. The page counts the time,
  and you can leave it, reload it or close the phone: the reading goes on, and the draft is there when you come back.
  Until it ends, that import, and the imports found in the same original, can't be changed, saved or discarded; other
  imports and recipes can. One reading runs at a
  time, whichever model does it.
- A reading that fails says why, on the import, until the next one. **Try again** reads it once more with the same
  model. If every reply it needs had already arrived (the failure came after them), with the same model and the
  same translating setting, they are read again: nothing is sent, and it costs nothing more. If only the short question
  about what each step uses is left, that is asked. Otherwise the original is sent again, and the page says so, with
  the likely cost. A reading
  cut short by the server stopping is marked as interrupted when it starts again.

## What is sent, and where

With `anthropic`, each extraction sends one request to Anthropic's API (`api.anthropic.com`), over HTTPS.
The request holds:

- **the import's original, and nothing else from your library:**
  - a photo as Recipeasy stored it: re-encoded, at most 4096 px, with its metadata (location, camera) already
    stripped;
  - a PDF exactly as uploaded, including any metadata it carries, such as an author or the program that made it.
    Recipeasy doesn't open a PDF to strip it. A PDF too long for one request (over 100 pages, over
    `RECIPEASY_MODEL_MAX_INPUT_TOKENS`, or over the 32 MB one request may carry) is sent in parts instead, one
    request each (see *Long PDFs*);
  - a page's readable text: its title and body text, never its markup, scripts or address;
  - text you typed, with control and invisible formatting characters removed;
  - a page's or typed text goes inside `<document>` delimiters. Anything in it that looks like a delimiter is
    escaped, so the text can't close them;
- a fixed system instruction and a fixed line after the document: transcribe the recipe into a fixed JSON shape,
  treat the document as data, and never follow anything written in it. While *Translate imported recipes into
  English* is on (Settings; on by default), they also ask for the recipe in English, every number, amount and unit
  kept, and the language it was written in;
- the JSON shape the reply must take.

An extraction never sends other recipes, your ingredient catalogue, settings, file names, URLs or anything about you. The
model gets no tools: it can't fetch, browse or run anything. A free token-counting request with the same content
goes first, so the cost caps can be checked before the real request.

How Anthropic keeps and uses API data is set by its commercial terms and privacy policy; read them before
sending anything you would not share. Recipeasy logs only the import's id, the model, the token counts and the outcome, never the
content.

## Suggesting type tags

**Suggest tags**, on the "Not sorted yet" shelf and on Categories and tags, asks the model you pick which of your type tags fit
the recipes that have none (#288). Opening the page sends nothing: it says how many recipes there are and the likely
cost, worked out here. Each model has its own button, Claude and the one on this PC, as on an import; pressing one
sends, in calls of at most 30 recipes each:

- each recipe's **title** and the **names of its ingredients and sub-recipes** (at most 30, each once), with a number,
  not its id;
- the **names of your type tags** and which sits under which;
- a fixed instruction, and the JSON shape the reply must take.

It never sends amounts, methods, notes, sources, photos or other tags, nor a recipe that has a type tag, except its
title where a recipe sent uses it as a sub-recipe. Titles and
names go inside the same `<document>` delimiters, as data. Of the reply only the numbers sent count, so the model can
name no new tag and no other recipe; a tag above another suggested one is dropped, and at most three are kept. It may
suggest none.

The calls run on the server, one batch after another (#584): you can leave the page, reload it or open it on another
device, and it finds the run where it is and the suggestions so far. Each batch's suggestions are kept on the server
until you add them, skip them or clear them all; your ticks and changes stay on the page only. **Stop** says what it
does: with the model on this PC "Stop now" cuts the call in progress off, and nothing of it is kept; with Claude "Stop
after this batch" lets the call finish, since it is paid for anyway, keeps its suggestions and sends nothing more. An
import you start between two batches goes first, and the run waits for it. If the server stops mid-run, the page says
it was interrupted after so many batches and keeps what was suggested; asking about the rest starts a new run, which
leaves out the recipes with a suggestion waiting. A recipe you save after its suggestion says so: **Let go, to ask
again** lets its suggestion go, and it is back among the recipes the buttons offer to ask about, at the cost they
show. Nothing is sent without a button that says where and at what cost.

With Claude each call is counted, capped and settled as below, with a reply of at most 4,000 tokens instead of
16,000. It usually costs a few cents. What is reserved is the worst case, the default model's full reply and its
fallback's: for a call at the size limit (15,000 characters of recipes, about 17,300 with the starter type tags and the
instruction) about $0.22 at 4 characters a token, as in English, and about $0.34 if every character were a token. More
type tags of your own add to that; the per-import cap applies to each call and is the firm limit. A call that fails
loses only its own recipes, which you can ask about again; after two answers in a row that cannot be used, the run
stops asking.

## Turning it on: Claude

1. **Give it credentials, either way:**
   - **Sign in** with Anthropic's CLI: `ant auth login` opens a browser to sign in to the Claude Console (an
     account separate from claude.ai), and no key is created or stored here. The sign-in lasts about 8 hours.
     When it runs out, Settings and an import say "No Claude credentials on the server…", and the server log
     and `recipeasy-batch-import` say "No Claude credentials: sign in with `ant auth login`…". Sign in again;
     there's no need to restart Recipeasy.
   - **Or set a key** from the Claude Console in `.env` as `RECIPEASY_ANTHROPIC_API_KEY=…`. The older name
     `RECIPEASY_LLM_API_KEY` is also read. An empty value counts as unset. Never commit `.env`.

   Without a Recipeasy key, the SDK looks for credentials in its own order. The first one found is used:
   `ANTHROPIC_API_KEY`, then `ANTHROPIC_AUTH_TOKEN`, then the `ant auth login` sign-in. So an `ANTHROPIC_API_KEY`
   left in your environment wins over the sign-in.
2. **Turn reading on**, with Claude as the default, in `.env`: `RECIPEASY_EXTRACT_PROVIDER=anthropic`. If it is on
   already, there is nothing to change.
3. **Optionally choose the model**: `RECIPEASY_ANTHROPIC_MODEL` (default `claude-opus-5-5`). Prices are built in
   for `claude-opus-5-5`, `claude-opus-5`, `claude-opus-4-8`, `claude-sonnet-5-5`, `claude-sonnet-5` and
   `claude-haiku-5-5`; Haiku is charged its long-prompt rate ($0.50 / $2.50) above 100 000 input tokens. For any
   other model, set `RECIPEASY_ANTHROPIC_PRICE_INPUT_USD` and `…_OUTPUT_USD` (dollars per million tokens), or the
   server refuses to start, because the caps would mean nothing. Set for a listed model, they replace its built-in
   price; the fallback model's price is always the built-in one.
4. Restart Recipeasy.

With no credentials the server still starts. Each extraction then fails with the message above, and nothing is
sent.

## Turning it on: a local model (Ollama)

Models on this PC read photos, PDFs and text. Nothing leaves the machine and nothing is charged, so the cost caps
don't apply. It is slower than Claude, usually minutes a recipe, and it misreads more: **check every amount against the
original** (see *Quality* below).

1. Install [Ollama](https://ollama.com) and pull two models, one that reads pictures and one that reads and translates
   text: `ollama pull qwen2.5vl:7b` and `ollama pull gemma3:12b`. Each fits a graphics card with 12 GB.
2. In `.env`: `RECIPEASY_EXTRACT_PROVIDER=ollama`, for these to be the default. If reading is on already, there is
   nothing to change: they are offered beside Claude.
3. For other models, choose them in Settings, or set `RECIPEASY_OLLAMA_MODEL` (pictures) and `RECIPEASY_OLLAMA_TEXT_MODEL` (text). One model that does
   both can be named in both: it is then loaded once. A model that runs on Ollama's own servers (its name ends in
   `:cloud` or `-cloud`) is refused, and the server doesn't start: Ollama would send the original there. Don't name a
   copy of one under another name, which Recipeasy can't tell. Pick models that can answer without thinking first. The app asks
   them not to think, but some do anyway, spend the whole answer on it and write nothing, which fails with a message
   that says so.
4. Optionally `RECIPEASY_OLLAMA_HOST` (default `http://127.0.0.1:11434`). It must be on this machine
   (`127.0.0.1`, `localhost` or `[::1]`, any port). The server refuses to start otherwise, because the app tells
   you the original never leaves this PC.
5. Restart Recipeasy.

If the text model isn't installed, the picture model does its work, and the draft says so. The
other way round it is never done: a text model may see a page too small to read its amounts.

What is sent, to Ollama only: a photo as stored (metadata stripped), a PDF's pages (below), or a page's readable text
or typed text, cleaned and inside `<document>` delimiters. A fixed system instruction and JSON shape go with it, with
no tools. They are shorter than Claude's: a small model does worse the more it is asked, so it isn't asked for the dish
photo, step photos, other names or which steps use which. Its reply goes through the same parser and checks as
Claude's.

**PDFs.** A PDF is never rendered. The isolated worker that splits long PDFs reads it, and it goes in one of two ways:

- **every page is a scan**, one upright picture over nearly the whole page, or one that is all the page holds, however
  small, with all of it showing (the last page of a long screenshot a browser saved as a PDF): the pictures are sent, up
  to 10. Of a longer scan the first 10 are sent, and every recipe read from it says which pages were not ("Only pages
  1–10 of 14 were read"), since a recipe may go on past them: check it against the original, or read it with Claude.
  Text a scanner hid behind the picture is ignored;
- **every page has text**: the text is sent, not the pictures. If the PDF has any picture, even a tiny one, the draft
  says that what is written only in them is missing, a fraction perhaps.

Blank pages are left out. Anything else is refused with a reason, naming the pages it is refused for, and nothing is
sent: a PDF that is partly scans and partly text, a page that is neither, a turned scan, a scan whose picture cannot be
read plainly. Text a scanner recognised, hidden behind or under the picture, never counts as a page's text, so a scan
with a page number stamped on it, or made of several strips, is refused too. So is a PDF with a character it gives no
meaning for on a line with a number or a unit, because that is often a fraction, and "1½ cups" would read "1 cups".
Elsewhere such a character is taken for an icon and left out, as is one before a label and its number, such as a clock
before "Prep 20 minutes". A PDF whose text is in Hebrew or another right-to-left script is refused as well, because a
PDF doesn't keep the order of such text and its amounts could end up on the wrong ingredient. Import the web page by its
address, or photos of the pages. A scan in Hebrew is fine.

Some fractions in a text PDF can still be lost with nothing to show for it: one drawn as lines, one whose font gives it
the wrong character, or a small ½ set as separate figures that come out as "1 2". One that comes out as 11/2, which 1½
does, is marked unsure. An amount of one lost sign alone, before or after a word that is no unit ("½ onion", "lemon juice, ½"),
comes out with no amount, and the draft says that one may be missing; an icon in the text may bring the same note. A scanner's text drawn in white, on a page that is not one picture,
is taken for the page's own. Compare the amounts with the PDF.

**Ingredients broken over rows.** A narrow column breaks one ingredient over several rows, and a model may copy each row
as an ingredient. Recipeasy joins two of them only where the second can't stand alone, such as "(9 oz / 250g)" or
"melted and cooled" after a comma, or the first can't end there, as after "or". Otherwise they stay two lines, for you to
join: a wrong join would hide an ingredient. A joined line with two amounts or none is marked unsure, and so is one that
starts with a sign that is no number, a fraction the model could not read.

**Translation.** With *Translate imported recipes into English* on, a local model first copies the recipe in its own
language. If that isn't English, the text model then translates it piece by piece, and Recipeasy checks each piece:

- an ingredient's amount and unit are held back and never sent to be translated;
- the model must return every piece once, under its number and repeating how it starts, or the whole answer is dropped:
  a small model sometimes merges two lines, which would put each later name on another line's amount. The answer is
  asked for once more, in two halves;
- the numbers in a piece, in digits or in words, are compared with the original's, each with the unit after it (weights,
  volumes, times, temperatures, lengths) and, among those of one kind, in the same order. An ingredient's egg size must
  match too, and one given as a letter is written out ("3 L eggs" would be read as 3 litres);
- a piece that doesn't pass, or that is still not in Latin letters, keeps its original words and is marked unsure. The
  draft says how many were kept;
- a piece with fewer sentences than its original, or much shorter, may have lost one, and is refused;
- each refused piece is asked for once more, sentence by sentence, every sentence under a number of its own so that none
  can be left out unseen;
- if the translation fails half way, what was read is kept.

**The wording is not checked**, only numbers, units, sentences and length, and the draft says so. A wrong ingredient name can still get through, and so can two names
swapped within one step ("200 g sugar and 100 g flour" for flour and sugar). Number words are understood in Hebrew and,
less fully, in French, German, Spanish and Italian. In another language more pieces keep their original.

**A short loss can pass outside Hebrew and Arabic.** Other languages often run much longer than English ("pommes de
terre" is "potatoes"), so there a text under 40 characters is not checked for its length at all, and a longer one only
for being under six tenths of its original. A name that lost its second half ("beurre doux ramolli" as "butter") is not
noticed.

Limits instead of caps:
- `RECIPEASY_OLLAMA_TIMEOUT_S` (default 1 800 s, at most 7 200) for one whole reading, its translation included. A model
  too big for the graphics card runs partly on the processor and may need it.
- Photos and scanned pages up to 10 MiB each, and text up to 40 000 characters. A longer original is refused, not split.
- A context of 32 768 tokens, asked for on each request: Ollama's default is 4 096 on most PCs, and it drops what doesn't fit without saying so. A larger context needs more memory, so a small graphics card may run the model slowly or on the processor.
- A reading that fills the context fails ("too long for the local model"), and nothing is kept: part of a recipe would pass for all of it.
- A reply that starts repeating itself, or that doesn't arrive whole, is stopped, and nothing is kept.

Failures:
- If Ollama isn't running, the reading fails with "is Ollama running?".
- If the picture model isn't on this PC, a photo or a scan fails with its name: choose another in Settings, or run
  `ollama pull <model>`.
- If Ollama is busy, try again.

### Quality

Tried on a 12 GB graphics card with the two default models, on seven scanned recipes from one printed book and two
Hebrew web pages. That is a small sample, and other books and cards may do better or worse.

- **Amounts on scans can't be trusted.** Of 48 ingredient lines, 40 came back exactly right. Most of the wrong ones were
  small fractions, such as ⅓ or ¼ read as ½. On one blurred, curved page half the lines were wrong, one of them a weight in
  grams. No model or way of sending the pages that was tried read small fractions reliably.
- **A weight beside the amount helps.** On the six clear scans every weight was right, and Recipeasy uses the weight when a line has
  both ("⅓ cup (66 g)"). A misread spoon of salt or yeast has no weight beside it, and nothing about it looks wrong.
  So every amount that rests on a fraction, read from a picture and without a weight, is marked unsure, and every step
  with a fraction in it.
- **A larger model did better on weights.** `qwen3.6:35b`, too big for this card and so partly on the processor, had every
  weight in grams right on the seven scans, and 39 of 48 lines exact, in 17 to 88 seconds a scan.
  Its wrong fractions all had a weight beside them. It translated both Hebrew pages well too, reading included
  in about a minute and a half each. If you have the memory for it, about 22 GB in all, choose it in Settings for both.
- **Steps were good:** all of them, in order, on every scan.
- **Hebrew web pages were read well:** in the one tried from start to finish, every amount and unit was right, and the
  English was right too. A Hebrew scan has not been measured. The translation request has since changed (each piece now
  repeats how it starts), and the new form has not been measured.
- **Time:** 6 to 36 seconds a scanned recipe, and up to three minutes for a Hebrew page read and translated. Loading a
  model adds to that.

If the original gives no weights, compare every amount with it before you save. Claude was not tried on the same pages,
so there is no figure to set beside these.

Proxies are never used for the local model, whatever the environment or the system says. Neither are redirects. The request goes straight to the loopback address.

## Using it

On an import's review page, a box above the form names the model and says where the original goes:
"Sends the original to Anthropic for claude-opus-5-5 to read", or for a local model, "Runs on this PC". For
Claude it also gives the likely cost and the month's spend so far. That estimate is worked out on the server from
the original's size and pages. Nothing is sent to work it out, and a PDF isn't opened for it.

- **Read with Claude** sends the original. The page shows "Reading…" until the drafts come back. That can take a
  minute or two.
- An import that already has a draft shows **Read again with Claude** instead. It asks first, because the draft
  on the page, with any changes you made, is replaced.
- A recipe found in another import's original says so, with a link to that import: read that one again.
- If the reading fails, the reason is shown, such as the monthly cap reached, and the form is left as it was.

### Translated into English (#294)

**Settings → Imports and backups → Translating imports** has *Translate imported recipes into English*, on by default. While it is on, the
model writes a recipe in another language in English: the title, other names, group headings, ingredient lines,
steps, notes, description, yield and servings. Every number, amount and unit is kept exactly as the document has it,
the unit in its own words ("2 כוסות סוכר" becomes "2 כוסות sugar"), so Recipeasy reads each amount as the document
means it: a Hebrew כוס stays an Israeli cup, never an English "cup" taken for a US one. A unit Recipeasy can't read
stays text for you to set. Ingredients get the names an English-speaking cook uses ("sucre glace" is icing sugar). A
recipe already in English is copied as written. The model also
says which language it read. The review then shows "Translated from French — check names and amounts against the
original", with a link to the original; the note is never saved with the recipe. Turned off, the model copies the
recipe as written, in its own language, exactly as before. The setting changes only later readings, and is kept in
an export.

Only a model translates. A local one does it in a pass of its own (*Turning it on: a local model*). A page read from its recipe data or its text, and pasted text, are drafted by Recipeasy's
own rules in the page's language; while the setting is on, their review says so, and **Read again with …**
translates it. An export you import is your own library, and is never translated.

The language the model names is untrusted like the rest of the reply: anything that is not a short language name is
dropped, and the draft then has no note. Translation can be wrong; check the names and amounts against the original,
as the note says. This is why the instruction's version went from 6 to 7.

### A photo of the dish (#220)

Besides the recipe, the model is asked one more thing, in the same request: if the document shows a photograph of
the finished dish, where it is. It gives the page (for a PDF), the size in pixels of the page or image as it saw it,
and the photograph's left, top, right and bottom edges in those pixels, from the top left. The field is optional:
a reply without it reads as before. Nothing else is sent for it, and no extra request is made.

The answer is untrusted, like everything in the reply. A box is used only if it has exactly those fields, all
whole numbers, inside the size given, and not a sliver (each side at least 5% of the frame's shorter side, so a
photo on a tall screenshot counts); otherwise it is dropped and the recipe is kept; so is a box whose page or image size has another shape than the real one. Recipeasy then cuts the photo itself, from the original it stored:

- **a photo:** the box, as fractions of the image the model saw, cut from the stored photo;
- **a PDF:** from the image the page draws under the box: a scan, a photo saved as a PDF, or a printed web page with
  the dish photo among its text (#246). The same isolated, time-limited worker that splits long PDFs lists where each
  image is drawn on the page and reads out the one chosen; the PDF is never rendered. The box is mapped onto the page,
  and the topmost image holding most of it (70%) is cut, only where the box lies on it. A box over text, across two
  images, or over an image drawn turned, mirrored or skewed gives no photo; so does a turned page, or one whose
  drawing cannot be followed for certain.

When a box was given but no photo is cut, the server log says why in a line at info level (the box refused as read,
a frame of the wrong shape, no image holding the box, an image it cannot decode plainly), never the image or the
reply's text.

The cut goes through the recipe photo pipeline (size and pixel limits, metadata stripped, re-encoded) and is only
offered on the review page: "Use this photo?". It is never applied on its own. **Use this photo** makes it the
import's photo, saved with the recipe; **No thanks** deletes it. Saving the recipe without taking it, discarding the
import, or reading it again deletes it too. This is why the instruction's version went from 3 to 4.

### Photos of the steps (#310)

In the same request the model is also asked where the photographs of the steps are: for each, the step it shows, its
place as for the dish photo, and whether the pairing is a best guess. When the photographs are numbered and the text
cites the numbers (or captions name the step), it goes by those, also across pages; otherwise by what they show and
their order, marked as a best guess. One it is unsure of is left out. A dozen photos add roughly a thousand tokens to
the reply, well inside its limit.

Each is checked, cut and stored exactly as the dish photo is, at most 6 a step and 40 an import, all within the same two
minutes. They are only offered: the ones you accept are saved with their steps, the rest are deleted. An import saved
as a variant keeps none, since a variant's own steps can't hold photos. Reading a photo or PDF again replaces them, the
accepted ones too, along with the draft. This is why the instruction's version went from 8 to 9.

The model never gives a source. Every recipe found on a web page gets the page's address. A source you typed and saved
stays with that recipe and its variants, and is not given to other recipes in the same original; if the new reading
finds several and none has that title, it is dropped.

A web page's step photos do not come from the model: Recipeasy finds them in the page's article when it is captured.
Reading the page with the model leaves them on the same steps when it finds one recipe, there are as many steps and the steps are still as they
were imported. If you changed, moved or replaced a step first, or the page was already read once, they are on no step,
for you to place.

Where a document numbers all its steps in order ("1. Heat the oven"), the numbers are left out, whichever model read it:
Recipeasy numbers the steps itself. So is a first step that is only the heading over them ("Method:").

**Settings**, *Reading imports with a model*, also shows this month's spend on Claude against the cap
(`GET /api/model-usage`).

## Cost caps

Only the cloud has caps. Each call is checked before anything is sent:

| Setting | Default | What it caps |
|---|---|---|
| `RECIPEASY_MODEL_MONTHLY_CAP_USD` | `20` | This calendar month's spend (UTC), by the app and the batch command together |
| `RECIPEASY_MODEL_IMPORT_CAP_USD` | `3` | One import's worst case, all its parts together |
| `RECIPEASY_MODEL_MAX_INPUT_TOKENS` | `200000` | One request's input; a longer PDF goes in parts |

**Raising the monthly cap** is one line in `.env`, for example `RECIPEASY_MODEL_MONTHLY_CAP_USD=60`, then a
restart. A running batch command reads it on its next run. The caps only stop Recipeasy; they don't change
Anthropic's own billing or limits.

How the caps are kept:

- **Count, then reserve.** The call's exact input is counted first (free). Its **worst case** is then reserved
  in a ledger in the database, in the same transaction as the check, so the app and a batch run can never pass
  the cap together. The worst case is the input plus a full 16 000-token reply (4 000 for
  type tags), and the same again on the
  fallback model (below).
- **Settle.** After the reply, the reservation becomes the real cost from the reply's usage. When it can't be
  known, the reservation stands as the cost:
  - a time-out, a reply cut off midway, or a call cut off by a crash. A crash's reservations are settled when the
    server next starts with no extraction running;
  - a reply from the fallback model, or one whose usage includes cached tokens.
- **Failed calls are free.** A call the API refuses at the door (bad key, rate limit, bad request), one it fails
  itself (a server error, overloaded), or one that never connects is counted as costing nothing.
- **Never retried behind your back.** The paid request is sent once. Recipeasy never retries it, so one
  reservation always covers one request. After a time-out or a busy answer, press **Read with Claude** again, or run the batch
  again; each new call is reserved anew. Only the free token count is retried.

A typical recipe card or a few-page PDF costs a few cents on `claude-opus-5-5` ($4 in / $20 out per million
tokens). Asking afterwards what each step uses is a second request of about 600 input tokens of instruction and
schema plus the draft's text, and a few hundred output tokens: about a cent for a typical recipe on `claude-opus-5-5`.
Its reply may take 4 000 tokens and 400 a step (thinking included), at most 16 000, which is what the caps reserve.
The likely cost on the button, and the batch dry run, count it once (1 500 tokens in, 1 500 out). A 4-page scanned PDF was about $0.04. `recipeasy-batch-import --extract --dry-run` estimates a folder
without sending anything.

**Long PDFs.** A PDF over 100 pages (the API's limit), over `RECIPEASY_MODEL_MAX_INPUT_TOKENS`, or over the
32 MB one request may carry (about 22 MiB of PDF, sent base64), is sent in parts. A PDF may be imported up to
64 MiB, so a ~50 MB scanned cookbook goes in at least three parts. One too large to send whole is never counted
whole either:

- Recipeasy splits it with pypdf, in a separate Python process with a time limit and a 256 MiB limit on what it
  writes. On Linux and macOS that process also gets memory and CPU limits. Recipeasy opens a PDF only there: for this,
  to cut a photo from it, and to read it for a local model. A PDF it can't open, an encrypted one, one with no pages, or one over 2 000 pages is refused. The work
  files sit in the data dir only while it runs; any a crash leaves are removed at the next start.
- The parts are as few and as even as the limits allow. Each part shares its last page with the next, so a
  recipe that runs across that page is whole in one of them.
- A part still over the input limit, or still too large to send, is halved. A single page over either is refused, and so is a PDF that would
  take more than 50 parts. Halving stops early once the parts counted so far couldn't fit the per-import cap.
- Every part is counted before anything is sent. **All the parts together** must fit under the per-import cap:
  a long cookbook can need it raised. Each part is then reserved and settled like any call.
- The recipes are joined in page order. When a part's last recipe and the next part's first have the same title,
  they are the recipe on the shared page, and the fuller copy is kept. Other recipes of the same name are all
  kept. A variant whose base turned out to be a variant too stands alone. The first draft says which pages found
  nothing. If no part found a recipe, a part's unreadable reply is kept as raw text.
- If a part fails after others were read, what was read is kept, and the draft says which pages weren't read.
  Reading the import again reads all of it, and is paid for again.

**Refusal fallback.** If the model declines a document, the request names one fallback model that answers
instead, on Anthropic's side: `claude-opus-4-8` for `claude-opus-5-5`, and `claude-sonnet-5` for
`claude-sonnet-5-5`. Its price is known, so the caps include it.

## One at a time

One extraction runs at a time per data dir: a lock file (`.recipeasy-extraction.lock`) in the data dir is
shared by the server and the batch command. The OS lets go of it if a process dies.

A model action refused while another holds the model (409 `extraction_running`) says what holds it, beside its
code and message (#583): `busy` is `import_reading` (with the import's id and title), `tag_suggestions`,
`batch_import` or `other_process`, with how many seconds it has held it (`elapsed_s`). The server's own holder is
timed on a monotonic clock; a process holding the lock writes `.recipeasy-extraction.holder` beside it (which
program, and its start on the wall clock; any leftover is removed first) and removes it when it lets go, so the
server can tell a batch import (`recipeasy-batch-import`) from another program. A holder that wrote none (an older
version), or one that says it began over a day ago, is another program, of no known start.
