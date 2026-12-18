-- Plural ingredient names (#124): an optional stored plural, for counted lines the English rules get wrong.
--
-- Existing data loads unchanged: no row the cook entered is changed or removed.
-- - NULL means "use the rules" (`domain.inflection`): "3 eggs", "2 bay leaves". A stored value is the plural
--   exactly as a counted line shows it, case included ("loaves of bread", or a Hebrew plural no rule can make).
-- - No backfill: every existing ingredient reads by rule.
-- - That a plural names no other ingredient (by name key, as an alias) is checked on save, like an alias.
-- - The resolved rows do not hold it, so nothing is rebuilt.

ALTER TABLE ingredient ADD COLUMN plural_name TEXT
  CHECK (plural_name IS NULL OR (trim(plural_name) <> '' AND length(plural_name) <= 200));
