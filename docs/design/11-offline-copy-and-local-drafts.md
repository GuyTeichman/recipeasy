# Offline copy and local drafts

Decided in #9; built in #51 (the offline copy) and #106 (revisions, the conflict screen and local drafts). Both live on
the device, in the installed web app's service worker caches and browser storage, never on the server, so they need the
HTTPS of ADR-0005 (or the mkcert fallback). The terms are in [`CONTEXT.md`](../../CONTEXT.md): offline copy, kept page,
local draft, revision, conflict.

<a id="offline-copy"></a>**Offline copy (#51)**

- The device keeps the app shell, the recipe list, and every recipe's and variant's default view (unscaled, in the
  device's units; past 500 recipes, the most recently changed). The recipes viewed most recently (the last 10) also keep
  their photos and the scale last used; one open while the app is offline counts as viewed once it is back (#467). It
  also keeps each recipe as stored and the ingredient and unit lists, for a local draft (below), and the names of the
  derived tags, which every recipe's page shows. Nothing is chosen by hand: pinning a recipe was removed, since every
  recipe opens offline anyway, and what older versions stored of it is dropped when the app starts. Keeping every photo
  is a setting of each device (#412): *Photos offline*, in Settings' group *This device*, which owners and readers
  both have; its photos are the device's **kept photos**. `GET /api/photos` lists every recipe, variant and step photo (never an
  import's) at the URL the views link, with its size in bytes and the total, and carries an ETag, so a refresh with
  nothing changed costs an empty 304. The device's photo store (`web/src/offline/photos.ts`, `photoStore.ts`)
  keeps them. Off (the default), the row shows how many photos there are, what they weigh and the free space the browser
  reports, before anything downloads; turning it on asks first only when they would take more than 80% of that free
  space or leave less than 50 MB of it, or the device is on mobile data and would download on it (with the size not
  known yet, only that), and asks the browser to keep the app's storage
  (`navigator.storage.persist()`, which it may refuse). Its setting is kept on the device under
  its own key and stays after sign-out, which deletes the photos. Turned on, it keeps every listed photo in its own
  cache, `recipeasy-photos-v1`, which a new version of the copy never drops; the worker answers a photo it holds from
  there even online. That is safe because a photo's URL carries its stored file's name, random and new with every
  upload: a replaced photo gets a new URL in the views, and the old one leaves the store at the next fill (the server
  itself answers an old URL with today's photo). After each refresh of the copy (and once on start, so a fill cut short
  by a reload carries on) it reads the list (with its ETag), deletes kept photos no longer listed, and downloads the
  missing ones: dish photos first, then step photos, each from the recipe changed last, three at a time, outside the
  browser's HTTP cache. Only an image is kept: any other answer (a proxy's or a sign-in page), a server error or a lost
  connection stops the fill until the next refresh; a photo deleted meanwhile (404) is skipped. It can be paused
  (remembered on the device, and followed by the app's other tabs, as is turning it off), asks its caller before every
  20 photos whether it may download now, and stops on running out of storage; after that it tries again only once the
  library shrinks or the cook asks. Recipes come before photos: while the copy itself is out of storage, the fill stops
  and waits. Before each batch it also waits (`deviceChecks.ts`) while the
  browser asks to save data (Data Saver), when the next batch would leave less than 50 MB free (kept for drafts, whose
  photos matter more), and,
  when the cook chose *Download on Wi-Fi only*, while the browser says the device is on mobile data. Only Chrome on
  Android (and ChromeOS) names the connection (`navigator.connection.type`); elsewhere the row says the browser can't
  tell, and photos download on any connection. A storage estimate that never answers counts as unknown after 5
  seconds. Stopped (the server out of reach, say) it tries again by itself when the network changes or the server is
  back; waiting, only when what it waits for may be over (off mobile data, Data Saver off, the margin free again), so
  a change of speed alone fetches nothing. The row shows the download's progress with Pause and Resume, what is kept when done (the counts when
  some could not be downloaded), why it waits, and Try again when it stopped or storage ran out. The storage notices it does not have yet are in
  [Decided, not built yet](12-decided-not-built-yet.md).
  Turning it off deletes the whole cache and says how much that freed. Offline, a recipe page whose photo this device
  did not keep shows the plate where the photo goes, with "Photo not on this device". The group also has an *Offline
  copy* row: how old the copy is, and *Save for offline now*, as in the header's menu.
- It refreshes on start, when the server is back or the cook returns to the app (at most every 15 minutes), 30 seconds
  after the last of a run of saved changes, when the units change, and when the cook asks (Save for offline in the
  header's menu, #388); a refresh drops what the server no longer has, and a recipe the server answers as gone leaves it
  at once. A banner says when the app is offline and how old the copy is. A 502, 503 or 504 from the proxy in front of
  the server counts as offline too; the app's own (a busy model), which are JSON, do not. Once the server answers again,
  every page reads its data again; an open form keeps what is typed. A variant's editor opens only on the server's
  answer, never on the copy.
- Offline nothing is saved to the server: *New recipe* and *Edit* open a local draft instead (below), and setting a
  region or deleting a recipe or variant waits for the server. Other units, and scales the copy does not hold, need the
  server too, for now: working them out on the device from a scalable copy of each recipe is decided
  ([ADR-0008](../adr/0008-scaling-on-the-device.md), #413) and listed in [Decided, not built
  yet](12-decided-not-built-yet.md). It never holds import originals, an ingredient's own page, settings or search
  (nor its "Did you mean"); what search shows before anything is typed, recently opened and changed recipes, comes
  from the recipe and variant lists it keeps, so that shows offline (#392).
- A new version of the app never reloads the page under an open editor.
- The copy's cache is named by a version (`web/src/offline/swFetch.ts`), raised by hand when an answer it keeps changes
  shape: the old copy is dropped and filled again from the server (#363).

**Revisions and conflicts (#106)**

- <a id="revision"></a>Each recipe has a revision, one more with each write to its own data. A save, a region change or
  a photo change may send the revision it expects, and is refused with a 409 carrying the recipe as it is now if the
  recipe has moved on, so an edit that started from an older state never silently overwrites a save made since. The
  revision is kept by export and import. It is not `updated_at`: two saves in one millisecond, or a clock set back, must
  still differ. `POST /api/recipes` takes an id the client minted, so a retried create is never stored twice. Merging,
  deleting or renaming a tag raises the revision of the recipes that have it (not their `updated_at`): a save names tags
  by name, so one from before would bring the old tag back. A new kind, or a new spelling of the same name, does not:
  the name still finds the tag.
- <a id="conflict"></a>A refused save shows the conflict screen: each changed field in three versions, as it was then
  (the *base*), in the edit and on the server now. Lines and steps are matched by stored id, and a changed order of the
  lines or of the steps is one entry for the whole list, on the side that changed it (#313). Versions are compared by
  what a save sends, and two that differ never read the same (#304). The cook edits on top of the server's version (with
  their changes listed to copy in), saves theirs over it (still conditional, on the server's revision now), or keeps the
  server's; the screen calls it "the other version" ("Saved meanwhile") (#388). Nothing merges on its own.

**Local drafts (#106)**

- <a id="local-draft"></a>Offline, *New recipe* and *Edit* open a local draft, kept in the device's IndexedDB as the
  cook types (a new recipe's once something is typed or a photo picked, so opening the form and leaving keeps nothing,
  #392) and marked on every screen as not saved; an editor open when the connection drops offers to keep its work as
  one. Each carries the version of its shape (`format`): `upgradeDraft` in `web/src/drafts/store.ts` brings an older one
  up to date, and one a newer version of the app kept is listed as that, never opened, uploaded or changed (#363).
  Photos and step photos (each up to 10 MiB) are kept with it. Opening Edit offline reopens the recipe's draft if there
  is one. A draft belongs to the account that wrote it, as [Security, backup, and
  safety](09-security-backup-and-safety.md) describes.
- The Drafts page lists them and uploads one only when the cook presses Upload, whenever the server answers (at home or,
  through Tailscale, away). A new recipe is created under its device-minted id; an edit's draft carries the recipe as it
  was and the revision it started from, and is saved only at that revision, else it shows the conflict screen. Photos
  upload after the recipe; the draft lasts until they are in, or the cook forgets them. If the recipe has moved on by
  then, its photo is sent again for the revision it is at now, once, as a photo overwrites no text; but a photo the
  recipe was given meanwhile is replaced only when the cook, told of that very photo, tries again (#404). A draft the
  form would not save (a number it cannot read, no title) is not sent, and one the server refuses is kept: both show
  their errors beside the inputs once opened; one whose recipe was deleted can be kept as a new recipe.
