# Export format

An export is the cook's whole library in a form that outlives the app: one zip a person can read and another
Recipeasy can import (#49). This page documents version 1 of the format. The code that reads and checks it is
`backend/src/recipeasy/domain/export_format.py`; where the two disagree, the code is right and this page is the bug.

An export holds the cook's own recipes. It is private data: keep it out of the repository (AGENTS.md rule 1).

## The zip

`recipeasy-export-<UTC date>.zip` holds:

| Entry | What |
|---|---|
| `recipeasy.json` | The data, below. The only entry an import reads besides the photos. |
| `photos/<name>` | Every photo a recipe, variant or step refers to, its bytes as stored. |
| `markdown/index.md` | Every recipe, its named variants under it, each a link to its file. |
| `markdown/<slug>-<id>.md` | One recipe, or one named variant resolved on its base, to read. See below. |
| `README.txt` | What this is, and where this page is. |

An import ignores every other entry. It never uses an entry's name as a path: a photo is stored under a new name
the server picks, and the rows that referred to it are rewritten to that name.

## Making and restoring one

- **In the app:** Settings → Library → Export everything; and, while the app has no recipes, Settings → Library →
  Import an export.
- **Over the API:** `GET /api/export` downloads one; `POST /api/export/import` restores one (a multipart `file`).
- **From a shell:** `uv run recipeasy-export <out.zip>` and `uv run recipeasy-import <in.zip>`, in `backend/`, each
  with `--data-dir` to name a data dir other than the configured one. Give `<out.zip>` as a path outside the
  repository (`"D:/Recipe exports/library.zip"`): a bare name would put your whole library in the public checkout.
  `recipeasy-import` refuses a data dir a server is running on (#368): stop it first, or import in the app.

An import is a **restore, not a merge**: the target must hold no recipe, variant, import job or tag of its own (409
otherwise, before the file is read); a starter tag (#272) counts as the cook's once renamed, retyped or relinked. A
fresh install qualifies, though it holds the seeded catalogue and the starter tags. **The export's catalogue, tags
and settings replace the target's**, including any ingredient added or edited, and any setting changed, before the
import.
Everything is checked before anything is written, and a refused import changes nothing.

## What is not in it

- **Import jobs, drafts and originals.** A draft is unfinished work. An original (a fetched page, an uploaded PDF or
  photo) is a copy of someone else's page or book, which a shared export would pass on. A saved recipe's `source`
  (its URL) is exported as usual. Backups copy the whole data dir, so they cover jobs and originals.
- **Derived data.** The resolved recipes, their derived diet and allergen tags and the search index are rebuilt by
  an import; so are each line's normalised quantity and each variant's status, which the document carries only for a
  reader's benefit. Name keys are recomputed.
- **Reference tables** every install has: regions, flags, tag kinds, schema versions.

## `recipeasy.json`

UTF-8 JSON. Keys appear in a fixed order and every list is sorted (the top-level lists by id; lines, steps and step
photos in their order), so two exports of one library differ only in `exported_at`.

**Field names are the database's column names, and values the stored values**, with booleans as `true`/`false`.
Ids are the app's stable ids: lowercase uuids, unchanged by export and import, each used once in the document.
Timestamps are UTC, as `2026-12-18T10:00:00.000Z`. A field that may be `null` may also be left out, and then reads
as `null` (or `false`, `[]`, `{}` for the fields that default to those).

### Top level

| Field | Type | Meaning |
|---|---|---|
| `format` | `"recipeasy-export"` | What this is. |
| `format_version` | integer | This format's version: `1`. See [Versions](#versions). |
| `schema_version` | integer | The database's migration number when exported (14 for Recipeasy 0.1.0). Informational, and read by the seed catch-up. |
| `app_version` | string | The Recipeasy version that exported it. Informational. |
| `exported_at` | timestamp | When. Informational. |
| `settings` | object | The app settings. |
| `categories` | list | The ingredient categories. |
| `ingredients` | list | The whole catalogue, seeded entries as the cook left them. |
| `tags` | list | The manual tags. |
| `recipes` | list | Every recipe. |
| `variants` | list | Every variant. |
| `files` | object | Every photo in the zip, by its entry name. |

### `settings`

| Field | Type | Meaning |
|---|---|---|
| `kitniyot` | `"on"` \| `"off"` | Whether Kosher for Passover also excludes kitniyot. Left out: `"on"`. |
| `kitchen_region` | `"us"` \| `"eu"` \| null | The eggs the cook buys; null when unset. |
| `shelves` | object | The Recipes page's shelf layout (#285). Left out while unset, and by an export from before it: the page then shows its default order with every shelf. |
| `translate_imports` | `"on"` \| `"off"` | Whether a model reading an import translates it into English (#294). Left out while `"on"`, the default, and by an export from before it, which then imports as `"on"`. |

`shelves` holds two lists of shelves, each a tag id in the export's `tags` or `"untagged"` (the shelf of recipes with
no type tag), none listed twice in a list:

| Field | Type | Meaning |
|---|---|---|
| `order` | list | The shelves in the cook's order; a shelf left out comes after them, in the default order. |
| `hidden` | list | The shelves hidden from the page and its lucky draw. |

### `categories[]`

| Field | Type | Meaning |
|---|---|---|
| `id` | uuid | |
| `name` | string | Not blank; no two share a name key. |
| `parent_id` | uuid \| null | The category it sits under; no category ends up under itself. |

### `ingredients[]`

| Field | Type | Meaning |
|---|---|---|
| `id` | uuid | A seeded ingredient keeps the seed's id. |
| `name` | string | Not blank. Names and aliases share one namespace: no two share a name key. |
| `category_id` | uuid \| null | |
| `density_g_per_ml` | number > 0 \| null | Null: unknown, so volume and weight do not convert. |
| `density_source` | string \| null | Where the density came from. |
| `default_item_size` | `each` `s` `m` `l` `xl` \| null | The size a counted line with none means. |
| `leavening` | boolean | |
| `measured_as` | `weigh` `pour` `count` | How a baker measures it (#169), which the default display follows: grams, millilitres, or a count first with its grams (eggs). Left out (an export from before it): `count` if `display_as_count` is true, else `weigh`; an import from before schema 17 also pours the seeded liquids migration 0017 pours (the seed catch-up). |
| `display_as_count` | boolean | Read, never written: what `measured_as` `count` replaced, true being `count` and false `weigh`. Given beside a `measured_as` it disagrees with, the export is refused. |
| `plural_name` | string \| null | The plural a counted line shows ("loaves of bread"), as stored; at most 200 characters, and not another ingredient's name or alias. Null, or left out (an export from before it), reads the plural by rule. |
| `aliases` | list of strings | Other names it is looked up by. |
| `flags` | object | Flag key → `"yes"`, `"no"` or `"depends"`: no, but only with a suitable product, so recipes using it say to check the brand (#234; an export from before it has none, and its curated values are marked on import, below). **A flag with no entry is unknown**, never no. Keys: `meat`, `fish`, `shellfish`, `slaughter_byproduct`, `animal_derived`, `dairy`, `egg`, `gluten`, `peanut`, `tree_nut`, `soy`, `sesame`, `alcohol`, `not_kosher`, `not_halal`, `chametz`, `kitniyot`. An animal flag recorded yes makes an unknown `animal_derived` yes on import, as a save does. |
| `item_weights` | list | `{size, region, weight_g, source}`: grams per item of a size. `region` null means every region; `"us"` or `"eu"` that region's recipes only. At most one per size and region. No entry: the weight is unknown. |
| `created_at`, `updated_at` | timestamp | |

### `tags[]`

| Field | Type | Meaning |
|---|---|---|
| `id` | uuid | |
| `name` | string | No two share a name key. |
| `kind` | `type` `cuisine` `occasion` `other` | |
| `parents` | list of uuids | The type tags it sits under in the type tag hierarchy (#272); left out when it has none, and by an export from before schema 29 (read as none). Only type tags have parents or are parents; no tag is its own parent, lists one twice or has more than 3; no cycle; at most 4 tags along any path from a top tag down. |

### `recipes[]`

| Field | Type | Meaning |
|---|---|---|
| `id` | uuid | |
| `title` | string | At most 50 characters when typed today; a longer one from before is exported and imported whole |
| `description` | string \| null | At most 5,000 characters when typed today; a longer one from before is kept whole (*Versions*) |
| `yield_quantity`, `yield_unit` | number > 0, string \| both null | What it makes ("1" "kg"). |
| `yield_label` | string \| null | A yield in words, instead of a quantity. |
| `aliases` | list of strings | Other names it is known by (#268), in order: at most 10, each at most 200 characters with a letter or digit, none its own title or listed twice. Across the export no two recipes share one, and none is another recipe's title, compared with case, spacing, punctuation and accents folded (titles alone may repeat). Left out when a recipe has none, so such an export still imports into a Recipeasy from before them; left out by every export from before them: none. An import refuses an export breaking these rules, naming the alias, rather than dropping it: one with aliases was made under them, so only a hand-edited file breaks them. |
| `extra_yields` | list | The same batch in other terms (#257), in order: `{quantity, unit, note, tin}`, `quantity` a number > 0, `unit` a unit name or free text (not blank, and not a multiple's word such as `batch` or `x`), `note` ("to frost") and `tin` ("muffin tin") strings or null, each at most 200 characters. At most 5, and only beside a yield (quantity or label). Left out when a recipe has none, so an export with no extra yields still imports into a Recipeasy from before them; left out by every export from before them: none. |
| `servings_low`, `servings_high` | 1–10 000 \| null | "Serves 8", or 8 to 10. |
| `measured_weight_g` | number > 0 \| null | What the whole recipe weighs. |
| `work_time_s`, `total_time_s` | whole seconds, at most 366 days \| null | |
| `complexity` | 1–10 \| null | |
| `tin_size` | string \| null | The tin the main yield is made in. |
| `region` | `"us"` \| `"eu"` \| null | Where the text comes from, which says what its item sizes mean; null when unknown. |
| `region_inferred` | boolean | Whether the app inferred `region` rather than the cook setting it. |
| `photo` | photo name \| null | An entry of `files`. |
| `source` | string \| null | Where it came from (a URL). |
| `notes` | string \| null | |
| `created_at`, `updated_at` | timestamp | |
| `revision` | whole number ≥ 1 | Which state of the recipe this is: one more with each save of it (#106). Restored as exported, so a device's edit that started from an earlier revision still conflicts after a restore. Left out by an export from before it: 1. |
| `tag_ids` | list of uuids | Its manual tags. |
| `lines` | list | Its ingredient lines, in order. |
| `steps` | list | Its steps, in order. |

**`lines[]`**, each naming exactly one of an ingredient and a sub-recipe:

| Field | Type | Meaning |
|---|---|---|
| `id` | uuid | Patches and step inputs point at it. |
| `position` | integer | Its place: 0, 1, 2, … in list order. |
| `group_label` | string \| null | "For the filling". |
| `quantity_text` | string \| null | As typed ("1½", "2-3", "a pinch"), at most 200 characters. |
| `quantity` | number > 0 \| null | For a range, its high end; null when unmeasured. |
| `unit` | string \| null | A unit name, or free text. `"x"` on a sub-recipe line is a multiple of that recipe ("2" × pound cake). |
| `item_size` | `each` `s` `m` `l` `xl` \| null | For a counted ingredient. |
| `normalised_quantity`, `normalised_unit` | number, `"g"` \| `"ml"` \| both null | The quantity in grams or millilitres, as the exporting app worked it out. An import works it out again. |
| `ingredient_id` | uuid \| null | |
| `sub_recipe_id` | uuid \| null | Another recipe of the export. |
| `sub_recipe_variant_id` | uuid \| null | One of that sub-recipe's variants; null for the sub-recipe itself. |
| `optional` | boolean | |
| `prep_note` | string \| null | "softened". |

**`steps[]`**:

| Field | Type | Meaning |
|---|---|---|
| `id` | uuid | |
| `position` | integer | 0, 1, 2, … in list order. |
| `text` | string | |
| `duration_s` | whole seconds, at most 366 days \| null | |
| `temperature`, `temperature_unit` | number, `"C"` \| `"F"` \| both null | |
| `inputs` | list | What the step uses: `{line_id}` (a line of this recipe) or `{from_step_id}` (an earlier step's output), each with `portion_kind` and `portion_value`. A portion is `"fraction"` (above 0, at most 1: "half the sugar") or `"amount"` (in the line's own unit); both null for the whole. |
| `photos` | list | `{id, position, path, caption, created_at}`, at most 6, in order. `path` is an entry of `files`; `caption` at most 300 characters; `created_at` left out reads as the time of the import. |

### `variants[]`

| Field | Type | Meaning |
|---|---|---|
| `id` | uuid | |
| `base_recipe_id` | uuid | The recipe it patches. |
| `name` | string | No two variants of one base share a name key. |
| `format_version` | integer | The **patch** format's version (ADR-0003, ADR-0007), not this document's: 1 or 2, the lowest that holds the patch, as stored. |
| `operations` | list | The patch as stored, in that patch format version. An import reads and upgrades it as a variant save does; a patch it cannot read (from a newer Recipeasy) is kept as it was, its variant marked as needing review. |
| `status` | `"ok"` \| `"needs_review"` | As the exporting app had it. An import works it out again. |
| `photo` | photo name \| null | The variant's own photo, an entry of `files` (#176). Left out when it has none (so an export with no variant photo still imports into 0.1.0), and by every export from before it; null or left out: it shows its base's. |
| `source` | string \| null | The variant's own source (#286), beside its base's `source`: who or where it comes from. Left out when it has none (so such an export still imports into a Recipeasy from before it; one with a source is refused there as an unknown field), and by every export from before it: none. |
| `created_at`, `updated_at` | timestamp | |

### `files`

An object from each photo's entry name (`photos/<32 hex>.jpg`, `.png` or `.webp`) to `{sha256, size}`: the hex
SHA-256 and the byte count of the entry. Every photo a recipe, variant or step refers to is listed once, and every
file listed is referred to by exactly one recipe, variant or step photo.

## The Markdown

For people, never read back. A file shows a recipe as the cook wrote it, a variant with its patch applied: the title,
its other names ("Also known as", a recipe's file only), what it makes (each extra yield on an "Or makes" line, with its note and tin), servings, times, complexity, tin, region, measured weight, source and manual tags; the lines as typed,
(yields, and amounts with no typed text, by the number and unit entered, "2 cup" as "2 cups", not rounded as the recipe page rounds them;
a multiple of a recipe as "⅓×" when it is exactly a common fraction, else to two decimals),
with their grams in brackets when they are known and the line is not typed in a weight; a sub-recipe line linking to
that recipe's (or variant's) file; numbered steps, with their duration, temperature and photos (relative links into
`photos/`); then the description and notes.

- A variant with a source of its own that is not its base's starts `Variant by: X · based on <base> (source: Y)`, as its
  page does, and has no separate source line.
- A recipe's file shows its photo. A variant's file shows its own photo, or none: its base's photo is in the base's
  file, which it links to.
- A variant with changes its patch could not apply starts with "Needs review: N changes could not be applied", and
  lists each with its place in the patch and why.
- A variant whose patch cannot be read (a newer Recipeasy's, or damaged) gets no file; the index lists it as
  unreadable. Its patch is in `recipeasy.json`, as stored.
- **No derived diet or allergen tags**: a file cannot be updated when an ingredient's flags change, and a stale
  "vegan" read later is a claim the data no longer supports.
- A file is named `<slug>-<first 8 characters of the id>.md` (the whole id when two would clash); the slug is the
  title's letters and digits, of any script, lowercased.
- Text is escaped: Markdown punctuation that would make a link, image, HTML, code or a heading of it is
  backslash-escaped, so a renderer shows it as written.

## Versions

`format_version` is this format's own number, independent of the database schema.

- **An optional field added** (a nullable column, say) does not bump it: an older export simply lacks the field,
  which then reads as its default.
- **A breaking change** (a field renamed or its meaning changed) bumps it, and adds a step to `UPGRADES` in
  `domain/export_format.py`: a pure function taking a version *n* document to version *n* + 1. An import runs the
  steps one version at a time, as patches are upgraded.
- An export of a **newer** version than the app reads is refused, never guessed at. So is an unknown field: data a
  newer version wrote is never silently dropped.

**The rule for migrations.** A migration that changes the meaning of stored data (as 0013's regions did) must come
with an upgrade step in the same PR. A migration that seeds catalogue data or tags must add its seed to `SEED_CATCH_UP` in
`services/library_import.py`, which re-applies it, by the migration's own rule, to an export from before it (the
export's catalogue and tags replace the target's, which would otherwise lose the seed). The starter tags are two:
an export from before schema 29 imports with its own tags as they were, plus every starter tag whose name it does
not use, linked only to other starter tags; one from before schema 33 gets 0033's second batch the same way, its
links to a first-batch tag made only while that tag is as seeded and the hierarchy's caps allow. One from before schema
36 gets 0036's step (#234): its curated ingredients' *no* values that depend on the product become `"depends"`, on an
entry still under its seeded id and name; `"depends"` itself was an optional value added, so the format stays at
version 1 (an older Recipeasy refuses an export holding it, naming the flag). `backend/tests/fixtures/export/`
holds one frozen export per format version, made from invented recipes and never edited; every build imports each
and checks explicit values, so forgetting fails CI. A new format version adds its own fixture.

**The rule for save rules.** An import checks each recipe and patch with the rules a save uses today, not the ones in
force when it was exported. So a change that tightens a save rule, or changes what makes two names the same (the
name key), must keep data that was valid before importing: keep it as the app keeps such data in the database
(marked for review, as an unreadable patch is, or left as it is, as a line whose amount no longer converts is), or
add an upgrade step. Add a case to the fixture's library for the rule, so CI checks it.

A name the unit table learns is such a tightening: "pièces" was free text, a measure of its own beside "piece", until
#296. So the two rules that compare units are not applied to an import: that a recipe's yields are in different
measures, and that a bracketed amount agrees with its line's. Such a recipe imports as it was, and the rule is applied
when it is next edited (`validate_recipe`, `stored`); for the yields, only when the edit changes them (`before`).

Later tightenings are treated the same way. A title or a variant's name is at most 50 characters; the other free text
has caps of its own (#365: a step and the description 5,000 characters, the notes 10,000, a prep note 500, a source
2,048, and the yield unit, yield label, tin size, a line's unit and a group's name 200); and a line with the text "1 lb
2 oz" holds their sum, 1.125, where it once held 1. An import keeps a longer name or text and the number as exported (a
line body with no `quantity` is read as it was then, as 1), and an edit is checked only where it changes the name, the
text, or the line's amount or unit; a variant's line or step may have the text or amount its base's or its stored
version has. A longer text is never cut: once changed, the cook shortens it to save.

## What an import checks

The file is untrusted (AGENTS.md rule 8). Before anything is written:

- The upload is at most 2 GiB and a zip of at most 200 000 entries, whose directory is at most 32 MiB. `recipeasy.json` is read with a 64 MiB cap and
  each photo with its declared size as the cap (at most 32 MiB), so a zip bomb stops at the cap. A photo's size and
  SHA-256 must match `files`, and it must be a JPEG, PNG or WebP image within the upload's pixel limits, of the type
  its name says. Its bytes are stored as exported, not re-encoded.
- The document must be this format, of a version the app reads, with every field of the right type, every id a
  lowercase uuid used once, every reference resolving inside the document, no two names sharing a name key where the
  catalogue forbids it, the tags' parents keeping the type tag hierarchy's rules, and no recipe or variant
  containing itself.
- Each recipe passes the rules a save checks (but the two that compare units, above), within the bounds a save enforces (times, servings, quantity text,
  captions), and each patch's line bodies the rules a variant save checks. A photo must decode whole.

An error is a 422 naming its place in the document: `recipes.3.lines.2.ingredient_id: names no ingredient in the
export`. A library that is not empty is a 409, and a file over a limit a 413.
