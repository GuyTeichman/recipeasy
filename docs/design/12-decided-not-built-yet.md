# Decided, not built yet

Agreed with the author, so the rest of this document describes the app *without* them. Move each into its own section
in the PR that builds it.

- **Patch format v2, the rest** (#287, planned and decided; [ADR-0007](../adr/0007-patch-format-v2.md)). Its texts and
  yields are built ([Variants and composition](05-variants-and-composition.md)); still to come (none of it
  changes the format, released in 0.10.0): the variant editor unlocking the description, notes, tin size and yields (changing the main yield clears the
  inherited extra yields, with a note and Undo); an import read as a variant setting them (a complete draft without
  notes or a description keeps the base's); and the variant page showing the warning that the base changed a detail
  the variant set for itself, with *keep mine* and *use the original's* (the format and the server side are built,
  [Variants and composition](05-variants-and-composition.md#base-changed); the page waits for the author to pick a
  mockup).
