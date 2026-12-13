-- More seed catalogue (#81): common baking ingredients 0003 lacks, and the weight of a stick of butter.
--
-- Same rules as 0003. Every number comes from USDA FoodData Central, SR Legacy release (April
-- 2018), https://fdc.nal.usda.gov/, food_portion table, and each row names its FDC ID, description
-- and portion in its `source`. Density = the portion's grams / its US volume (cup 236.588 ml, tbsp
-- 14.7868 ml, tsp 4.92892 ml), rounded to 3 decimals. The density is left NULL (unknown, never
-- guessed: rule 7) where SR Legacy has no volume portion (unsweetened desiccated coconut: 1 oz
-- only), only a nominal one (gelatin's "1 envelope (1 tbsp)" is a label: a real envelope is about
-- 2.25-2.5 tsp, so its density would be ~20 % low; the 7 g envelope weight is kept), or no entry
-- at all (almond flour, mascarpone, instant espresso, almond and mint extract, pandan: seeded by
-- name and category only). No diet/allergen flag rows are seeded.
-- Ingredients 0003 already seeds (cream cheese, sour cream, buttermilk, powdered sugar,
-- cornstarch, cream of tartar, cinnamon, maple syrup, molasses) are not repeated.
--
-- Unlike 0003, this can run on a database the user has been editing since version 3, so every
-- insert yields to what is already there instead of failing the upgrade:
-- - a category or ingredient whose name the user already has (as a name or, for an ingredient,
--   as an alias) is skipped, and the user's entry is kept as it is; so is an ingredient one of
--   whose seeded aliases is taken (a user's own "Walnut" or "Gelatin" means no "Walnuts" or
--   "Gelatin powder");
-- - an ingredient is filed under the seeded category by id, else a category with the same name
--   key (the user's own "Fruit"), else none;
-- - an alias or item weight is added only if its ingredient exists (it was not skipped or
--   deleted) and, for a weight, still has its seeded name (a "Butter" renamed "Ghee" gets no
--   stick weight); the alias is not taken as an alias or an ingredient name, and that size has no
--   weight yet.
-- Ids are fixed, as in 0003; name_key / alias_key are recipeasy.domain.names.name_key of each name
-- (checked by tests/test_seed_catalogue.py).

WITH seed (id, name, name_key) AS (VALUES
  ('6700d5a9-d72e-424d-84a5-ec69f6f863c6', 'Fruit', 'fruit'),
  ('1c58527f-4805-4184-ade3-0b8a00f530e2', 'Gelling agents', 'gelling agents')
)
INSERT INTO ingredient_category (id, name, name_key, parent_id)
SELECT id, name, name_key, NULL FROM seed
WHERE NOT EXISTS (SELECT 1 FROM ingredient_category c WHERE c.id = seed.id OR c.name_key = seed.name_key);

-- The seeded aliases, staged first: an ingredient is skipped when one of them is already taken.
CREATE TEMP TABLE seed_alias (alias_key TEXT PRIMARY KEY, alias TEXT NOT NULL, ingredient_id TEXT NOT NULL);

INSERT INTO temp.seed_alias (alias_key, alias, ingredient_id) VALUES
  ('unflavored gelatin', 'unflavored gelatin', 'e3c330f1-3b13-4155-9d71-6cf8d48ec4f1'),
  ('unflavoured gelatin', 'unflavoured gelatin', 'e3c330f1-3b13-4155-9d71-6cf8d48ec4f1'),
  ('powdered gelatin', 'powdered gelatin', 'e3c330f1-3b13-4155-9d71-6cf8d48ec4f1'),
  ('gelatin', 'gelatin', 'e3c330f1-3b13-4155-9d71-6cf8d48ec4f1'),
  ('condensed milk', 'condensed milk', '0a014351-c5e7-4e8a-b862-ed9a7b24ec86'),
  ('sweetened coconut', 'sweetened coconut', '90a4320a-6d2e-4e52-8043-06c318322373'),
  ('unsweetened coconut', 'unsweetened coconut', 'c9ca73c4-fdd0-49a6-8947-786afb988fc3'),
  ('unsweetened desiccated coconut', 'unsweetened desiccated coconut', 'c9ca73c4-fdd0-49a6-8947-786afb988fc3'),
  ('pecan', 'pecan', '0d8ac26c-e7b8-4f9b-8b24-21f4ebdb2e61'),
  ('walnut', 'walnut', 'fd25fab1-6671-481d-b14c-6d033075afe1'),
  ('hazelnut', 'hazelnut', 'f5a5a2ff-41c5-49af-8776-1cbc6937abc7'),
  ('filberts', 'filberts', 'f5a5a2ff-41c5-49af-8776-1cbc6937abc7'),
  ('almond', 'almond', '08dec10c-aeba-40b6-9f13-3231e7ecd1fa'),
  ('whole almonds', 'whole almonds', '08dec10c-aeba-40b6-9f13-3231e7ecd1fa'),
  ('light corn syrup', 'light corn syrup', '0249589e-f34f-43be-a88f-b5c52bfeeca7'),
  ('instant coffee powder', 'instant coffee powder', '0c0451fc-1570-43e6-b98e-1d8352ac79af'),
  ('instant coffee granules', 'instant coffee granules', '0c0451fc-1570-43e6-b98e-1d8352ac79af'),
  ('espresso powder', 'espresso powder', '98f61d66-3a6f-4719-8ef6-708c47be75d8'),
  ('vegetable shortening', 'vegetable shortening', 'e6181c96-5769-491e-a1aa-226421c18c14'),
  ('nutmeg', 'nutmeg', 'a34594c4-91eb-40e9-8b28-2bf857650d20'),
  ('ginger powder', 'ginger powder', 'f6385767-c07b-44a7-8b2c-ed89aff88586'),
  ('lemon peel', 'lemon peel', '05dfc2ad-05bd-4857-8308-a16d310828f8'),
  ('orange peel', 'orange peel', '8eed518c-c8f3-40e6-bc22-d51cdd96a5f4'),
  ('pandan', 'pandan', 'cba45dfb-afab-4a79-9c1b-c8643846b148'),
  ('screwpine leaves', 'screwpine leaves', 'cba45dfb-afab-4a79-9c1b-c8643846b148');

WITH seed (id, name, name_key, category_id, category_key, density, source) AS (VALUES
  ('842ad9de-23c4-4817-bc9f-87ba41063ce2', 'White chocolate', 'white chocolate', '05c7f3de-0959-4f74-841e-37e01e2878e1', 'chocolate and cocoa', 0.719, 'USDA FoodData Central, SR Legacy FDC ID 167571 (Candies, white chocolate): 1 cup chips = 170 g; 1 US cup = 236.588 ml'),
  ('e3c330f1-3b13-4155-9d71-6cf8d48ec4f1', 'Gelatin powder', 'gelatin powder', '1c58527f-4805-4184-ade3-0b8a00f530e2', 'gelling agents', NULL, NULL),
  ('0839446a-967a-4056-aa32-272f17716630', 'Evaporated milk', 'evaporated milk', 'cbb4a47b-1919-4f85-8aa4-2eaa06cef714', 'milk', 1.065, 'USDA FoodData Central, SR Legacy FDC ID 171276 (Milk, canned, evaporated, with added vitamin D and without added vitamin A): 1 cup = 252 g; 1 US cup = 236.588 ml'),
  ('0a014351-c5e7-4e8a-b862-ed9a7b24ec86', 'Sweetened condensed milk', 'sweetened condensed milk', 'cbb4a47b-1919-4f85-8aa4-2eaa06cef714', 'milk', 1.293, 'USDA FoodData Central, SR Legacy FDC ID 171275 (Milk, canned, condensed, sweetened): 1 cup = 306 g; 1 US cup = 236.588 ml'),
  ('90a4320a-6d2e-4e52-8043-06c318322373', 'Sweetened shredded coconut', 'sweetened shredded coconut', '4ed081f4-7f07-4633-aa9c-5ac10935cd89', 'nuts', 0.393, 'USDA FoodData Central, SR Legacy FDC ID 168586 (Nuts, coconut meat, dried (desiccated), sweetened, shredded): 1 cup, shredded = 93 g; 1 US cup = 236.588 ml'),
  ('c9ca73c4-fdd0-49a6-8947-786afb988fc3', 'Desiccated coconut', 'desiccated coconut', '4ed081f4-7f07-4633-aa9c-5ac10935cd89', 'nuts', NULL, NULL),
  ('d374dee9-3a28-4a8c-832c-1dacc616521e', 'Coconut milk', 'coconut milk', '4ed081f4-7f07-4633-aa9c-5ac10935cd89', 'nuts', 0.955, 'USDA FoodData Central, SR Legacy FDC ID 170173 (Nuts, coconut milk, canned (liquid expressed from grated meat and water)): 1 cup = 226 g; 1 US cup = 236.588 ml'),
  ('0d8ac26c-e7b8-4f9b-8b24-21f4ebdb2e61', 'Pecans', 'pecans', '4ed081f4-7f07-4633-aa9c-5ac10935cd89', 'nuts', 0.461, 'USDA FoodData Central, SR Legacy FDC ID 170182 (Nuts, pecans): 1 cup, chopped = 109 g; 1 US cup = 236.588 ml'),
  ('fd25fab1-6671-481d-b14c-6d033075afe1', 'Walnuts', 'walnuts', '4ed081f4-7f07-4633-aa9c-5ac10935cd89', 'nuts', 0.495, 'USDA FoodData Central, SR Legacy FDC ID 170187 (Nuts, walnuts, english): 1 cup, chopped = 117 g; 1 US cup = 236.588 ml'),
  ('f5a5a2ff-41c5-49af-8776-1cbc6937abc7', 'Hazelnuts', 'hazelnuts', '4ed081f4-7f07-4633-aa9c-5ac10935cd89', 'nuts', 0.486, 'USDA FoodData Central, SR Legacy FDC ID 170581 (Nuts, hazelnuts or filberts): 1 cup, chopped = 115 g; 1 US cup = 236.588 ml'),
  ('08dec10c-aeba-40b6-9f13-3231e7ecd1fa', 'Almonds', 'almonds', '4ed081f4-7f07-4633-aa9c-5ac10935cd89', 'nuts', 0.604, 'USDA FoodData Central, SR Legacy FDC ID 170567 (Nuts, almonds): 1 cup, whole = 143 g; 1 US cup = 236.588 ml'),
  ('bdcf2432-1546-42d9-997d-67d8d28d32be', 'Almond flour', 'almond flour', '4ed081f4-7f07-4633-aa9c-5ac10935cd89', 'nuts', NULL, NULL),
  ('ae03ab8a-339a-4376-bb02-5be0acbd0821', 'Peanut butter', 'peanut butter', '4ed081f4-7f07-4633-aa9c-5ac10935cd89', 'nuts', 1.091, 'USDA FoodData Central, SR Legacy FDC ID 174266 (Peanut butter, smooth style, with salt (Includes foods for USDA''s Food Distribution Program)): 1 cup = 258 g; 1 US cup = 236.588 ml'),
  ('14808dcd-a0f6-43e0-9349-41ae08e73c86', 'Mascarpone', 'mascarpone', '6b9d87eb-465a-4954-8ff3-aa59bc5e2106', 'cheese', NULL, NULL),
  ('0249589e-f34f-43be-a88f-b5c52bfeeca7', 'Corn syrup', 'corn syrup', 'ffef0445-c881-4c02-87a3-36cfda93b6dc', 'sugars and syrups', 1.441, 'USDA FoodData Central, SR Legacy FDC ID 168837 (Syrups, corn, light): 1 cup = 341 g; 1 US cup = 236.588 ml'),
  ('0c0451fc-1570-43e6-b98e-1d8352ac79af', 'Instant coffee', 'instant coffee', '9dfe9a50-d4f0-4d18-bf77-1e38889670ae', 'flavourings', 0.203, 'USDA FoodData Central, SR Legacy FDC ID 171893 (Beverages, coffee, instant, regular, powder): 1 tsp = 1 g; 1 US tsp = 4.92892 ml'),
  ('98f61d66-3a6f-4719-8ef6-708c47be75d8', 'Instant espresso powder', 'instant espresso powder', '9dfe9a50-d4f0-4d18-bf77-1e38889670ae', 'flavourings', NULL, NULL),
  ('e6181c96-5769-491e-a1aa-226421c18c14', 'Shortening', 'shortening', 'a4224b0d-006c-4ba0-bc43-f18a0e53d4ab', 'oils', 0.866, 'USDA FoodData Central, SR Legacy FDC ID 173584 (Shortening, vegetable, household, composite): 1 cup = 205 g; 1 US cup = 236.588 ml'),
  ('7720a34c-6e11-4a3f-8b4e-c21d387ac7aa', 'Vegetable oil', 'vegetable oil', 'a4224b0d-006c-4ba0-bc43-f18a0e53d4ab', 'oils', 0.921, 'USDA FoodData Central, SR Legacy FDC ID 172370 (Oil, vegetable, soybean, refined): 1 cup = 218 g; 1 US cup = 236.588 ml'),
  ('a34594c4-91eb-40e9-8b28-2bf857650d20', 'Ground nutmeg', 'ground nutmeg', 'c6358dec-0468-4a64-bfaf-bd1ed37091ed', 'spices', 0.473, 'USDA FoodData Central, SR Legacy FDC ID 171326 (Spices, nutmeg, ground): 1 tbsp = 7 g; 1 US tbsp = 14.7868 ml'),
  ('f6385767-c07b-44a7-8b2c-ed89aff88586', 'Ground ginger', 'ground ginger', 'c6358dec-0468-4a64-bfaf-bd1ed37091ed', 'spices', 0.352, 'USDA FoodData Central, SR Legacy FDC ID 170926 (Spices, ginger, ground): 1 tbsp = 5.2 g; 1 US tbsp = 14.7868 ml'),
  ('287dc08e-c0e5-42c6-959b-03d2092b38b9', 'Lemon juice', 'lemon juice', '6700d5a9-d72e-424d-84a5-ec69f6f863c6', 'fruit', 1.031, 'USDA FoodData Central, SR Legacy FDC ID 167747 (Lemon juice, raw): 1 cup = 244 g; 1 US cup = 236.588 ml'),
  ('2a842a73-fb41-420a-b40a-e77ee575c6d6', 'Orange juice', 'orange juice', '6700d5a9-d72e-424d-84a5-ec69f6f863c6', 'fruit', 1.048, 'USDA FoodData Central, SR Legacy FDC ID 169098 (Orange juice, raw (Includes foods for USDA''s Food Distribution Program)): 1 cup = 248 g; 1 US cup = 236.588 ml'),
  ('05dfc2ad-05bd-4857-8308-a16d310828f8', 'Lemon zest', 'lemon zest', '6700d5a9-d72e-424d-84a5-ec69f6f863c6', 'fruit', 0.406, 'USDA FoodData Central, SR Legacy FDC ID 167749 (Lemon peel, raw): 1 tbsp = 6 g; 1 US tbsp = 14.7868 ml'),
  ('8eed518c-c8f3-40e6-bc22-d51cdd96a5f4', 'Orange zest', 'orange zest', '6700d5a9-d72e-424d-84a5-ec69f6f863c6', 'fruit', 0.406, 'USDA FoodData Central, SR Legacy FDC ID 169103 (Orange peel, raw): 1 tbsp = 6 g; 1 US tbsp = 14.7868 ml'),
  ('70f99781-f451-4a05-9707-337cdc8a4b13', 'Almond extract', 'almond extract', '9dfe9a50-d4f0-4d18-bf77-1e38889670ae', 'flavourings', NULL, NULL),
  ('75faf705-8690-4b0a-80db-f9e63ece518f', 'Mint extract', 'mint extract', '9dfe9a50-d4f0-4d18-bf77-1e38889670ae', 'flavourings', NULL, NULL),
  ('cba45dfb-afab-4a79-9c1b-c8643846b148', 'Pandan leaves', 'pandan leaves', '9dfe9a50-d4f0-4d18-bf77-1e38889670ae', 'flavourings', NULL, NULL)
)
INSERT INTO ingredient (id, name, name_key, category_id, density_g_per_ml, density_source, default_item_size, leavening)
SELECT
  seed.id, seed.name, seed.name_key,
  coalesce(
    (SELECT c.id FROM ingredient_category c WHERE c.id = seed.category_id),
    (SELECT c.id FROM ingredient_category c WHERE c.name_key = seed.category_key)
  ),
  seed.density, seed.source, NULL, 0
FROM seed
WHERE NOT EXISTS (SELECT 1 FROM ingredient i WHERE i.id = seed.id OR i.name_key = seed.name_key)
  AND NOT EXISTS (SELECT 1 FROM ingredient_alias a WHERE a.alias_key = seed.name_key)
  AND NOT EXISTS (
    SELECT 1 FROM temp.seed_alias sa
    WHERE sa.ingredient_id = seed.id
      AND (sa.alias_key IN (SELECT name_key FROM ingredient) OR sa.alias_key IN (SELECT alias_key FROM ingredient_alias))
  );

INSERT INTO ingredient_alias (alias_key, alias, ingredient_id)
SELECT alias_key, alias, ingredient_id FROM temp.seed_alias seed
WHERE EXISTS (SELECT 1 FROM ingredient i WHERE i.id = seed.ingredient_id)
  AND NOT EXISTS (SELECT 1 FROM ingredient_alias a WHERE a.alias_key = seed.alias_key)
  AND NOT EXISTS (SELECT 1 FROM ingredient i WHERE i.name_key = seed.alias_key);

DROP TABLE temp.seed_alias;

-- A stick of butter is a per-item weight (`each`), not a unit: USDA gives 1 stick = 113 g for both
-- butters. A gelatin envelope is likewise USDA's 1 envelope (1 tbsp) = 7 g, a weight per envelope
-- that holds whatever its volume really is.
WITH seed (ingredient_id, name_key, size, weight_g, source) AS (VALUES
  ('0a74503f-86fa-47f7-8a36-a621bb45d106', 'butter', 'each', 113, 'USDA FoodData Central, SR Legacy FDC ID 173430 (Butter, without salt): 1 stick = 113 g'),
  ('1e322354-efc1-43c6-aff9-a8c6cbcea0fc', 'salted butter', 'each', 113, 'USDA FoodData Central, SR Legacy FDC ID 173410 (Butter, salted): 1 stick = 113 g'),
  ('e3c330f1-3b13-4155-9d71-6cf8d48ec4f1', 'gelatin powder', 'each', 7, 'USDA FoodData Central, SR Legacy FDC ID 169599 (Gelatins, dry powder, unsweetened): 1 envelope (1 tbsp) = 7 g')
)
INSERT INTO ingredient_item_weight (ingredient_id, size, weight_g, source)
SELECT ingredient_id, size, weight_g, source FROM seed
WHERE EXISTS (SELECT 1 FROM ingredient i WHERE i.id = seed.ingredient_id AND i.name_key = seed.name_key)
  AND NOT EXISTS (SELECT 1 FROM ingredient_item_weight w WHERE w.ingredient_id = seed.ingredient_id AND w.size = seed.size);
