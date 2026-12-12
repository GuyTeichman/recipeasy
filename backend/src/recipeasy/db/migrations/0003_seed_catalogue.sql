-- Seed catalogue (#16): common baking ingredients, their categories, densities and item weights.
--
-- Generic public data: every number comes from USDA FoodData Central, SR Legacy release (April
-- 2018), https://fdc.nal.usda.gov/, food_portion table, and each row names its FDC ID and portion
-- in its `source`. Density = the portion's grams / its US volume (cup 236.588 ml, tbsp 14.7868 ml,
-- tsp 4.92892 ml), rounded to 3 decimals. A value USDA does not give is left NULL / without a row:
-- unknown, never guessed (rule 7). No diet/allergen flag rows are seeded: the flag list awaits #11,
-- so every flag reads unknown.
--
-- Ids are fixed so a seeded ingredient is the same entry on every install (import matches by id,
-- then by name key). This runs once, like every migration: later edits and deletions are the
-- user's and are never re-seeded. name_key / alias_key are what recipeasy.domain.names.name_key
-- gives for each name (checked by tests/test_seed_catalogue.py).

INSERT INTO ingredient_category (id, name, name_key, parent_id) VALUES
  ('e27c0ba9-0783-4ebc-808e-95c27b036452', 'Flours and starches', 'flours and starches', NULL),
  ('dd82f771-0ecd-4d24-99e6-7f7f89ad32d0', 'Grains', 'grains', NULL),
  ('ffef0445-c881-4c02-87a3-36cfda93b6dc', 'Sugars and syrups', 'sugars and syrups', NULL),
  ('4d658411-b410-4b8d-996f-de84230f59af', 'Dairy', 'dairy', NULL),
  ('cd7fed4c-9fcb-4143-9cc9-d51a80d5cae3', 'Butter', 'butter', '4d658411-b410-4b8d-996f-de84230f59af'),
  ('cbb4a47b-1919-4f85-8aa4-2eaa06cef714', 'Milk', 'milk', '4d658411-b410-4b8d-996f-de84230f59af'),
  ('d86e868b-48c8-4ca0-a8b9-86ccd31929ef', 'Cream', 'cream', '4d658411-b410-4b8d-996f-de84230f59af'),
  ('6b9d87eb-465a-4954-8ff3-aa59bc5e2106', 'Cheese', 'cheese', '4d658411-b410-4b8d-996f-de84230f59af'),
  ('4adbe0c3-8749-4ef1-97d1-bc84f8cde474', 'Eggs', 'eggs', NULL),
  ('20485708-f76b-4793-b829-289fe6972b76', 'Leavening agents', 'leavening agents', NULL),
  ('a4224b0d-006c-4ba0-bc43-f18a0e53d4ab', 'Oils', 'oils', NULL),
  ('27c9bcee-dbdb-4e24-9943-3cddb458e9bc', 'Seasonings', 'seasonings', NULL),
  ('c6358dec-0468-4a64-bfaf-bd1ed37091ed', 'Spices', 'spices', '27c9bcee-dbdb-4e24-9943-3cddb458e9bc'),
  ('05c7f3de-0959-4f74-841e-37e01e2878e1', 'Chocolate and cocoa', 'chocolate and cocoa', NULL),
  ('4ed081f4-7f07-4633-aa9c-5ac10935cd89', 'Nuts', 'nuts', NULL),
  ('9dfe9a50-d4f0-4d18-bf77-1e38889670ae', 'Flavourings', 'flavourings', NULL);

