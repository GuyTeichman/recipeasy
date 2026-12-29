# Decided, not built yet

Agreed with the author, so the rest of this document describes the app *without* them. Move each into its own section
in the PR that builds it.

- **Patch format v2, the rest** (#287, planned and decided; [ADR-0007](../adr/0007-patch-format-v2.md)). Its texts and
  yields are built ([Variants and composition](05-variants-and-composition.md)); still to come (none of it
  changes the format, released in 0.10.0): the variant editor unlocking the description, notes, tin size and yields (changing the main yield clears the
  inherited extra yields, with a note and Undo) and an import read as a variant setting them (a complete draft without
  notes or a description keeps the base's). The variant page's warning that the base changed a detail the variant
  set for itself is built ([Variants and composition](05-variants-and-composition.md#base-changed)).
- **Kept photos, the storage notices** (#412, in the plan the author approved; the rest is built,
  [Offline copy and local drafts](11-offline-copy-and-local-drafts.md#offline-copy)). The *Photos offline* row should
  also say, when `navigator.storage.persisted()` answers false, that this browser may clear what the app keeps when the
  device is short of space, and that installing the app makes that less likely (the plan's mockup 2, state 4). And on
  iOS, in Safari rather than the Home Screen app (`matchMedia('(display-mode: standalone)')` false): "Add the app to
  the Home Screen so Safari keeps the photos", since Safari deletes a site's storage after 7 days without a visit and
  Home Screen apps are exempt. Check both against WebKit's current storage policy when building them.
