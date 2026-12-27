# Decided, not built yet

Agreed with the author, so the rest of this document describes the app *without* them. Move each into its own section
in the PR that builds it.

- **Patch format v2** (#287, approved in principle; a written plan comes first, rule 6): `set_meta` also overrides the
  description, notes, main yield, extra yields and tin size, which a variant now always takes from its base. v1 patches
  stay valid and are never rewritten. Open: how a variant's own yield meets extra yields and sub-recipe amounts.
