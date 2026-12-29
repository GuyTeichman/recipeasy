-- "Depends" (#234): a flag recorded no only with a suitable product. Milk in dark chocolate: a suitable brand has none,
-- others do. Every tag and the kosher label read it exactly as no, so no tag value, no search result and no stored
-- meaning of yes or no changes; a recipe's yes tags name the ingredient, for the cook to check the brand.
--
-- 1. `ingredient_flag` may hold 'depends'. SQLite cannot alter a CHECK, so the table is rebuilt, as 0013 rebuilt
--    `ingredient_item_weight`. Every row is copied as it is; no table references this one.
-- 2. `resolved_derived_tag_check`: for each yes tag of a resolved recipe (and its kosher label), the ingredients it
--    holds for only with a suitable product. Derived, like `resolved_derived_tag`: rebuilt, never exported.
-- 3. The curated catalogue's no values that only some products have become 'depends': the plan's first tier on #234
--    with white vinegar and the stocks, as the author approved (`curated_catalogue.py`). Like 0011 and 0026, only on
--    an entry still under its seeded id and name key: one the cook renamed gets nothing. Only a no changes: a yes the
--    cook recorded stays, and an unknown stays unknown. A no the cook confirmed by hand reads the same as 0026's, so
--    it gets the reminder too (approved): its tags are unchanged, and the cook can set it back to No.
--    The import's seed catch-up repeats this step for an older export (`curated_seed.mark_depends`).
-- 4. Derived tags are rebuilt by the first start-up.

CREATE TABLE ingredient_flag_new (           -- no row = unknown
  ingredient_id TEXT NOT NULL REFERENCES ingredient(id) ON DELETE CASCADE,
  flag          TEXT NOT NULL REFERENCES flag(key),
  value         TEXT NOT NULL CHECK (value IN ('yes','no','depends')),  -- depends: no with a suitable product
  PRIMARY KEY (ingredient_id, flag)
) STRICT, WITHOUT ROWID;

INSERT INTO ingredient_flag_new (ingredient_id, flag, value)
SELECT ingredient_id, flag, value FROM ingredient_flag;

DROP TABLE ingredient_flag;

ALTER TABLE ingredient_flag_new RENAME TO ingredient_flag;

-- `tag` is a derived tag's key, or 'kosher_label'. `flags` are the ingredient's depends flags that would change it (a
-- JSON array of flag keys). `position` keeps the order of first use.
CREATE TABLE resolved_derived_tag_check (
  resolved_id   INTEGER NOT NULL REFERENCES resolved_recipe(id) ON DELETE CASCADE,
  tag           TEXT NOT NULL,
  ingredient_id TEXT NOT NULL REFERENCES ingredient(id) ON DELETE CASCADE,
  position      INTEGER NOT NULL CHECK (position >= 0),
  flags         TEXT NOT NULL CHECK (json_valid(flags) AND json_type(flags) = 'array' AND json_array_length(flags) > 0),
  PRIMARY KEY (resolved_id, tag, ingredient_id)
) STRICT, WITHOUT ROWID;
CREATE INDEX resolved_derived_tag_check_ingredient ON resolved_derived_tag_check(ingredient_id);

CREATE TEMP TABLE seed_depends (
  ingredient_id TEXT NOT NULL,
  name_key      TEXT NOT NULL,
  flag          TEXT NOT NULL,
  PRIMARY KEY (ingredient_id, flag)
);
INSERT INTO temp.seed_depends (ingredient_id, name_key, flag) VALUES
  ('7d0b4883-eb0e-46f9-b29c-65b6dd10fd4b', 'baking powder', 'kitniyot'),             -- cornstarch
  ('95d2f158-ed4b-4a73-83b3-ff8732aee3b7', 'powdered sugar', 'kitniyot'),            -- cornstarch
  ('4bf08ae6-2455-4403-8a85-74c222f66a47', 'cheddar', 'slaughter_byproduct'),        -- animal rennet
  ('7951492b-f873-472a-853c-3271a91b6090', 'mozzarella', 'slaughter_byproduct'),
  ('be2e6629-e457-45b5-98e3-4c86625206e7', 'feta', 'slaughter_byproduct'),
  ('62dce32f-d1c4-47a5-9833-e0881990015b', 'margarine', 'animal_derived'),           -- whey, buttermilk
  ('62dce32f-d1c4-47a5-9833-e0881990015b', 'margarine', 'dairy'),
  ('8cc60d06-7b86-49c3-a76c-fb9ab1f95107', 'dark chocolate', 'animal_derived'),      -- milk solids, soy lecithin
  ('8cc60d06-7b86-49c3-a76c-fb9ab1f95107', 'dark chocolate', 'dairy'),
  ('8cc60d06-7b86-49c3-a76c-fb9ab1f95107', 'dark chocolate', 'soy'),
  ('8cc60d06-7b86-49c3-a76c-fb9ab1f95107', 'dark chocolate', 'kitniyot'),
  ('ac6bb96c-0eb5-4c6c-b0ad-1a209e77e0e5', 'chocolate chips', 'animal_derived'),
  ('ac6bb96c-0eb5-4c6c-b0ad-1a209e77e0e5', 'chocolate chips', 'dairy'),
  ('ac6bb96c-0eb5-4c6c-b0ad-1a209e77e0e5', 'chocolate chips', 'soy'),
  ('ac6bb96c-0eb5-4c6c-b0ad-1a209e77e0e5', 'chocolate chips', 'kitniyot'),
  ('249e8996-949b-4417-a8ae-d9bdb8e8957e', 'chicken stock', 'gluten'),               -- wheat, soy, maltodextrin
  ('249e8996-949b-4417-a8ae-d9bdb8e8957e', 'chicken stock', 'soy'),
  ('249e8996-949b-4417-a8ae-d9bdb8e8957e', 'chicken stock', 'chametz'),
  ('249e8996-949b-4417-a8ae-d9bdb8e8957e', 'chicken stock', 'kitniyot'),
  ('caf83f7f-4732-4f68-8637-4f2236e4585a', 'tamari', 'gluten'),                      -- often without wheat
  ('caf83f7f-4732-4f68-8637-4f2236e4585a', 'tamari', 'chametz'),
  ('0f0faac7-9060-481f-819b-e9a8f0c982b1', 'white vinegar', 'chametz'),              -- grain-distilled
  ('55d79bea-6470-43b7-ac90-cd664826adc1', 'vegetable stock', 'animal_derived'),     -- as chicken stock, and milk
  ('55d79bea-6470-43b7-ac90-cd664826adc1', 'vegetable stock', 'dairy'),
  ('55d79bea-6470-43b7-ac90-cd664826adc1', 'vegetable stock', 'gluten'),
  ('55d79bea-6470-43b7-ac90-cd664826adc1', 'vegetable stock', 'soy'),
  ('55d79bea-6470-43b7-ac90-cd664826adc1', 'vegetable stock', 'chametz'),
  ('55d79bea-6470-43b7-ac90-cd664826adc1', 'vegetable stock', 'kitniyot'),
  ('88b13c9d-f747-4f10-b2af-096dccad4898', 'red wine', 'slaughter_byproduct'),       -- fining: isinglass, gelatin,
  ('88b13c9d-f747-4f10-b2af-096dccad4898', 'red wine', 'animal_derived'),            -- egg white, casein
  ('88b13c9d-f747-4f10-b2af-096dccad4898', 'red wine', 'dairy'),
  ('88b13c9d-f747-4f10-b2af-096dccad4898', 'red wine', 'egg'),
  ('dd61c41d-31a2-4f50-b0c2-a97605b848ec', 'white wine', 'slaughter_byproduct'),
  ('dd61c41d-31a2-4f50-b0c2-a97605b848ec', 'white wine', 'animal_derived'),
  ('dd61c41d-31a2-4f50-b0c2-a97605b848ec', 'white wine', 'dairy'),
  ('dd61c41d-31a2-4f50-b0c2-a97605b848ec', 'white wine', 'egg'),
  ('937cb447-435a-48e2-a38c-90743c201606', 'beer', 'slaughter_byproduct'),           -- isinglass
  ('937cb447-435a-48e2-a38c-90743c201606', 'beer', 'animal_derived');

UPDATE ingredient_flag SET value = 'depends'
WHERE value = 'no'
  AND EXISTS (
    SELECT 1 FROM temp.seed_depends s JOIN ingredient i ON i.id = s.ingredient_id AND i.name_key = s.name_key
    WHERE s.ingredient_id = ingredient_flag.ingredient_id AND s.flag = ingredient_flag.flag);

DROP TABLE temp.seed_depends;

UPDATE resolved_meta SET build_version = 0;
