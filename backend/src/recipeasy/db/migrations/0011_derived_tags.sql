-- Derived diet and allergen tags (#35): the flag keys, a few certain flag values for the seed
-- catalogue, the app settings table with the kitniyot setting, and the derived tags of each resolved
-- recipe.
--
-- Existing data loads unchanged: no row the cook entered is changed or removed.
-- - The 17 flags are the design doc's ("Derived tags"). Before this, no flag was defined, so no
--   ingredient could hold one: every flag value below is new, never an overwrite.
-- - Only *yes* values are seeded, and only where they are certain from the ingredient's name. A yes can
--   only make a tag fail, the safe direction (CLAUDE.md rule 7); every *no* is left for the cook to
--   record, so no tag can read yes from seeded data alone. Each animal flag comes with animal_derived,
--   as saving an ingredient requires. A value is seeded only on an ingredient that still exists under
--   its seeded id and seeded name (a "Salted butter" renamed "Margarine" gets nothing), and only where
--   that flag has no value yet.
-- - `setting` holds app-wide settings, one row per key. Generic on purpose: later settings (the
--   kitchen region, #67) reuse it. Export carries it (#49).
-- - The resolved rows are derived data (0009). They are cleared here, because the new kosher label
--   must be present exactly when derived tags show, and the first start-up builds them again
--   (`resolved_meta.build_version` set to 0, as after 0009).

INSERT INTO flag (key, label) VALUES
  ('meat', 'Meat'),
  ('fish', 'Fish'),
  ('shellfish', 'Shellfish'),
  ('slaughter_byproduct', 'Slaughter by-product'),
  ('animal_derived', 'Animal-derived'),
  ('dairy', 'Dairy'),
  ('egg', 'Egg'),
  ('gluten', 'Gluten'),
  ('peanut', 'Peanut'),
  ('tree_nut', 'Tree nut'),
  ('soy', 'Soy'),
  ('sesame', 'Sesame'),
  ('alcohol', 'Alcohol'),
  ('not_kosher', 'Not kosher'),
  ('not_halal', 'Not halal'),
  ('chametz', 'Chametz'),
  ('kitniyot', 'Kitniyot');

-- Seeded yes values: (ingredient id, its seeded name key, flag). Ids and name keys are 0003's and 0004's.
WITH seed (ingredient_id, name_key, flag) AS (VALUES
  -- Milk and milk products: dairy.
  ('0a74503f-86fa-47f7-8a36-a621bb45d106', 'butter', 'dairy'),
  ('1e322354-efc1-43c6-aff9-a8c6cbcea0fc', 'salted butter', 'dairy'),
  ('738b5f52-cffe-457c-8516-976dec433eac', 'whole milk', 'dairy'),
  ('8ec30b54-e786-4adb-bbdd-de98ec41b826', 'buttermilk', 'dairy'),
  ('e8e075d9-b207-4a01-82bf-67bdd0edde4e', 'heavy cream', 'dairy'),
  ('5e37f7b9-42d1-4e02-8476-78ce1957e289', 'sour cream', 'dairy'),
  ('b8073b7c-4616-45a6-8bf3-09c19f21a706', 'plain yogurt', 'dairy'),
  ('0c5a3c41-f678-4307-abc6-422b00cad81b', 'cream cheese', 'dairy'),
  ('14808dcd-a0f6-43e0-9349-41ae08e73c86', 'mascarpone', 'dairy'),
  ('0839446a-967a-4056-aa32-272f17716630', 'evaporated milk', 'dairy'),
  ('0a014351-c5e7-4e8a-b862-ed9a7b24ec86', 'sweetened condensed milk', 'dairy'),
  -- Eggs: egg.
  ('a3a6b963-6907-4629-95a0-320bde2fd067', 'egg', 'egg'),
  ('e8683088-8ea9-43c2-8126-c70777236012', 'egg white', 'egg'),
  ('2a3ae74a-bfd0-4927-b3a9-64ab6458da4b', 'egg yolk', 'egg'),
  -- Gelatin: a slaughter by-product (its source, and so kosher or halal, is unknown).
  ('e3c330f1-3b13-4155-9d71-6cf8d48ec4f1', 'gelatin powder', 'slaughter_byproduct'),
  -- Honey: animal-derived, with no other animal flag.
  ('95f6315f-46df-43e3-a5cc-3ec667fc2c4e', 'honey', 'animal_derived'),
  -- Wheat and rye flours, and oats (not certified gluten-free): gluten, and one of the five grains.
  ('6739b077-67da-449a-8c97-5a0254029b13', 'all-purpose flour', 'gluten'),
  ('e3710840-4774-4b9f-adc0-640d6e334df5', 'bread flour', 'gluten'),
  ('58a973c5-610b-4b4d-af6f-98bb585ab0a8', 'whole wheat flour', 'gluten'),
  ('71ebd429-28c7-464e-b8bc-46356e0dfd41', 'cake flour', 'gluten'),
  ('32711eeb-2e01-4e51-ada1-df6347d73dd2', 'self-rising flour', 'gluten'),
  ('5dc57c83-4634-488d-a54e-8c8124b04bd3', 'rye flour', 'gluten'),
  ('f3124828-0cbb-42d1-984a-34770143a4c8', 'rolled oats', 'gluten'),
  ('6739b077-67da-449a-8c97-5a0254029b13', 'all-purpose flour', 'chametz'),
  ('e3710840-4774-4b9f-adc0-640d6e334df5', 'bread flour', 'chametz'),
  ('58a973c5-610b-4b4d-af6f-98bb585ab0a8', 'whole wheat flour', 'chametz'),
  ('71ebd429-28c7-464e-b8bc-46356e0dfd41', 'cake flour', 'chametz'),
  ('32711eeb-2e01-4e51-ada1-df6347d73dd2', 'self-rising flour', 'chametz'),
  ('5dc57c83-4634-488d-a54e-8c8124b04bd3', 'rye flour', 'chametz'),
  ('f3124828-0cbb-42d1-984a-34770143a4c8', 'rolled oats', 'chametz'),
  -- Tree nuts.
  ('0d8ac26c-e7b8-4f9b-8b24-21f4ebdb2e61', 'pecans', 'tree_nut'),
  ('fd25fab1-6671-481d-b14c-6d033075afe1', 'walnuts', 'tree_nut'),
  ('f5a5a2ff-41c5-49af-8776-1cbc6937abc7', 'hazelnuts', 'tree_nut'),
  ('08dec10c-aeba-40b6-9f13-3231e7ecd1fa', 'almonds', 'tree_nut'),
  ('bdcf2432-1546-42d9-997d-67d8d28d32be', 'almond flour', 'tree_nut'),
  ('e2635be4-4ee4-4927-93ce-8a77a678fbb3', 'ground almonds', 'tree_nut'),
  -- Peanuts: a peanut, and a legume (kitniyot, as the design doc defines it).
  ('ae03ab8a-339a-4376-bb02-5be0acbd0821', 'peanut butter', 'peanut'),
  ('ae03ab8a-339a-4376-bb02-5be0acbd0821', 'peanut butter', 'kitniyot'),
  -- Corn: kitniyot.
  ('f530a322-7bd0-4051-a45b-de8dcb1c78e8', 'cornstarch', 'kitniyot'),
  ('0249589e-f34f-43be-a88f-b5c52bfeeca7', 'corn syrup', 'kitniyot'),
  -- Vanilla extract is made with alcohol (the design doc's own example).
  ('e7c582ff-bdd2-4e28-b76b-f4d0416701b6', 'vanilla extract', 'alcohol')
),
-- Every animal flag above implies animal_derived (honey already has it).
seeded (ingredient_id, name_key, flag) AS (
  SELECT ingredient_id, name_key, flag FROM seed
  UNION
  SELECT ingredient_id, name_key, 'animal_derived' FROM seed
  WHERE flag IN ('meat', 'fish', 'shellfish', 'slaughter_byproduct', 'dairy', 'egg')
)
INSERT INTO ingredient_flag (ingredient_id, flag, value)
SELECT seeded.ingredient_id, seeded.flag, 'yes'
FROM seeded JOIN ingredient i ON i.id = seeded.ingredient_id AND i.name_key = seeded.name_key
WHERE NOT EXISTS (
  SELECT 1 FROM ingredient_flag f WHERE f.ingredient_id = seeded.ingredient_id AND f.flag = seeded.flag
);

CREATE TABLE setting (
  key   TEXT PRIMARY KEY CHECK (key <> ''),
  value TEXT NOT NULL
) STRICT;
-- On: Kosher for Passover also excludes kitniyot (the Ashkenazi custom). 'off' is the Sephardi custom.
INSERT INTO setting (key, value) VALUES ('kitniyot', 'on');

-- Derived data: cleared, then rebuilt by the first start-up (see the top of this file). Children first:
-- the runner turns foreign keys off while migrating, so ON DELETE CASCADE does not fire here.
DELETE FROM resolved_tag;
DELETE FROM resolved_ingredient;
DELETE FROM resolved_recipe;
UPDATE resolved_meta SET build_version = 0;

-- The meat/dairy/parve label; null exactly when derived tags are hidden.
ALTER TABLE resolved_recipe ADD COLUMN kosher_label TEXT
  CHECK (kosher_label IN ('meat','dairy','parve','meat_and_dairy','unknown'))
  CHECK ((derived_tags_hidden = 1) = (kosher_label IS NULL));

-- Every derived tag of a resolved recipe whose derived tags show; none for one whose are hidden.
-- `optional_only`: the tag is no only because of optional ingredients ("contains optional tree nuts").
CREATE TABLE resolved_derived_tag (
  resolved_id   INTEGER NOT NULL REFERENCES resolved_recipe(id) ON DELETE CASCADE,
  tag           TEXT NOT NULL,
  value         TEXT NOT NULL CHECK (value IN ('yes','no','unknown')),
  optional_only INTEGER NOT NULL CHECK (optional_only IN (0,1)),
  PRIMARY KEY (resolved_id, tag),
  CHECK (optional_only = 0 OR value = 'no')
) STRICT, WITHOUT ROWID;
