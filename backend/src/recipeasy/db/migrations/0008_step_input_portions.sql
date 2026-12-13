-- Step input portions (#76): how much of a line, or of an earlier step's output, a step uses ("half the
-- filling", "reserve ½ cup of the milk").
--
-- Existing data loads unchanged: two nullable columns, no rows touched. An input with no portion uses
-- the whole thing (or whatever is left), which is what every input meant before.
--
-- - 'fraction': a share of the whole, above 0 and at most 1. It stays the same share when the recipe
--   scales. The only kind an input from an earlier step takes, since a step's output has no amount.
-- - 'amount': in the line's own unit (the app converts one typed in another unit before saving), so it
--   scales with the recipe just as the line does. It may be more than the line: that is flagged, not
--   refused, so a typo never blocks a save.
--
-- ADD COLUMN cannot add a table constraint, but SQLite lets a column's CHECK read the row's other
-- columns, so the rules that tie the two columns (and the input's source) together sit on portion_value.

ALTER TABLE step_input ADD COLUMN portion_kind TEXT CHECK (portion_kind IN ('fraction','amount'));

ALTER TABLE step_input ADD COLUMN portion_value REAL
  CHECK (portion_value > 0)
  CHECK ((portion_kind IS NULL) = (portion_value IS NULL))
  CHECK (portion_kind IS NOT 'fraction' OR portion_value <= 1)
  CHECK (from_step_id IS NULL OR portion_kind IS NOT 'amount');
