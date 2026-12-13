-- Servings and a measured yield (#75): how many a recipe serves ("Serves 8", "Serves 8-10"), and what the
-- whole recipe weighs ("1.2 kg batter"), so a recipe whose yield is counted ("2 layers") can still be
-- used by weight in another recipe.
--
-- Existing data loads unchanged: three nullable columns, and no row is touched. Empty means unknown;
-- nothing is ever filled in by guessing.
--
-- A range of servings is low to high; a single number is low with no high. A high end needs a low one:
-- the explicit IS NOT NULL is needed, because `servings_high >= NULL` is NULL, which a CHECK lets through.

ALTER TABLE recipe ADD COLUMN servings_low INTEGER CHECK (servings_low > 0);
ALTER TABLE recipe ADD COLUMN servings_high INTEGER
  CHECK (servings_high IS NULL OR (servings_low IS NOT NULL AND servings_high >= servings_low));
ALTER TABLE recipe ADD COLUMN measured_weight_g REAL CHECK (measured_weight_g > 0);
