# ADR-0008: Scaling and unit display on the device, for the offline copy

- **Status:** accepted (nothing built yet; listed in [Decided, not built yet](../design/12-decided-not-built-yet.md))
- **Date:** 2026-12-29 (planned on #413, decided by the author on it the same day)

## Context

The offline copy (#51, [Offline copy and local drafts](../design/11-offline-copy-and-local-drafts.md#offline-copy))
keeps every recipe's and variant's default view, unscaled and in the device's units, and the 10 kept pages at the scale
last used. Every other scale, a target yield or weight, a sub-recipe at its share and every other unit setting needs the
server. Away from home with no signal, a cook who wants 1.5× of a recipe, or the same recipe in cups, cannot have it.

Until now only the server works out an amount and its text. `api/recipe_view.py` says "a client shows the strings it
gets and never re-implements the rules", `web/src/recipe/format.ts` says the same from the client's side, and
[ADR-0001](0001-python-backend-sqlite.md) puts all domain logic in Python. A few small rule copies already exist in the
web app, copied by hand and guarded by nothing: `GRAMS_PER` in `recipe/scale.ts`, `fold_unit`'s twin in
`recipe-form/amountSwitch.ts`, the unit labels in `recipe-form/amountText.ts`, and the server's unit lookup key
(case, accents, dots and Hebrew quotes folded) in `import-review/alias.ts`.

Two facts about the code shape the choice (measured on #413):

- **Everything but the text is linear in the factor.** Each node of a scaled tree is scaled by the top factor times its
  own factor at 1 (`scaling._scale_node`), each scaled number is the stored one times the factor, and the flags that
  depend on the factor are "factor ≠ 1" (leavening, tin, steps) and "is it still whole" (counts, counted yields).
  Step temperatures and "does this step say a time, a heat or an amount" do not depend on the factor at all. So the
  server can work out at factor 1 everything except turning numbers into text.
- **Turning numbers into text is where the rules live, and it moves fastest.** Since 1 October `display.py` has had 33
  commits, `ranges.py` 23 and `scaling.py` 22; `display.py`, `recipe_display.py` and `translation.py` had 42 in December
  alone. Any copy on the device is a copy of that.

An offline answer that differs from the server's is a wrong claim about the recipe, not a cosmetic slip: the texts, the
notes (`missing_density`, `missing_weight_per_item`, `region_unknown`, `unreadable_range`) and the flags must be the
server's exactly, rule 7 included.

## Decision

The author's answers, in the order of the author's decision on #413:

1. **Scope.** Offline, the recipe page's scale and units controls work as online: any factor, a target yield, a target
   weight, every unit setting, a sub-recipe at its share, and variant pages. Shopping lists stay out (#415 keeps the last
   list loaded, nothing more).
2. **The server prepares the facts; the device only multiplies and formats** (option C below).
   - The server publishes a **scalable copy** of each recipe and each variant: its tree resolved and scaled at factor 1,
     with every fact the text needs already looked up. Per node, its factor at 1 (or none, with the unknown-factor
     flag). Per line, its kind, unit, quantity and normalised quantity, a range's low end and a two-unit amount
     already read from the typed text (or `unreadable_range`), the typed text of an unscaled free-text amount, leavening,
     `measured_as`, density, the weight per item **already chosen for the recipe's own region, or why it is unknown**,
     and the singular and plural names. Per step, its text and temperature in each of the three temperature settings,
     whether it says a time, a heat or an amount, and its portions. Per recipe, its yields and measured weight at factor
     1, servings, the flags that do not depend on the factor, the kitchen's region and egg weights for translation, and
     the **scaling rules version** they were made for. The copy carries these facts itself rather than joining with the
     separately cached ingredient list, so an ingredient edited between two refreshes never mixes old and new.
   - The web app gets one formatting module, loaded only when needed, that mirrors `display.py` (rounding, the kg and l
     switch, the fraction grids, spoons, pouring or weighing, imperial, ranges, two-unit amounts, free text, multiples,
     servings, yields) and the parts of `recipe_display`, `translation` and `portions` that turn amounts into text,
     plus the parts of `scaling.py` that depend on the factor: the multiply step, the flags that depend on it (leavening,
     tin, steps, counts and counted yields that stop being whole), the flags' order, and the factor for a target yield
     or weight. It is about 1,250–1,500 lines, about 8–10 KB gzipped, loaded lazily (dynamic import) the first time a
     page needs it, so the app's first load does not grow. Variant resolution, reading typed text (`ranges`), choosing a region's weight, temperatures and step checks stay
     Python only: the server has already done them.
3. **A mismatch falls back quietly and is logged** (the shadow check, under *Keeping the two in step*). The page then
   says what the offline copy can and cannot do, as today, with no banner announcing the mismatch: it is a developer's
   signal, and a single user has nobody else to tell.
4. **The shared cases are generated on each run; only their fingerprint is committed.** No multi-megabyte JSON in every
   display PR's diff.
5. **Every recipe and variant the offline copy holds gets a scalable copy**, not only the kept pages: "every recipe
   opens offline" is already the copy's principle, and scaling only some would surprise. About 3–6 MB more on a device
   holding 500 recipes.
6. **The same generated cases guard the hand copies** of unit rules that exist today (`GRAMS_PER`, `amountSwitch.ts`,
   `amountText.ts`). `alias.ts`'s lookup key is not an amount rule, so it is outside this decision.
7. **No line saying the page was worked out on this device.** A page the device works out reads exactly as the server's
   would, so it gets no note of its own; the offline banner still says the app is offline and how old the copy is. The
   fallback, when the device cannot work the page out, still says so (below).
8. **Online, the server's answer always wins.** The device's result is shown only offline, for a page the copy does not
   already hold. Online it is worked out only to check it against the server's.

**When the device does not work a page out.** A scalable copy made for other scaling rules than the app's (an old copy
read by a newer app, or the reverse), one the shadow check marked, or a page with no scalable copy: the page then
behaves as today, its controls offering only what the copy holds and saying the rest needs a connection. Skew lasts
until both the app and the copy have refreshed, which the service worker does together once online.

**Rule 7 holds on the device too.** Every "unknown" (a region's weight, a density, a sub-recipe's factor) comes from
the server's facts and is never decided on the device: a volume with no density stays as typed with its note, a count
with no weight for the recipe's region has no grams, a sub-recipe with an unknown factor is shown unscaled and flagged,
an egg translation is shown only within 5 %, servings round down, and an amount too large to show refuses with the
server's own words.

### Keeping the two in step

This decision reverses "a client shows the strings it gets and never re-implements the rules": the rules for turning an
amount into text, the factor for a target yield or weight, and the flags that depend on the factor now live in Python
and in TypeScript. The guards against the two drifting apart:

- **A parity corpus, generated, run by both sides.** A console script (beside `recipeasy-openapi`) writes cases that
  Vitest replays; `npm test` runs the generator through uv first, locally and in the `web` job, so a change to
  `display.py` that changes what a page reads fails until the TypeScript side matches. Generation sorts its cases and
  does not depend on which pytest worker or which OS produced them, so two runs on the same code write the same
  bytes. They come from three sources:
  - *Page cases*: about 30 invented recipe trees built through the real domain operations (one per variant resolved
    through its real patch), covering the regions, eggs with only regional weights, missing densities, poured and
    counted ingredients, spoon-grid edges, readable and unreadable ranges, "1 lb 2 oz", free-text units, multiples,
    sub-recipes by amount, by multiple, by measured weight and with an unknown factor, extra yields and tins, portions,
    servings and huge amounts. Each is run at the factors 1, ½, ⅓, 0.37, 1.5, 2, 7, 1000 and 1/1000 and at a target
    yield, extra yield and weight, in every unit setting and with the kitchen's region unset, US and EU. Each case is the
    scalable copy and every field of the server's `RecipeView` that depends on the factor or the units.
  - *Recorded cases*: a pytest option records every call the existing display, translation and portion tests make to
    the formatting functions, so each edge case a Python test was written for (0.125, ⅝ tsp, 15 ml exactly, 15.9 oz to
    1 lb) reaches the TypeScript side by itself, and the set grows with each new Python test.
  - *A seeded random sweep* of a few thousand lines, weighted towards rounding boundaries.
- **A fingerprint tied to the rules version.** Beside `SCALING_RULES` a committed table maps each rules version to
  a fingerprint, and the rows of past versions are frozen. The fingerprint is a hash of the outputs for a fixed set of
  inputs, the page cases and the seeded sweep, each keyed by its input. The recorded cases are left out, because they
  grow whenever a Python test is added. A Python test checks that the current fingerprint matches the row of the
  current `SCALING_RULES`. A change to what the rules say for those inputs therefore fails until the version is raised
  and a new row added. Rewriting a past row to silence it is caught in review, since the row is frozen. So a scalable
  copy on a phone is never formatted by rules it was not made for.
- **The shadow check.** Online, each loaded page whose scalable copy is cached is also worked out on the device and
  compared with the server's answer. On a difference the device logs it to the console and marks that recipe's copy
  unusable on this device (offline it falls back). The mark is keyed on the copy's content hash, the
  `SCALING_RULES` version and the app's build, and lasts until one of the three changes. A refresh that fetches the
  same copy, made by the same rules, for the same app, does not clear it, so the device never shows an answer it
  already found wrong. This catches drift on the author's own recipes, which the invented corpus cannot.
- **Hand tests on the TypeScript side** with values worked out from the design doc's arithmetic, not from Python's
  output: the corpus checks parity, these check meaning.
- **A display change is not done until the TypeScript side matches**, reviewed as one change.

What the corpus cannot cover is a case it has no example of, seen only offline and never online. That is the risk
accepted.

## Alternatives considered

Measured on #413 (sizes of a local build; the web bundle is 287 KB gzipped):

- **A: the whole of scaling and display in TypeScript, kept in step by a corpus.** About 3,500–4,000 lines, including
  the typed-text reading of `ranges.py` and the regular expressions of `temperatures.py` and `step_checks.py`, Hebrew
  and French included, with about 1,100 parametrised Python cases needing a twin. JavaScript differs from Python just
  where these rules sit: `toFixed` rounds half up where `format` rounds half to even (0.125 is "0.12" in Python, "0.13"
  in JavaScript), there is no `Decimal` or `Fraction`, and lower-casing and Unicode classes differ. Every rule change
  would be made, and reviewed, twice. Not chosen: C copies about a third as much and keeps every text-reading rule in
  one place.
- **B: the real `recipeasy.domain` in the browser (Pyodide).** No copy at all, so nothing can drift. But about 6.3 MB
  more to download (22 times the app today), 13–15 MB precached, 30–60 MB of memory, seconds of start-up on a phone at
  the very moment the cook is waiting with no signal, a Python version kept in line with Pyodide's, and the pydantic
  import in `patch.py` to cut first. MicroPython is small but has no faithful `fractions` or `decimal`; py2wasm is young;
  rewriting the domain in Rust reverses ADR-0001 for 4,000 lines. Not chosen: parity is worth less than a page that
  answers at once.
- **D1: more of the server's own answers in the copy.** Every default view in all four unit settings, and ½×, 1×, 2× and
  3× of the kept pages. Nothing to keep in step, but four times the requests on each refresh, over a phone's connection
  to a home server, and still no typed factor, target yield or weight, which are the reasons to scale. Not chosen.
- **D2: only "the common case" on the device.** There is none: the default unit setting already goes through spoons,
  counts first, the egg translation and pouring or weighing, and a page with some lines scaled and others "needs the
  server" is worse than either. It turns into C without the server's facts. Not chosen.

## Consequences

- Turning amounts into text, the factor for a target yield or weight, and the flags that depend on the factor
  (`scaling.py`) live in two languages. A change to `display.py`, to those parts of `scaling.py`, or to the amount
  parts of `recipe_display`, `translation` or `portions`, that changes what a page reads fails the `web` job until the
  TypeScript side matches, and raises `SCALING_RULES`. Everything else (temperatures, step checks, typed-text reading,
  regions, densities, variant rules) stays Python only.
- A new recipe or line field that changes what a page reads goes into the scalable copy as well as the view.
- The device stores one more answer per recipe and variant (about the size of its default view) and a refresh makes one
  more request for each. The app's code grows by about 8–10 KB gzipped, loaded only when a page needs it.
- When it is built, the view endpoint's docstring and `format.ts` say where the copy is,
  [Units and scaling](../design/04-units-and-scaling.md) says where an amount's text is worked out, the offline copy's
  section loses "other units, and scales the copy does not hold, need the server", and the offline cache's version is
  raised (`web/src/offline/swFetch.ts`).
- It is built as a stack of PRs: the scalable copy on the server, the corpus generator, the formatting in TypeScript
  (amounts, then the page), and wiring it into the offline copy with the shadow check.