INSERT INTO ingredient (id, name, name_key, category_id, density_g_per_ml, density_source, default_item_size, leavening) VALUES
  ('6739b077-67da-449a-8c97-5a0254029b13', 'All-purpose flour', 'all-purpose flour', 'e27c0ba9-0783-4ebc-808e-95c27b036452', 0.528, 'USDA FoodData Central, SR Legacy FDC ID 168936 (Wheat flour, white, all-purpose, enriched, unbleached): 1 cup = 125 g; 1 US cup = 236.588 ml', NULL, 0),
  ('e3710840-4774-4b9f-adc0-640d6e334df5', 'Bread flour', 'bread flour', 'e27c0ba9-0783-4ebc-808e-95c27b036452', 0.579, 'USDA FoodData Central, SR Legacy FDC ID 168896 (Wheat flour, white, bread, enriched): 1 cup = 137 g; 1 US cup = 236.588 ml', NULL, 0),
  ('58a973c5-610b-4b4d-af6f-98bb585ab0a8', 'Whole wheat flour', 'whole wheat flour', 'e27c0ba9-0783-4ebc-808e-95c27b036452', 0.507, 'USDA FoodData Central, SR Legacy FDC ID 168893 (Wheat flour, whole-grain (Includes foods for USDA''s Food Distribution Program)): 1 cup = 120 g; 1 US cup = 236.588 ml', NULL, 0),
  ('71ebd429-28c7-464e-b8bc-46356e0dfd41', 'Cake flour', 'cake flour', 'e27c0ba9-0783-4ebc-808e-95c27b036452', 0.579, 'USDA FoodData Central, SR Legacy FDC ID 169723 (Wheat flour, white, cake, enriched): 1 cup unsifted, dipped = 137 g; 1 US cup = 236.588 ml', NULL, 0),
  ('32711eeb-2e01-4e51-ada1-df6347d73dd2', 'Self-rising flour', 'self-rising flour', 'e27c0ba9-0783-4ebc-808e-95c27b036452', 0.528, 'USDA FoodData Central, SR Legacy FDC ID 168895 (Wheat flour, white, all-purpose, self-rising, enriched): 1 cup = 125 g; 1 US cup = 236.588 ml', NULL, 0),
  ('5dc57c83-4634-488d-a54e-8c8124b04bd3', 'Rye flour', 'rye flour', 'e27c0ba9-0783-4ebc-808e-95c27b036452', 0.431, 'USDA FoodData Central, SR Legacy FDC ID 168886 (Rye flour, medium): 1 cup = 102 g; 1 US cup = 236.588 ml', NULL, 0),
  ('f530a322-7bd0-4051-a45b-de8dcb1c78e8', 'Cornstarch', 'cornstarch', 'e27c0ba9-0783-4ebc-808e-95c27b036452', 0.541, 'USDA FoodData Central, SR Legacy FDC ID 169698 (Cornstarch): 1 cup = 128 g; 1 US cup = 236.588 ml', NULL, 0),
  ('f3124828-0cbb-42d1-984a-34770143a4c8', 'Rolled oats', 'rolled oats', 'dd82f771-0ecd-4d24-99e6-7f7f89ad32d0', 0.342, 'USDA FoodData Central, SR Legacy FDC ID 173904 (Cereals, oats, regular and quick, not fortified, dry): 1 cup = 81 g; 1 US cup = 236.588 ml', NULL, 0),
  ('62172916-e38a-4e56-a9a8-ed8184544131', 'Granulated sugar', 'granulated sugar', 'ffef0445-c881-4c02-87a3-36cfda93b6dc', 0.845, 'USDA FoodData Central, SR Legacy FDC ID 169655 (Sugars, granulated): 1 cup = 200 g; 1 US cup = 236.588 ml', NULL, 0),
  ('ee789098-6866-4292-893e-840cdfbfca93', 'Brown sugar', 'brown sugar', 'ffef0445-c881-4c02-87a3-36cfda93b6dc', 0.930, 'USDA FoodData Central, SR Legacy FDC ID 168833 (Sugars, brown): 1 cup packed = 220 g; 1 US cup = 236.588 ml', NULL, 0),
  ('95d2f158-ed4b-4a73-83b3-ff8732aee3b7', 'Powdered sugar', 'powdered sugar', 'ffef0445-c881-4c02-87a3-36cfda93b6dc', 0.507, 'USDA FoodData Central, SR Legacy FDC ID 169656 (Sugars, powdered): 1 cup unsifted = 120 g; 1 US cup = 236.588 ml', NULL, 0),
  ('95f6315f-46df-43e3-a5cc-3ec667fc2c4e', 'Honey', 'honey', 'ffef0445-c881-4c02-87a3-36cfda93b6dc', 1.433, 'USDA FoodData Central, SR Legacy FDC ID 169640 (Honey): 1 cup = 339 g; 1 US cup = 236.588 ml', NULL, 0),
  ('505a1122-cc2d-4073-9ae8-532eee2a8dbe', 'Maple syrup', 'maple syrup', 'ffef0445-c881-4c02-87a3-36cfda93b6dc', 1.331, 'USDA FoodData Central, SR Legacy FDC ID 169661 (Syrups, maple): 1 cup = 315 g; 1 US cup = 236.588 ml', NULL, 0),
  ('4e9b180c-570f-4b0c-9567-e67c30bbeac9', 'Molasses', 'molasses', 'ffef0445-c881-4c02-87a3-36cfda93b6dc', 1.424, 'USDA FoodData Central, SR Legacy FDC ID 168820 (Molasses): 1 cup = 337 g; 1 US cup = 236.588 ml', NULL, 0),
  ('0a74503f-86fa-47f7-8a36-a621bb45d106', 'Butter', 'butter', 'cd7fed4c-9fcb-4143-9cc9-d51a80d5cae3', 0.959, 'USDA FoodData Central, SR Legacy FDC ID 173430 (Butter, without salt): 1 cup = 227 g; 1 US cup = 236.588 ml', NULL, 0),
  ('1e322354-efc1-43c6-aff9-a8c6cbcea0fc', 'Salted butter', 'salted butter', 'cd7fed4c-9fcb-4143-9cc9-d51a80d5cae3', 0.959, 'USDA FoodData Central, SR Legacy FDC ID 173410 (Butter, salted): 1 cup = 227 g; 1 US cup = 236.588 ml', NULL, 0),
  ('738b5f52-cffe-457c-8516-976dec433eac', 'Whole milk', 'whole milk', 'cbb4a47b-1919-4f85-8aa4-2eaa06cef714', 1.031, 'USDA FoodData Central, SR Legacy FDC ID 171265 (Milk, whole, 3.25% milkfat, with added vitamin D): 1 cup = 244 g; 1 US cup = 236.588 ml', NULL, 0),
  ('8ec30b54-e786-4adb-bbdd-de98ec41b826', 'Buttermilk', 'buttermilk', 'cbb4a47b-1919-4f85-8aa4-2eaa06cef714', 1.036, 'USDA FoodData Central, SR Legacy FDC ID 170874 (Milk, buttermilk, fluid, cultured, lowfat): 1 cup = 245 g; 1 US cup = 236.588 ml', NULL, 0),
  ('e8e075d9-b207-4a01-82bf-67bdd0edde4e', 'Heavy cream', 'heavy cream', 'd86e868b-48c8-4ca0-a8b9-86ccd31929ef', 1.006, 'USDA FoodData Central, SR Legacy FDC ID 170859 (Cream, fluid, heavy whipping): 1 cup, fluid = 238 g; 1 US cup = 236.588 ml', NULL, 0),
  ('5e37f7b9-42d1-4e02-8476-78ce1957e289', 'Sour cream', 'sour cream', 'd86e868b-48c8-4ca0-a8b9-86ccd31929ef', 0.972, 'USDA FoodData Central, SR Legacy FDC ID 171257 (Cream, sour, cultured): 1 cup = 230 g; 1 US cup = 236.588 ml', NULL, 0),
  ('b8073b7c-4616-45a6-8bf3-09c19f21a706', 'Plain yogurt', 'plain yogurt', 'cbb4a47b-1919-4f85-8aa4-2eaa06cef714', 1.036, 'USDA FoodData Central, SR Legacy FDC ID 171284 (Yogurt, plain, whole milk): 1 cup (8 fl oz) = 245 g; 1 US cup = 236.588 ml', NULL, 0),
  ('0c5a3c41-f678-4307-abc6-422b00cad81b', 'Cream cheese', 'cream cheese', '6b9d87eb-465a-4954-8ff3-aa59bc5e2106', 0.981, 'USDA FoodData Central, SR Legacy FDC ID 173418 (Cheese, cream): 1 cup = 232 g; 1 US cup = 236.588 ml', NULL, 0),
  ('a3a6b963-6907-4629-95a0-320bde2fd067', 'Egg', 'egg', '4adbe0c3-8749-4ef1-97d1-bc84f8cde474', 1.027, 'USDA FoodData Central, SR Legacy FDC ID 171287 (Egg, whole, raw, fresh): 1 cup (4.86 large eggs) = 243 g; 1 US cup = 236.588 ml', 'l', 0),
  ('e8683088-8ea9-43c2-8126-c70777236012', 'Egg white', 'egg white', '4adbe0c3-8749-4ef1-97d1-bc84f8cde474', 1.027, 'USDA FoodData Central, SR Legacy FDC ID 172183 (Egg, white, raw, fresh): 1 cup = 243 g; 1 US cup = 236.588 ml', 'l', 0),
  ('2a3ae74a-bfd0-4927-b3a9-64ab6458da4b', 'Egg yolk', 'egg yolk', '4adbe0c3-8749-4ef1-97d1-bc84f8cde474', 1.027, 'USDA FoodData Central, SR Legacy FDC ID 172184 (Egg, yolk, raw, fresh): 1 cup = 243 g; 1 US cup = 236.588 ml', 'l', 0),
  ('33b406e9-619c-4cfd-8344-1da1fdb8a231', 'Baking soda', 'baking soda', '20485708-f76b-4793-b829-289fe6972b76', 0.933, 'USDA FoodData Central, SR Legacy FDC ID 175040 (Leavening agents, baking soda): 1 tsp = 4.6 g; 1 US tsp = 4.92892 ml', NULL, 1),
  ('7d0b4883-eb0e-46f9-b29c-65b6dd10fd4b', 'Baking powder', 'baking powder', '20485708-f76b-4793-b829-289fe6972b76', 0.933, 'USDA FoodData Central, SR Legacy FDC ID 172804 (Leavening agents, baking powder, double-acting, straight phosphate): 1 tsp = 4.6 g; 1 US tsp = 4.92892 ml', NULL, 1),
  ('5050b32b-81b3-4a50-bb3b-e4fae162369b', 'Active dry yeast', 'active dry yeast', '20485708-f76b-4793-b829-289fe6972b76', 0.812, 'USDA FoodData Central, SR Legacy FDC ID 175043 (Leavening agents, yeast, baker''s, active dry): 1 tbsp = 12 g; 1 US tbsp = 14.7868 ml', NULL, 1),
  ('841275e6-54a1-47a4-aa2f-06e3a00307f6', 'Cream of tartar', 'cream of tartar', '20485708-f76b-4793-b829-289fe6972b76', 0.609, 'USDA FoodData Central, SR Legacy FDC ID 175041 (Leavening agents, cream of tartar): 1 tsp = 3 g; 1 US tsp = 4.92892 ml', NULL, 0),
  ('82e92aad-5d03-4282-938e-8d913626d743', 'Canola oil', 'canola oil', 'a4224b0d-006c-4ba0-bc43-f18a0e53d4ab', 0.921, 'USDA FoodData Central, SR Legacy FDC ID 172336 (Oil, canola): 1 cup = 218 g; 1 US cup = 236.588 ml', NULL, 0),
  ('8fd7c384-8f5c-4aef-939c-f0816e0c8739', 'Sunflower oil', 'sunflower oil', 'a4224b0d-006c-4ba0-bc43-f18a0e53d4ab', 0.921, 'USDA FoodData Central, SR Legacy FDC ID 171025 (Oil, sunflower, linoleic, (approx. 65%)): 1 cup = 218 g; 1 US cup = 236.588 ml', NULL, 0),
  ('9eb7e969-5f59-48f6-a2cb-204a37176f39', 'Olive oil', 'olive oil', 'a4224b0d-006c-4ba0-bc43-f18a0e53d4ab', 0.913, 'USDA FoodData Central, SR Legacy FDC ID 171413 (Oil, olive, salad or cooking): 1 cup = 216 g; 1 US cup = 236.588 ml', NULL, 0),
  ('be21422c-776d-4669-9c6b-7eebef36f62b', 'Salt', 'salt', '27c9bcee-dbdb-4e24-9943-3cddb458e9bc', 1.234, 'USDA FoodData Central, SR Legacy FDC ID 173468 (Salt, table): 1 cup = 292 g; 1 US cup = 236.588 ml', NULL, 0),
  ('97d26b29-0f93-4191-a161-47cbb8c78e65', 'Ground cinnamon', 'ground cinnamon', 'c6358dec-0468-4a64-bfaf-bd1ed37091ed', 0.527, 'USDA FoodData Central, SR Legacy FDC ID 171320 (Spices, cinnamon, ground): 1 tbsp = 7.8 g; 1 US tbsp = 14.7868 ml', NULL, 0),
  ('3658df1c-294a-4954-a574-a00dcc23c717', 'Cocoa powder', 'cocoa powder', '05c7f3de-0959-4f74-841e-37e01e2878e1', 0.364, 'USDA FoodData Central, SR Legacy FDC ID 169593 (Cocoa, dry powder, unsweetened): 1 cup = 86 g; 1 US cup = 236.588 ml', NULL, 0),
  ('8cc60d06-7b86-49c3-a76c-fb9ab1f95107', 'Dark chocolate', 'dark chocolate', '05c7f3de-0959-4f74-841e-37e01e2878e1', NULL, NULL, NULL, 0),
  ('e2635be4-4ee4-4927-93ce-8a77a678fbb3', 'Ground almonds', 'ground almonds', '4ed081f4-7f07-4633-aa9c-5ac10935cd89', 0.402, 'USDA FoodData Central, SR Legacy FDC ID 170567 (Nuts, almonds): 1 cup, ground = 95 g; 1 US cup = 236.588 ml', NULL, 0),
  ('e7c582ff-bdd2-4e28-b76b-f4d0416701b6', 'Vanilla extract', 'vanilla extract', '9dfe9a50-d4f0-4d18-bf77-1e38889670ae', 0.879, 'USDA FoodData Central, SR Legacy FDC ID 173471 (Vanilla extract): 1 cup = 208 g; 1 US cup = 236.588 ml', NULL, 0),
  ('68240a52-bc2b-42e9-83c8-fc5e202c614a', 'Water', 'water', NULL, 1.000, 'USDA FoodData Central, SR Legacy FDC ID 173647 (Beverages, water, tap, drinking): 1 liter = 1000 g', NULL, 0);

