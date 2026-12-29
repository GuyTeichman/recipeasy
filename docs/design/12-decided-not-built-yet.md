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
- **Scaling and units offline** (#413, decided 2026-12-29; [ADR-0008](../adr/0008-scaling-on-the-device.md)). Offline,
  the recipe page's scale and units controls work as online, for every recipe and variant: any factor, a target yield or
  weight, every unit setting and a sub-recipe at its share (shopping lists stay as last loaded, #415). The server
  publishes a **scalable copy** of each recipe and variant (its tree resolved at factor 1, with every fact the text
  needs already looked up, the region's weight per item or why it is unknown included, and the scaling rules version),
  and the offline copy keeps one for every recipe. The device multiplies and words the amounts with a TypeScript mirror
  of `display.py`, used only offline for a page the copy does not hold; online the server's answer is shown. The page
  reads as the server's would, with no note saying the device worked it out. A copy made for other scaling rules, or
  one the shadow check marked (online, the device's answer differed from the server's: logged, no banner), falls back
  to today's behaviour: the controls offer only what the copy holds. A generated parity corpus, run by pytest and
  Vitest, keeps the two in step; only its fingerprint is committed, beside the rules version, and it also guards the
  web app's existing hand copies of unit rules ([Offline copy](11-offline-copy-and-local-drafts.md#offline-copy),
  [Units and scaling](04-units-and-scaling.md#where-worked-out)).
