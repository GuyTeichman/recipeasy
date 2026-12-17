-- Regions (#67): where a recipe's text comes from, which says what its item sizes mean. A US large
-- egg is 50 g out of the shell, an EU large one about 60 g.
--
-- - `region` lists the regions, like `flag`: adding one later is an INSERT plus its weights, not a
--   rebuild of `recipe` for a CHECK list. `eu` covers UK recipes too: the UK kept the EU's egg
--   weight bands (retained Regulation (EC) No 589/2008, Art. 4), with "very large" for XL.
-- - `recipe.region` is NULL when unknown, and existing recipes stay unknown: a region is never
--   guessed for them. `region_inferred` says whether the app inferred it (1) or the cook set it (0).
-- - `ingredient_item_weight` gains `region`. NULL means the weight holds everywhere (a garlic clove,
--   a stick of butter); a row for a region holds for that region's recipes only, and a recipe never
--   borrows another region's weight. A WITHOUT ROWID primary key cannot hold NULL, so the table is
--   rebuilt as a rowid table, with one row per (ingredient, size, region or none).
--
-- Like 0004, every seed step yields to the user's own data:
-- - 0003's six egg, egg white and egg yolk rows become `us`, but only where weight and source are
--   still exactly the seed's. A row the user edited is theirs: it stays region-free, as it was.
-- - EU rows are added only where the ingredient still has its seeded name, the seeded US row they
--   rest on is still there, and the user has no region-free row for that size of their own.
-- - Lines that count an ingredient whose weight for the line's size is now regional lose their
--   grams: they were US grams, silently, and with the region unknown they are unknown. Typed
--   weights ("100 g egg"), volumes and region-free counts ("1 stick butter") keep theirs. Saving
--   the recipe with a region brings them back.

CREATE TABLE region (
  key   TEXT PRIMARY KEY CHECK (key GLOB '[a-z]*' AND key NOT GLOB '*[^a-z_]*'),
  label TEXT NOT NULL
) STRICT;

INSERT INTO region (key, label) VALUES ('us', 'US'), ('eu', 'EU/UK');

ALTER TABLE recipe ADD COLUMN region TEXT REFERENCES region(key);
ALTER TABLE recipe ADD COLUMN region_inferred INTEGER NOT NULL DEFAULT 0 CHECK (region_inferred IN (0,1));

CREATE TABLE ingredient_item_weight_new (    -- no row for a size = weight unknown
  ingredient_id TEXT NOT NULL REFERENCES ingredient(id) ON DELETE CASCADE,
  size          TEXT NOT NULL CHECK (size IN ('each','s','m','l','xl')),
  region        TEXT REFERENCES region(key),   -- NULL = the same in every region
  weight_g      REAL NOT NULL CHECK (weight_g > 0),
  source        TEXT
) STRICT;

INSERT INTO ingredient_item_weight_new (ingredient_id, size, region, weight_g, source)
SELECT ingredient_id, size, NULL, weight_g, source FROM ingredient_item_weight;

DROP TABLE ingredient_item_weight;

ALTER TABLE ingredient_item_weight_new RENAME TO ingredient_item_weight;

-- ifnull: in a UNIQUE index two NULLs differ, and two region-free rows for one size must not.
CREATE UNIQUE INDEX ingredient_item_weight_key ON ingredient_item_weight (ingredient_id, size, ifnull(region, ''));

-- 0003's egg rows are USDA's, so US. A row whose weight or source the user changed is not touched.
UPDATE ingredient_item_weight SET region = 'us'
WHERE region IS NULL AND (ingredient_id, size, weight_g, source) IN (VALUES
  ('a3a6b963-6907-4629-95a0-320bde2fd067', 's', 38.0, 'USDA FoodData Central, SR Legacy FDC ID 171287 (Egg, whole, raw, fresh): 1 small = 38 g'),
  ('a3a6b963-6907-4629-95a0-320bde2fd067', 'm', 44.0, 'USDA FoodData Central, SR Legacy FDC ID 171287 (Egg, whole, raw, fresh): 1 medium = 44 g'),
  ('a3a6b963-6907-4629-95a0-320bde2fd067', 'l', 50.0, 'USDA FoodData Central, SR Legacy FDC ID 171287 (Egg, whole, raw, fresh): 1 large = 50 g'),
  ('a3a6b963-6907-4629-95a0-320bde2fd067', 'xl', 56.0, 'USDA FoodData Central, SR Legacy FDC ID 171287 (Egg, whole, raw, fresh): 1 extra large = 56 g'),
  ('e8683088-8ea9-43c2-8126-c70777236012', 'l', 33.0, 'USDA FoodData Central, SR Legacy FDC ID 172183 (Egg, white, raw, fresh): 1 large = 33 g'),
  ('2a3ae74a-bfd0-4927-b3a9-64ab6458da4b', 'l', 17.0, 'USDA FoodData Central, SR Legacy FDC ID 172184 (Egg, yolk, raw, fresh): 1 large = 17 g')
);

-- EU eggs. The EU grades by weight in the shell: Commission Delegated Regulation (EU) 2023/2465,
-- Art. 5(1) (replacing Regulation (EC) No 589/2008, Art. 4, with the same bands): XL >= 73 g,
-- L 63 g to under 73 g, M 53 g to under 63 g, S under 53 g. Stored: the band's midpoint times the
-- edible share, 0.88, from SR Legacy's 12 % refuse (shell) for NDB 01123, Egg, whole, raw, fresh
-- (FDC ID 171287; FOOD_DES.txt of the SR28 download). S and XL are open-ended, so have no midpoint
-- and no row: unknown, never the US figure (rule 7).
-- EU white and yolk: no EU source splits an egg, so they are derived from the stored EU egg with
-- USDA's large-egg proportions (white 33 g and yolk 17 g of a 50 g egg), and the source says so.
-- `basis_size` is the size of the ingredient's seeded US row the figure rests on.
WITH seed (ingredient_id, name_key, size, basis_size, weight_g, source) AS (VALUES
  ('a3a6b963-6907-4629-95a0-320bde2fd067', 'egg', 'm', 'm', 51, 'Commission Delegated Regulation (EU) 2023/2465, Art. 5(1): medium (M) = 53 g to under 63 g in shell; band midpoint 58 g x 0.88 = 51.04 g, rounded to 51 g. 0.88 = the edible share after USDA FoodData Central, SR Legacy FDC ID 171287 (Egg, whole, raw, fresh) refuse of 12 % (shell)'),
  ('a3a6b963-6907-4629-95a0-320bde2fd067', 'egg', 'l', 'l', 60, 'Commission Delegated Regulation (EU) 2023/2465, Art. 5(1): large (L) = 63 g to under 73 g in shell; band midpoint 68 g x 0.88 = 59.84 g, rounded to 60 g. 0.88 = the edible share after USDA FoodData Central, SR Legacy FDC ID 171287 (Egg, whole, raw, fresh) refuse of 12 % (shell)'),
  ('e8683088-8ea9-43c2-8126-c70777236012', 'egg white', 'm', 'l', 34, 'Derived: EU medium egg 51 g x 33/50 = 33.66 g, rounded to 34 g. 33/50 = the white of a large egg, USDA FoodData Central, SR Legacy FDC ID 172183 (Egg, white, raw, fresh): 1 large = 33 g, over FDC ID 171287 (Egg, whole, raw, fresh): 1 large = 50 g'),
  ('e8683088-8ea9-43c2-8126-c70777236012', 'egg white', 'l', 'l', 40, 'Derived: EU large egg 60 g x 33/50 = 39.6 g, rounded to 40 g. 33/50 = the white of a large egg, USDA FoodData Central, SR Legacy FDC ID 172183 (Egg, white, raw, fresh): 1 large = 33 g, over FDC ID 171287 (Egg, whole, raw, fresh): 1 large = 50 g'),
  ('2a3ae74a-bfd0-4927-b3a9-64ab6458da4b', 'egg yolk', 'm', 'l', 17, 'Derived: EU medium egg 51 g x 17/50 = 17.34 g, rounded to 17 g. 17/50 = the yolk of a large egg, USDA FoodData Central, SR Legacy FDC ID 172184 (Egg, yolk, raw, fresh): 1 large = 17 g, over FDC ID 171287 (Egg, whole, raw, fresh): 1 large = 50 g'),
  ('2a3ae74a-bfd0-4927-b3a9-64ab6458da4b', 'egg yolk', 'l', 'l', 20, 'Derived: EU large egg 60 g x 17/50 = 20.4 g, rounded to 20 g. 17/50 = the yolk of a large egg, USDA FoodData Central, SR Legacy FDC ID 172184 (Egg, yolk, raw, fresh): 1 large = 17 g, over FDC ID 171287 (Egg, whole, raw, fresh): 1 large = 50 g')
)
INSERT INTO ingredient_item_weight (ingredient_id, size, region, weight_g, source)
SELECT ingredient_id, size, 'eu', weight_g, source FROM seed
WHERE EXISTS (SELECT 1 FROM ingredient i WHERE i.id = seed.ingredient_id AND i.name_key = seed.name_key)
  AND EXISTS (
    SELECT 1 FROM ingredient_item_weight w
    WHERE w.ingredient_id = seed.ingredient_id AND w.size = seed.basis_size AND w.region = 'us'
  )
  AND NOT EXISTS (
    SELECT 1 FROM ingredient_item_weight w
    WHERE w.ingredient_id = seed.ingredient_id AND w.size = seed.size AND w.region IS NULL
  );

-- Grams that rested on a weight that is now regional. A line counts when its unit is empty (a bare
-- number) or a count unit, spelled as recipeasy.domain.units looks units up: case, dots and
-- underscores ignored, and whitespace at the ends (tab, newline, no-break space) trimmed;
-- tests/test_region_schema.py checks every count spelling. Its size is its own, else its
-- ingredient's default, else `each`, as in Ingredient.weight_per_item.
UPDATE ingredient_line SET normalised_quantity = NULL, normalised_unit = NULL
WHERE normalised_quantity IS NOT NULL
  AND ingredient_id IS NOT NULL
  AND (
    unit IS NULL
    OR trim(lower(replace(replace(unit, '.', ' '), '_', ' ')), ' ' || char(9, 10, 11, 12, 13, 160)) IN (
      '', 'piece', 'pieces', 'pc', 'pcs', 'item', 'items', 'whole', 'clove', 'cloves', 'egg', 'eggs', 'stick', 'sticks'
    )
  )
  AND EXISTS (
    SELECT 1 FROM ingredient_item_weight w WHERE w.ingredient_id = ingredient_line.ingredient_id AND w.region IS NOT NULL
  )
  AND NOT EXISTS (
    SELECT 1 FROM ingredient_item_weight w JOIN ingredient i ON i.id = w.ingredient_id
    WHERE w.ingredient_id = ingredient_line.ingredient_id
      AND w.region IS NULL
      AND w.size = coalesce(ingredient_line.item_size, i.default_item_size, 'each')
  );