INSERT INTO ingredient_alias (alias_key, alias, ingredient_id) VALUES
  ('plain flour', 'plain flour', '6739b077-67da-449a-8c97-5a0254029b13'),
  ('ap flour', 'AP flour', '6739b077-67da-449a-8c97-5a0254029b13'),
  ('strong white flour', 'strong white flour', 'e3710840-4774-4b9f-adc0-640d6e334df5'),
  ('wholemeal flour', 'wholemeal flour', '58a973c5-610b-4b4d-af6f-98bb585ab0a8'),
  ('self-raising flour', 'self-raising flour', '32711eeb-2e01-4e51-ada1-df6347d73dd2'),
  ('medium rye flour', 'medium rye flour', '5dc57c83-4634-488d-a54e-8c8124b04bd3'),
  ('cornflour', 'cornflour', 'f530a322-7bd0-4051-a45b-de8dcb1c78e8'),
  ('corn starch', 'corn starch', 'f530a322-7bd0-4051-a45b-de8dcb1c78e8'),
  ('oats', 'oats', 'f3124828-0cbb-42d1-984a-34770143a4c8'),
  ('old-fashioned oats', 'old-fashioned oats', 'f3124828-0cbb-42d1-984a-34770143a4c8'),
  ('sugar', 'sugar', '62172916-e38a-4e56-a9a8-ed8184544131'),
  ('white sugar', 'white sugar', '62172916-e38a-4e56-a9a8-ed8184544131'),
  ('icing sugar', 'icing sugar', '95d2f158-ed4b-4a73-83b3-ff8732aee3b7'),
  ('confectioners'' sugar', 'confectioners'' sugar', '95d2f158-ed4b-4a73-83b3-ff8732aee3b7'),
  ('unsalted butter', 'unsalted butter', '0a74503f-86fa-47f7-8a36-a621bb45d106'),
  ('milk', 'milk', '738b5f52-cffe-457c-8516-976dec433eac'),
  ('full-fat milk', 'full-fat milk', '738b5f52-cffe-457c-8516-976dec433eac'),
  ('heavy whipping cream', 'heavy whipping cream', 'e8e075d9-b207-4a01-82bf-67bdd0edde4e'),
  ('whipping cream', 'whipping cream', 'e8e075d9-b207-4a01-82bf-67bdd0edde4e'),
  ('yogurt', 'yogurt', 'b8073b7c-4616-45a6-8bf3-09c19f21a706'),
  ('natural yogurt', 'natural yogurt', 'b8073b7c-4616-45a6-8bf3-09c19f21a706'),
  ('whole egg', 'whole egg', 'a3a6b963-6907-4629-95a0-320bde2fd067'),
  ('bicarbonate of soda', 'bicarbonate of soda', '33b406e9-619c-4cfd-8344-1da1fdb8a231'),
  ('sodium bicarbonate', 'sodium bicarbonate', '33b406e9-619c-4cfd-8344-1da1fdb8a231'),
  ('dry yeast', 'dry yeast', '5050b32b-81b3-4a50-bb3b-e4fae162369b'),
  ('rapeseed oil', 'rapeseed oil', '82e92aad-5d03-4282-938e-8d913626d743'),
  ('table salt', 'table salt', 'be21422c-776d-4669-9c6b-7eebef36f62b'),
  ('cinnamon', 'cinnamon', '97d26b29-0f93-4191-a161-47cbb8c78e65'),
  ('cocoa', 'cocoa', '3658df1c-294a-4954-a574-a00dcc23c717'),
  ('unsweetened cocoa', 'unsweetened cocoa', '3658df1c-294a-4954-a574-a00dcc23c717'),
  ('almond meal', 'almond meal', 'e2635be4-4ee4-4927-93ce-8a77a678fbb3'),
  ('vanilla', 'vanilla', 'e7c582ff-bdd2-4e28-b76b-f4d0416701b6');

