# Offline copy and local drafts

Decided in #9; built in #51 (the offline copy) and #106 (revisions, the conflict screen and local drafts). Both live on the device, in the installed web app's service worker caches and browser storage, never on the server, so they need the HTTPS of ADR-0005 (or the mkcert fallback). The terms are in [`CONTEXT.md`](../../CONTEXT.md): offline copy, kept page, local draft, revision, conflict.

**Offline copy (#51)**

- The device keeps the app shell, the recipe list, and every recipe's and variant's default view (unscaled, in the device's units; past 500 recipes, the most recently changed). The recipes viewed most recently (the last 10) also keep their photos and the scale last used; one open while the app is offline counts as viewed once it is back (#467). Nothing is chosen by hand: pinning a recipe was removed, since every recipe opens offline anyway, and what older versions stored of it is dropped when the app starts. Keeping every photo could become a setting for the whole library later.
- It refreshes on start, when the server is back or the cook returns to the app (at most every 15 minutes), 30 seconds after the last of a run of saved changes, when the units change, and when the cook asks (Save for offline in the header's menu, #388); a refresh drops what the server no longer has. A banner says when the app is offline and how old the copy is. A 502, 503 or 504 from the proxy in front of the server counts as offline too; the app's own (a busy model), which are JSON, do not. Once the server answers again, every page reads its data again; an open form keeps what is typed. A variant's editor opens only on the server's answer, never on the copy.
- Offline nothing is saved to the server: *New recipe* and *Edit* open a local draft instead (below), and setting a region or deleting a recipe or variant waits for the server. Other units, and scales the copy does not hold, need the server too. It never holds import originals, settings or search (nor its "Did you mean"); what search shows before anything is typed, recently opened and changed recipes, comes from the recipe and variant lists it keeps, so that shows offline (#392).
- A new version of the app never reloads the page under an open editor.
- The copy's cache is named by a version (`web/src/offline/swFetch.ts`), raised by hand when an answer it keeps changes shape: the old copy is dropped and filled again from the server (#363).

**Revisions and conflicts (#106)**

- Each recipe has a revision, one more with each write to its own data. A save, a region change or a photo change may send the revision it expects, and is refused with a 409 carrying the recipe as it is now if the recipe has moved on. `POST /api/recipes` takes an id the client minted, so a retried create is never stored twice. Merging, deleting or renaming a tag raises the revision of the recipes that have it (not their `updated_at`): a save names tags by name, so one from before would bring the old tag back. A new kind, or a new spelling of the same name, does not: the name still finds the tag.
- A refused save shows the conflict screen: each changed field as it was, in the edit and on the server now, with a changed order of the lines or of the steps as one entry (#313). The cook edits on top of the server's version, saves theirs over it, or keeps the server's; the screen calls it "the other version" ("Saved meanwhile") (#388). Nothing merges on its own.

**Local drafts (#106)**

- Offline, *New recipe* and *Edit* open a local draft, kept in the device's IndexedDB as the cook types (a new recipe's once something is typed or a photo picked, so opening the form and leaving keeps nothing, #392) and marked on every screen as not saved; an editor open when the connection drops offers to keep its work as one. Each carries the version of its shape (`format`): `upgradeDraft` in `web/src/drafts/store.ts` brings an older one up to date, and one a newer version of the app kept is listed as that, never opened, uploaded or changed (#363). Photos and step photos (each up to 10 MiB) are kept with it.
- The Drafts page lists them and uploads one only when the cook presses Upload, whenever the server answers (at home or, through Tailscale, away). A new recipe is created under its device-minted id; an edit is saved only at the revision it started from, else it shows the conflict screen. Photos upload after the recipe. If the recipe has moved on by then, its photo is sent again for the revision it is at now, once, as a photo overwrites no text; but a photo the recipe was given meanwhile is replaced only when the cook, told of that very photo, tries again (#404). A draft the form would not save (a number it cannot read, no title) is not sent, and one the server refuses is kept: both show their errors beside the inputs once opened; one whose recipe was deleted can be kept as a new recipe.

## From the glossary

The detail below moved here word for word from the [glossary](../../CONTEXT.md) (#373), which keeps a short definition of each term and links to its part here.

### Revision

*Glossary: [Revision](../../CONTEXT.md#revision)*

A write sent with the revision it **expects** is refused when the recipe has moved on (a 409 carrying the recipe as it is now), so an edit that started from an older state never silently overwrites a save made since. Kept by export and import. Not `updated_at`: two saves in one millisecond, or a clock set back, must still differ.

### Local draft

*Glossary: [Local draft](../../CONTEXT.md#local-draft)*

A new recipe's draft carries the id the recipe will have (a uuid4 the device minted), so an upload retried after a lost answer finds it already saved; an edit's carries the recipe as it was and the **revision** it started from, so an upload is refused with a **conflict** if the recipe was saved since. Its photos are kept on the device with it and uploaded after the recipe is saved (the draft lasts until they are in, or the cook forgets them). Opening Edit offline reopens the recipe's draft if there is one. It belongs to the **account** that wrote it (#47): only that account sees or uploads it (one from before there were accounts, the owners), and signing out deletes it, after a warning.

### Conflict

*Glossary: [Conflict](../../CONTEXT.md#conflict)*

Shown field by field in three versions: what it was then (the *base*), the edit, and the server's version now; lines and steps are matched by stored id, and a changed order is one entry for the whole list, on the side that changed it (#313). Versions are compared by what a save sends, and two that differ never read the same (#304). The cook chooses: edit on top of the server's version (with their changes listed to copy in), save theirs over it (still conditional, on the server's revision now), or keep the server's. Nothing is merged automatically.

### Offline copy

*Glossary: [Offline copy](../../CONTEXT.md#offline-copy)*

Nothing is saved from it; a recipe edited offline becomes a **local draft**, which is why it also keeps each recipe as stored and the ingredient and unit lists. It keeps the names of the **derived tags** too, which every recipe's page shows. Refreshed on start, on getting the server back and on returning to the app (at most every 15 minutes), 30 seconds after the last of a run of saved changes, and when the units change; a refresh deletes what the server no longer has, and a recipe the server answers as gone leaves it at once. Never holds import originals, an ingredient's own page, settings or search.
