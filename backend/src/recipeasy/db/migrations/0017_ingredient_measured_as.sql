-- How a baker measures an ingredient (#169): `ingredient.measured_as`, which the default display follows.
--
-- 'weigh' (grams: flour, butter, honey and the other sticky liquids), 'pour' (millilitres: water, milk, oil and the
-- other pourable liquids) or 'count' (count first with its grams: eggs). Small amounts of any of them show a spoon
-- beside their grams. Display only: stored and normalised grams, scaling and totals are unchanged.
--
-- It replaces 0010's `display_as_count`, which is 'count' (both at once would allow an ingredient both poured and
-- counted): every ingredient with display_as_count = 1, seeded or the user's own, is 'count', and the column goes.
--
-- Existing data loads unchanged: no line or weight is touched, and every other ingredient is 'weigh', as the default
-- display showed it until now, but for the seeded pourable liquids below. Like 0010, this yields to the user's own
-- data: one is set to 'pour' only while it still has its seeded id and name, so a seeded row the user renamed into
-- something else stays 'weigh', and a deleted one is not re-created. Sweetened condensed milk and corn syrup are
-- sticky, so weighed; sour cream, yogurt and cream cheese are spooned, so weighed.

ALTER TABLE ingredient ADD COLUMN measured_as TEXT NOT NULL DEFAULT 'weigh'
  CHECK (measured_as IN ('weigh', 'pour', 'count'));

UPDATE ingredient SET measured_as = 'count' WHERE display_as_count = 1;

UPDATE ingredient SET measured_as = 'pour'
WHERE measured_as = 'weigh' AND (id, name_key) IN (VALUES
  -- 0003
  ('68240a52-bc2b-42e9-83c8-fc5e202c614a', 'water'),
  ('738b5f52-cffe-457c-8516-976dec433eac', 'whole milk'),
  ('8ec30b54-e786-4adb-bbdd-de98ec41b826', 'buttermilk'),
  ('e8e075d9-b207-4a01-82bf-67bdd0edde4e', 'heavy cream'),
  ('82e92aad-5d03-4282-938e-8d913626d743', 'canola oil'),
  ('8fd7c384-8f5c-4aef-939c-f0816e0c8739', 'sunflower oil'),
  ('9eb7e969-5f59-48f6-a2cb-204a37176f39', 'olive oil'),
  ('e7c582ff-bdd2-4e28-b76b-f4d0416701b6', 'vanilla extract'),
  -- 0004
  ('0839446a-967a-4056-aa32-272f17716630', 'evaporated milk'),
  ('d374dee9-3a28-4a8c-832c-1dacc616521e', 'coconut milk'),
  ('7720a34c-6e11-4a3f-8b4e-c21d387ac7aa', 'vegetable oil'),
  ('287dc08e-c0e5-42c6-959b-03d2092b38b9', 'lemon juice'),
  ('2a842a73-fb41-420a-b40a-e77ee575c6d6', 'orange juice'),
  ('70f99781-f451-4a05-9707-337cdc8a4b13', 'almond extract'),
  ('75faf705-8690-4b0a-80db-f9e63ece518f', 'mint extract')
);

ALTER TABLE ingredient DROP COLUMN display_as_count;
