-- A recipe's revision (#106): which state of the recipe an edit started from.
--
-- Every write to a recipe's own data (a save, its region, its photo, a step photo added, changed or removed) adds one,
-- in the statement that stamps `updated_at`. A write sent with the revision it expects is refused when the recipe has
-- moved on, so an edit made on a device away from the server never silently overwrites a save made since. A counter,
-- not `updated_at`: two saves in one millisecond, or a clock set back, must still differ.
--
-- Existing data loads unchanged: every recipe starts at revision 1, and no other row is touched.

ALTER TABLE recipe ADD COLUMN revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1);
