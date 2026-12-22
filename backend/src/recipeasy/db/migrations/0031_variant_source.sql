-- A variant's own source (#286): who or where it comes from, separately from its base recipe's source.
--
-- Free text, as `recipe.source` is: a person, a book, a web address. A column beside `photo`, not a patch operation,
-- so the patch format (ADR-0003) is unchanged. NULL: none, and the variant shows its base's source alone.
--
-- Existing data loads unchanged: this adds a nullable column, and every variant reads NULL.

ALTER TABLE variant ADD COLUMN source TEXT;
