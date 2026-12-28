# Decided, not built yet

Agreed with the author, so the rest of this document describes the app *without* them. Move each into its own section
in the PR that builds it.

- **Patch format v2, the rest** (#287, planned and decided; [ADR-0007](../adr/0007-patch-format-v2.md)). Its texts and
  yields are built ([Variants and composition](05-variants-and-composition.md)); still to come, before the first
  release that holds v2: the variant editor unlocking the description, notes, tin size and yields (changing the main yield clears the
  inherited extra yields, with a note and Undo); an import read as a variant setting them (a complete draft without
  notes or a description keeps the base's); and a warning on the variant page when the base changes a detail the
  variant set for itself (how it is detected awaits the author's approval, ADR-0007).