-- Egg sizes follow ONE convention for every size: the US one (USDA grades S/M/L/XL by minimum
-- weight per dozen, in shell). USDA publishes a measured edible-portion weight (out of shell) for
-- each of these sizes, which EU sizing (in-shell weight bands, S < 53 g ... XL >= 73 g) does not,
-- so it is the only convention with a citable per-size edible weight. Egg weights per size depend
-- on the region the recipe comes from; that is a known gap, tracked in #67.
-- Egg white and yolk: USDA gives a large egg only; other sizes stay unknown (no row).
-- Egg's default size is large, the size US recipes assume when none is named. Egg white and yolk
-- default to large too: it is their only weight, so an unsized "4 egg whites" still converts.
INSERT INTO ingredient_item_weight (ingredient_id, size, weight_g, source) VALUES
  ('a3a6b963-6907-4629-95a0-320bde2fd067', 's', 38, 'USDA FoodData Central, SR Legacy FDC ID 171287 (Egg, whole, raw, fresh): 1 small = 38 g'),
  ('a3a6b963-6907-4629-95a0-320bde2fd067', 'm', 44, 'USDA FoodData Central, SR Legacy FDC ID 171287 (Egg, whole, raw, fresh): 1 medium = 44 g'),
  ('a3a6b963-6907-4629-95a0-320bde2fd067', 'l', 50, 'USDA FoodData Central, SR Legacy FDC ID 171287 (Egg, whole, raw, fresh): 1 large = 50 g'),
  ('a3a6b963-6907-4629-95a0-320bde2fd067', 'xl', 56, 'USDA FoodData Central, SR Legacy FDC ID 171287 (Egg, whole, raw, fresh): 1 extra large = 56 g'),
  ('e8683088-8ea9-43c2-8126-c70777236012', 'l', 33, 'USDA FoodData Central, SR Legacy FDC ID 172183 (Egg, white, raw, fresh): 1 large = 33 g'),
  ('2a3ae74a-bfd0-4927-b3a9-64ab6458da4b', 'l', 17, 'USDA FoodData Central, SR Legacy FDC ID 172184 (Egg, yolk, raw, fresh): 1 large = 17 g');
