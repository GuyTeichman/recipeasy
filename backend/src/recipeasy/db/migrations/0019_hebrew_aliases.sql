-- Hebrew names for common baking ingredients (#181), so a Hebrew recipe's lines match the catalogue on import, and
-- the two ingredients Hebrew baking recipes call for that the catalogue lacks: potato starch (קמח תפו"א) and date
-- syrup (סילאן).
--
-- Neither new ingredient has a density: no source this catalogue cites (USDA FoodData Central, SR Legacy) gives a
-- volume portion for either, so it is left unknown, never guessed (rule 7), as 0004 did for almond flour. No
-- diet/allergen flag rows are seeded, so their tags read unknown. Both are weighed (the default): potato starch is
-- a powder, date syrup a sticky liquid like honey.
--
-- Same rules as 0004, since this runs on a database the user has been editing: an ingredient whose name the user
-- already has (as a name or an alias), or one of whose seeded aliases is taken, is skipped and the user's entry
-- kept; an ingredient is filed under the seeded category by id, else one with the same name key, else none; an
-- alias is added only if its ingredient exists and the alias is not taken as an alias, an ingredient name or a
-- stored plural. The import's seed catch-up (`library_import.HEBREW_SEED_0019`) re-applies the same rows by the
-- same rules to an export from before this migration. Ids are fixed; name_key / alias_key are
-- recipeasy.domain.names.name_key of each name (checked by tests/test_hebrew_seed.py).

CREATE TEMP TABLE seed_alias (alias_key TEXT PRIMARY KEY, alias TEXT NOT NULL, ingredient_id TEXT NOT NULL);

INSERT INTO temp.seed_alias (alias_key, alias, ingredient_id) VALUES
  ('ביצה', 'ביצה', 'a3a6b963-6907-4629-95a0-320bde2fd067'),
  ('ביצים', 'ביצים', 'a3a6b963-6907-4629-95a0-320bde2fd067'),
  ('חלבון', 'חלבון', 'e8683088-8ea9-43c2-8126-c70777236012'),
  ('חלבונים', 'חלבונים', 'e8683088-8ea9-43c2-8126-c70777236012'),
  ('חלמון', 'חלמון', '2a3ae74a-bfd0-4927-b3a9-64ab6458da4b'),
  ('חלמונים', 'חלמונים', '2a3ae74a-bfd0-4927-b3a9-64ab6458da4b'),
  ('סוכר', 'סוכר', '62172916-e38a-4e56-a9a8-ed8184544131'),
  ('סוכר לבן', 'סוכר לבן', '62172916-e38a-4e56-a9a8-ed8184544131'),
  ('אבקת סוכר', 'אבקת סוכר', '95d2f158-ed4b-4a73-83b3-ff8732aee3b7'),
  ('קמח', 'קמח', '6739b077-67da-449a-8c97-5a0254029b13'),
  ('קמח לבן', 'קמח לבן', '6739b077-67da-449a-8c97-5a0254029b13'),
  ('קורנפלור', 'קורנפלור', 'f530a322-7bd0-4051-a45b-de8dcb1c78e8'),
  ('עמילן תירס', 'עמילן תירס', 'f530a322-7bd0-4051-a45b-de8dcb1c78e8'),
  ('קמח תפו"א', 'קמח תפו"א', '28628765-bcab-4414-aad0-59ab7c007279'),
  ('קמח תפו״א', 'קמח תפו״א', '28628765-bcab-4414-aad0-59ab7c007279'),
  ('קמח תפוחי אדמה', 'קמח תפוחי אדמה', '28628765-bcab-4414-aad0-59ab7c007279'),
  ('עמילן תפוחי אדמה', 'עמילן תפוחי אדמה', '28628765-bcab-4414-aad0-59ab7c007279'),
  ('שמנת מתוקה', 'שמנת מתוקה', 'e8e075d9-b207-4a01-82bf-67bdd0edde4e'),
  ('שמנת להקצפה', 'שמנת להקצפה', 'e8e075d9-b207-4a01-82bf-67bdd0edde4e'),
  ('חמאה', 'חמאה', '0a74503f-86fa-47f7-8a36-a621bb45d106'),
  ('חלב', 'חלב', '738b5f52-cffe-457c-8516-976dec433eac'),
  ('מים', 'מים', '68240a52-bc2b-42e9-83c8-fc5e202c614a'),
  ('שוקולד מריר', 'שוקולד מריר', '8cc60d06-7b86-49c3-a76c-fb9ab1f95107'),
  ('אבקת אפייה', 'אבקת אפייה', '7d0b4883-eb0e-46f9-b29c-65b6dd10fd4b'),
  ('אבקת אפיה', 'אבקת אפיה', '7d0b4883-eb0e-46f9-b29c-65b6dd10fd4b'),
  ('סודה לשתייה', 'סודה לשתייה', '33b406e9-619c-4cfd-8344-1da1fdb8a231'),
  ('סודה לשתיה', 'סודה לשתיה', '33b406e9-619c-4cfd-8344-1da1fdb8a231'),
  ('מלח', 'מלח', 'be21422c-776d-4669-9c6b-7eebef36f62b'),
  ('תמצית וניל', 'תמצית וניל', 'e7c582ff-bdd2-4e28-b76b-f4d0416701b6'),
  ('מיץ לימון', 'מיץ לימון', '287dc08e-c0e5-42c6-959b-03d2092b38b9'),
  ('דבש', 'דבש', '95f6315f-46df-43e3-a5cc-3ec667fc2c4e'),
  ('סילאן', 'סילאן', '5137d2df-0924-4e03-b812-c40ec5708ecb'),
  ('סילן', 'סילן', '5137d2df-0924-4e03-b812-c40ec5708ecb'),
  ('silan', 'silan', '5137d2df-0924-4e03-b812-c40ec5708ecb');

WITH seed (id, name, name_key, category_id, category_key) AS (VALUES
  ('28628765-bcab-4414-aad0-59ab7c007279', 'Potato starch', 'potato starch', 'e27c0ba9-0783-4ebc-808e-95c27b036452', 'flours and starches'),
  ('5137d2df-0924-4e03-b812-c40ec5708ecb', 'Date syrup', 'date syrup', 'ffef0445-c881-4c02-87a3-36cfda93b6dc', 'sugars and syrups')
)
INSERT INTO ingredient (id, name, name_key, category_id, density_g_per_ml, density_source, default_item_size, leavening)
SELECT
  seed.id, seed.name, seed.name_key,
  coalesce(
    (SELECT c.id FROM ingredient_category c WHERE c.id = seed.category_id),
    (SELECT c.id FROM ingredient_category c WHERE c.name_key = seed.category_key)
  ),
  NULL, NULL, NULL, 0
FROM seed
WHERE NOT EXISTS (SELECT 1 FROM ingredient i WHERE i.id = seed.id OR i.name_key = seed.name_key)
  AND NOT EXISTS (SELECT 1 FROM ingredient_alias a WHERE a.alias_key = seed.name_key)
  AND NOT EXISTS (
    SELECT 1 FROM temp.seed_alias sa
    WHERE sa.ingredient_id = seed.id
      AND (sa.alias_key IN (SELECT name_key FROM ingredient) OR sa.alias_key IN (SELECT alias_key FROM ingredient_alias))
  );

-- A stored plural is compared as typed: these aliases have no case to fold.
INSERT INTO ingredient_alias (alias_key, alias, ingredient_id)
SELECT alias_key, alias, ingredient_id FROM temp.seed_alias seed
WHERE EXISTS (SELECT 1 FROM ingredient i WHERE i.id = seed.ingredient_id)
  AND NOT EXISTS (SELECT 1 FROM ingredient_alias a WHERE a.alias_key = seed.alias_key)
  AND NOT EXISTS (SELECT 1 FROM ingredient i WHERE i.name_key = seed.alias_key)
  AND NOT EXISTS (SELECT 1 FROM ingredient i WHERE lower(trim(i.plural_name)) = seed.alias_key);

DROP TABLE temp.seed_alias;
