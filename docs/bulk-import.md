# Bulk import

`recipeasy-batch-import` imports many recipes in one go: a folder of PDFs and photos, a Chrome bookmarks
folder, or a text file of URLs, in any mix. Every item becomes an import job **in review**, exactly as the
Import page makes one; nothing is saved as a recipe until you review it in the app.

Run it in `backend/`. It works on the same data dir as the server (`RECIPEASY_DATA_DIR`, or `--data-dir`),
which must already hold a database (start Recipeasy there once). The server may keep running meanwhile.

```text
uv run recipeasy-batch-import [--folder PATH]... [--bookmarks-folder PATH]... [--bookmarks-file FILE]
                              [--urls FILE]... [--extract] [--reader claude|local]
                              [--dry-run] [--data-dir DIR]
```

- `--folder PATH`: every PDF and JPEG, PNG and WebP photo under the folder, at any depth. Other files are
  ignored; HEIC photos are listed as skipped (save them as JPEG first). Each file is still checked by its
  content, with the app's limits: PDFs up to 64 MiB (a model reads a long one in parts), photos up to 10 MiB.
- `--bookmarks-folder PATH`: the http(s) bookmarks in a Chrome folder and its subfolders. Name it by its name
  (`Recipes`) or, when two folders share a name, by more of its path (`Bookmarks bar/Recipes`). Chrome's
  default profile is read (`%LOCALAPPDATA%\Google\Chrome\User Data\Default\Bookmarks`); another profile's file
  can be given with `--bookmarks-file`.
- `--urls FILE`: one URL a line; blank lines and lines starting with `#` are left out.
- `--reader claude` or `--reader local`: which model reads, with `--extract`: Claude, or the models on this PC. Without
  it, the default one ([`model-extraction.md`](model-extraction.md), *Choosing who reads*).
- `--extract`: have the model read the files, and the pages that hold no recipe data. Without it, files are
  captured and wait for the review page's **Read with …** button, and pages are drafted only from their recipe data.
- `--dry-run`: list what would happen, with a rough estimate of the model's likely cost, and import nothing.
  The estimate is worked out locally from each file's size and pages; nothing is sent, not even to count.

## What happens to each item

- **Pages** are fetched by the same fetcher as the Import page (public addresses only, 5 MiB, 30 s), one at a
  time. Their schema.org recipe data is read first, then their text; both are free. The model reads a page
  only when both find nothing, and only with `--extract`. A photo the page names is fetched the same way and
  offered in the review, as the Import page offers it; one that can't be fetched only leaves a note. Ctrl-C
  while a photo is fetched keeps the page's draft, with a note that its photo wasn't fetched, and stops the run.
- **Files** are stored as the Import page stores an upload. With `--extract` the model reads them; a document
  holding several recipes gives several drafts.
- **Already imported** items are skipped: the same URL (as given, or where it redirected to), or a file with
  the same bytes, whatever its name or folder. An item captured without `--extract` is offered to the model
  on a later run with `--extract`; one the model has already read is never sent again, so a re-run doesn't pay
  twice (unless the run was interrupted with Ctrl-C during a model call, before its result was stored).
  A draft you **discarded** in the app counts as not imported: the same command imports it again, and with
  `--extract` pays for it again, so move such files out of the folder before re-running.
- **A failure** (a refused address, an unreadable file, the model unreachable) is reported and the run goes on.
- **The cost caps** apply, the same as the app's (`docs/model-extraction.md`). Each call's exact input is
  counted first (free), and its worst case reserved against the caps before anything is sent. A file over the
  per-import cap (`RECIPEASY_MODEL_IMPORT_CAP_USD`, `RECIPEASY_MODEL_MAX_INPUT_TOKENS`) fails alone and the
  run goes on. When the monthly cap (`RECIPEASY_MODEL_MONTHLY_CAP_USD`) would be passed, the run stops cleanly
  and says how many items are left: raise the cap in `.env` (it only stops the app, never Anthropic's own
  billing) or wait for next month, and run the same command again to carry on.
- **One model call at a time**, between the command and the app: while the app is extracting, the command
  waits for it (checking every 10 s, up to about 2.5 minutes, then that item fails and a re-run picks it up),
  and the app's **Read with …** button says another extraction is running while the command sends one.
- Folder links and junctions are not followed, and URLs holding control characters are skipped.

At the end it prints a summary: drafts created, items skipped, failures with their reasons, what is left,
and the model's spend this month. The exit code is 0 when every item was done or skipped, 1 otherwise.

## Reviewing drafts that name each other

A folder often holds a recipe and the recipes it is built from: a layer cake's assembly ("1 Recipe Chocolate
Cake", "½ Recipe Ganache") beside the cake and the ganache, each its own file. In review, such a line is
offered every saved recipe and every other draft whose title matches its name (a possessive and a leading
"recipe" or "batch" set aside). A saved recipe is picked with one tap; a draft is "still a draft: save it
first", since a line can only use a saved recipe. So **save the base recipes first** (the cake, the ganache),
then open the assembly: its lines then offer the saved recipes. If the assembly is already open, reload it
after saving the others. Nothing is ever linked for you.

## Examples

A folder of scanned recipe cards, first as a dry run to see the cost, then for real:

```powershell
cd backend
uv run recipeasy-batch-import --folder "D:\Recipes\Cards" --extract --dry-run
uv run recipeasy-batch-import --folder "D:\Recipes\Cards" --extract
```

```text
3 item(s) to import into C:\Recipeasy\data
[1/3] D:\Recipes\Cards\lemon-drizzle.jpg: drafted by the model
[2/3] D:\Recipes\Cards\Cakes\sponges.pdf: 2 drafts by the model
[3/3] D:\Recipes\Cards\Cakes\blank-page.png: the model found no recipe in this file

Summary
  Drafts created: 3
  Captured with no draft yet: 1 (in the Import list; extract or fill in by hand)
  Skipped, already imported: 0
  Failed: 0
  Model spend this month: $0.41
```

A Chrome bookmarks folder, drafting only what the pages' own recipe data gives (free):

```powershell
uv run recipeasy-batch-import --bookmarks-folder "Bookmarks bar/Recipes"
```

Then the pages that had no recipe data, by the model:

```powershell
uv run recipeasy-batch-import --bookmarks-folder "Bookmarks bar/Recipes" --extract
```
