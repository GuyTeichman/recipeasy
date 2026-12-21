-- The type tag hierarchy (#272): type tags form a DAG, so a search under Frostings finds a recipe tagged Swiss
-- meringue buttercream. `tag_parent` links a tag to each tag it sits under. The rules a save and an import check
-- (only type tags are linked, at most 3 parents, no cycle, at most 4 levels along any path) are the app's
-- (`recipeasy.domain.tag_hierarchy`); the table itself refuses only a self-link and a link to a tag that is gone.
-- Deleting a tag through the app first puts its children under its parents; the cascade only tidies up.
--
-- Existing data loads unchanged: every tag starts with no parents, and the resolved rows hold no ancestors (search
-- walks the links when it filters), so nothing needs rebuilding.
--
-- Then the starter taxonomy: recipeasy/starter_tags.py as it stood when this shipped (checked by
-- tests/test_starter_tags.py); a later change to that list needs a migration of its own. This runs on a database the
-- cook has been tagging, so it only adds:
-- - A starter tag is added, as a type tag, unless a tag has its id or its name (by name key, as tag names are
--   compared). The cook's tag of that name is never merged, renamed or retyped.
-- - A link is added only between two starter tags added here, so none touches a tag of the cook's: a starter tag
--   under one the cook already had is simply left without that parent.
--
-- The import's seed catch-up (`repositories.tags.seed_starter_tags`) applies the same rule to an export from before
-- this migration. Ids are fixed; name_key is recipeasy.domain.names.name_key of each name.

CREATE TABLE tag_parent (
  tag_id    TEXT NOT NULL REFERENCES tag(id) ON DELETE CASCADE,
  parent_id TEXT NOT NULL REFERENCES tag(id) ON DELETE CASCADE,
  PRIMARY KEY (tag_id, parent_id),
  CHECK (tag_id <> parent_id)
) STRICT, WITHOUT ROWID;
CREATE INDEX tag_parent_parent ON tag_parent(parent_id);

CREATE TEMP TABLE seed_tag (id TEXT PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL);
CREATE TEMP TABLE seed_tag_parent (tag_id TEXT NOT NULL, parent_id TEXT NOT NULL, PRIMARY KEY (tag_id, parent_id));

INSERT INTO temp.seed_tag (id, name, name_key) VALUES
  ('f13dce63-009e-44d5-a2bc-19d38d5bd0b1', 'Cakes', 'cakes'),
  ('bf931166-4d60-417b-812a-3e4f3e55d684', 'Layer cakes', 'layer cakes'),
  ('3c8b6965-1622-400c-be12-2bec621e52e6', 'Sponge cakes', 'sponge cakes'),
  ('e71ea4b2-eb1e-4bca-9de1-1750d09a7f1a', 'Butter cakes', 'butter cakes'),
  ('01c4d06d-d0ac-4b8c-b536-24ada1eafa15', 'Chiffon cakes', 'chiffon cakes'),
  ('a636856a-6b6d-4dfc-92dd-3004114878a6', 'Cheesecakes', 'cheesecakes'),
  ('3419d0f8-b26d-4e88-b2a9-5d898120debd', 'Cupcakes', 'cupcakes'),
  ('d7d8c369-985b-48f2-83f9-0b40275f9730', 'Frostings', 'frostings'),
  ('a6c163d0-feac-48c9-b4a8-f1f1f376403b', 'Buttercreams', 'buttercreams'),
  ('87006942-19bf-4d7c-b220-257da258c52a', 'American buttercream', 'american buttercream'),
  ('fb8d4e49-0e73-460a-9ac3-05036758e91e', 'French buttercream', 'french buttercream'),
  ('93e2fc0d-203f-4fe1-a993-4d499076bb47', 'Cream cheese frostings', 'cream cheese frostings'),
  ('93db6c8f-f6d9-4e4a-8e9c-df67b285608b', 'Whipped creams', 'whipped creams'),
  ('b1512a0d-d2e2-4492-b13e-d9892575959e', 'Fillings', 'fillings'),
  ('feedb3de-0e17-4f1d-93d3-a88cd862ebb7', 'Curds', 'curds'),
  ('d5b34c13-50af-4b98-bcd5-a549f3e89a3c', 'Custards & pastry creams', 'custards & pastry creams'),
  ('24ba7899-20f8-4b40-8a17-30aa7c760f42', 'Mousses', 'mousses'),
  ('6f656c6a-e5bc-47e9-b784-5c1be963c244', 'Fruit fillings', 'fruit fillings'),
  ('bca0d841-c685-4e84-96d6-ad47ec63cfbc', 'Caramel', 'caramel'),
  ('3d3a0ae8-dce0-4d88-ab48-6273e1481607', 'Mousse cakes', 'mousse cakes'),
  ('f47f7f2a-48c7-46c2-84e2-f9bbe044fc8f', 'Glazes & syrups', 'glazes & syrups'),
  ('f70f6a9e-0262-4a57-ac1a-59b23c5cc141', 'Glazes', 'glazes'),
  ('85658d10-f493-4097-ab24-326af13cb792', 'Simple syrups', 'simple syrups'),
  ('19c34f78-6e39-4e1a-b659-20b21380264e', 'Ganache', 'ganache'),
  ('cf6bb141-2a77-4bb4-a5d6-8a908b188897', 'Cookies', 'cookies'),
  ('9c09ef17-20b8-44b4-98ee-20f90a6042ec', 'Meringues', 'meringues'),
  ('c9d69cab-e1d8-4b2c-8404-9604e6c0daa6', 'Pavlova', 'pavlova'),
  ('0c257d63-e22b-4221-b4f4-532bdb108fa7', 'Macarons', 'macarons'),
  ('3181c6f1-56b2-40d3-b87d-ffd993fe516f', 'Meringue cookies', 'meringue cookies'),
  ('23ffff7d-5541-485b-a214-a9afa1cb9e1b', 'Meringue buttercreams', 'meringue buttercreams'),
  ('22979678-91b9-4762-b546-be267c213760', 'Swiss meringue buttercream', 'swiss meringue buttercream'),
  ('65764953-03da-4fa5-8b01-3ab8ae3dc69c', 'Italian meringue buttercream', 'italian meringue buttercream'),
  ('0367f5b8-d901-422e-8007-0bf81ce049a8', 'Breads', 'breads'),
  ('8ba2e60f-c606-47ea-b007-8cfdf423a96c', 'Yeast breads', 'yeast breads'),
  ('aa41d931-be47-43a4-aaf2-cb44f2cc4ef2', 'Quick breads', 'quick breads'),
  ('1b8dbcb4-5faf-4325-9711-2be2ca96288e', 'Pies & tarts', 'pies & tarts'),
  ('72a99296-9ad6-4c0a-8d1f-7ea0fd39a21c', 'Pastries', 'pastries'),
  ('d39ceb4a-acf7-492a-bf07-22fa50841c8e', 'Laminated doughs', 'laminated doughs'),
  ('0c5eea91-8c05-4a8d-927f-9948d707f898', 'Croissants', 'croissants'),
  ('28e7d8fd-bc15-4981-be05-c618f72ceb75', 'Puff pastry', 'puff pastry'),
  ('4c7ce93c-e46e-4c33-8375-170d3675780f', 'Danish', 'danish'),
  ('a579c6c8-311b-4a21-8eff-7fc37988b84c', 'Enriched doughs', 'enriched doughs'),
  ('48a6300c-7153-4ef4-b616-fccd6a9aa6f9', 'Brioche', 'brioche'),
  ('215ad9d4-d64b-475f-904a-feeaf4ef8482', 'Babka', 'babka'),
  ('67d08bdd-d16c-47e9-b8df-e3c1a8176990', 'Choux', 'choux'),
  ('4eef9653-cca6-468e-81f4-b69dc26e666e', 'Éclairs', 'éclairs'),
  ('500238e2-ed3b-4f7a-b011-b3aaed8e086f', 'Profiteroles', 'profiteroles'),
  ('503807bc-8d86-4198-9e8f-0f84e19437ae', 'Cream puffs', 'cream puffs'),
  ('8496531b-1a14-4974-93a1-769aee390fa3', 'Shortcrust & sablé', 'shortcrust & sablé'),
  ('1d537420-d2ac-4bf9-867a-6b3e122323d7', 'Shortbread', 'shortbread'),
  ('d759185a-6886-4c0d-916e-657c163f7377', 'Tart shells', 'tart shells'),
  ('fdcde881-f8bc-47a5-b178-bd98414dbba7', 'Brownies & bars', 'brownies & bars'),
  ('e4a4a1d2-7b61-4c0e-9a51-6f1c2f5d8b37', 'Sauces', 'sauces');

INSERT INTO temp.seed_tag_parent (tag_id, parent_id) VALUES
  ('bf931166-4d60-417b-812a-3e4f3e55d684', 'f13dce63-009e-44d5-a2bc-19d38d5bd0b1'),  -- Layer cakes under Cakes
  ('3c8b6965-1622-400c-be12-2bec621e52e6', 'f13dce63-009e-44d5-a2bc-19d38d5bd0b1'),  -- Sponge cakes under Cakes
  ('e71ea4b2-eb1e-4bca-9de1-1750d09a7f1a', 'f13dce63-009e-44d5-a2bc-19d38d5bd0b1'),  -- Butter cakes under Cakes
  ('01c4d06d-d0ac-4b8c-b536-24ada1eafa15', 'f13dce63-009e-44d5-a2bc-19d38d5bd0b1'),  -- Chiffon cakes under Cakes
  ('a636856a-6b6d-4dfc-92dd-3004114878a6', 'f13dce63-009e-44d5-a2bc-19d38d5bd0b1'),  -- Cheesecakes under Cakes
  ('3419d0f8-b26d-4e88-b2a9-5d898120debd', 'f13dce63-009e-44d5-a2bc-19d38d5bd0b1'),  -- Cupcakes under Cakes
  ('a6c163d0-feac-48c9-b4a8-f1f1f376403b', 'd7d8c369-985b-48f2-83f9-0b40275f9730'),  -- Buttercreams under Frostings
  ('87006942-19bf-4d7c-b220-257da258c52a', 'a6c163d0-feac-48c9-b4a8-f1f1f376403b'),  -- American buttercream under Buttercreams
  ('fb8d4e49-0e73-460a-9ac3-05036758e91e', 'a6c163d0-feac-48c9-b4a8-f1f1f376403b'),  -- French buttercream under Buttercreams
  ('93e2fc0d-203f-4fe1-a993-4d499076bb47', 'd7d8c369-985b-48f2-83f9-0b40275f9730'),  -- Cream cheese frostings under Frostings
  ('93db6c8f-f6d9-4e4a-8e9c-df67b285608b', 'd7d8c369-985b-48f2-83f9-0b40275f9730'),  -- Whipped creams under Frostings
  ('feedb3de-0e17-4f1d-93d3-a88cd862ebb7', 'b1512a0d-d2e2-4492-b13e-d9892575959e'),  -- Curds under Fillings
  ('d5b34c13-50af-4b98-bcd5-a549f3e89a3c', 'b1512a0d-d2e2-4492-b13e-d9892575959e'),  -- Custards & pastry creams under Fillings
  ('24ba7899-20f8-4b40-8a17-30aa7c760f42', 'b1512a0d-d2e2-4492-b13e-d9892575959e'),  -- Mousses under Fillings
  ('6f656c6a-e5bc-47e9-b784-5c1be963c244', 'b1512a0d-d2e2-4492-b13e-d9892575959e'),  -- Fruit fillings under Fillings
  ('bca0d841-c685-4e84-96d6-ad47ec63cfbc', 'b1512a0d-d2e2-4492-b13e-d9892575959e'),  -- Caramel under Fillings
  ('3d3a0ae8-dce0-4d88-ab48-6273e1481607', 'f13dce63-009e-44d5-a2bc-19d38d5bd0b1'),  -- Mousse cakes under Cakes
  ('3d3a0ae8-dce0-4d88-ab48-6273e1481607', '24ba7899-20f8-4b40-8a17-30aa7c760f42'),  -- Mousse cakes under Mousses
  ('f70f6a9e-0262-4a57-ac1a-59b23c5cc141', 'f47f7f2a-48c7-46c2-84e2-f9bbe044fc8f'),  -- Glazes under Glazes & syrups
  ('85658d10-f493-4097-ab24-326af13cb792', 'f47f7f2a-48c7-46c2-84e2-f9bbe044fc8f'),  -- Simple syrups under Glazes & syrups
  ('19c34f78-6e39-4e1a-b659-20b21380264e', 'd7d8c369-985b-48f2-83f9-0b40275f9730'),  -- Ganache under Frostings
  ('19c34f78-6e39-4e1a-b659-20b21380264e', 'b1512a0d-d2e2-4492-b13e-d9892575959e'),  -- Ganache under Fillings
  ('19c34f78-6e39-4e1a-b659-20b21380264e', 'f47f7f2a-48c7-46c2-84e2-f9bbe044fc8f'),  -- Ganache under Glazes & syrups
  ('c9d69cab-e1d8-4b2c-8404-9604e6c0daa6', '9c09ef17-20b8-44b4-98ee-20f90a6042ec'),  -- Pavlova under Meringues
  ('0c257d63-e22b-4221-b4f4-532bdb108fa7', '9c09ef17-20b8-44b4-98ee-20f90a6042ec'),  -- Macarons under Meringues
  ('0c257d63-e22b-4221-b4f4-532bdb108fa7', 'cf6bb141-2a77-4bb4-a5d6-8a908b188897'),  -- Macarons under Cookies
  ('3181c6f1-56b2-40d3-b87d-ffd993fe516f', '9c09ef17-20b8-44b4-98ee-20f90a6042ec'),  -- Meringue cookies under Meringues
  ('3181c6f1-56b2-40d3-b87d-ffd993fe516f', 'cf6bb141-2a77-4bb4-a5d6-8a908b188897'),  -- Meringue cookies under Cookies
  ('23ffff7d-5541-485b-a214-a9afa1cb9e1b', 'a6c163d0-feac-48c9-b4a8-f1f1f376403b'),  -- Meringue buttercreams under Buttercreams
  ('23ffff7d-5541-485b-a214-a9afa1cb9e1b', '9c09ef17-20b8-44b4-98ee-20f90a6042ec'),  -- Meringue buttercreams under Meringues
  ('22979678-91b9-4762-b546-be267c213760', '23ffff7d-5541-485b-a214-a9afa1cb9e1b'),  -- Swiss meringue buttercream under Meringue buttercreams
  ('65764953-03da-4fa5-8b01-3ab8ae3dc69c', '23ffff7d-5541-485b-a214-a9afa1cb9e1b'),  -- Italian meringue buttercream under Meringue buttercreams
  ('8ba2e60f-c606-47ea-b007-8cfdf423a96c', '0367f5b8-d901-422e-8007-0bf81ce049a8'),  -- Yeast breads under Breads
  ('aa41d931-be47-43a4-aaf2-cb44f2cc4ef2', '0367f5b8-d901-422e-8007-0bf81ce049a8'),  -- Quick breads under Breads
  ('d39ceb4a-acf7-492a-bf07-22fa50841c8e', '72a99296-9ad6-4c0a-8d1f-7ea0fd39a21c'),  -- Laminated doughs under Pastries
  ('0c5eea91-8c05-4a8d-927f-9948d707f898', 'd39ceb4a-acf7-492a-bf07-22fa50841c8e'),  -- Croissants under Laminated doughs
  ('28e7d8fd-bc15-4981-be05-c618f72ceb75', 'd39ceb4a-acf7-492a-bf07-22fa50841c8e'),  -- Puff pastry under Laminated doughs
  ('4c7ce93c-e46e-4c33-8375-170d3675780f', 'd39ceb4a-acf7-492a-bf07-22fa50841c8e'),  -- Danish under Laminated doughs
  ('a579c6c8-311b-4a21-8eff-7fc37988b84c', '72a99296-9ad6-4c0a-8d1f-7ea0fd39a21c'),  -- Enriched doughs under Pastries
  ('a579c6c8-311b-4a21-8eff-7fc37988b84c', '8ba2e60f-c606-47ea-b007-8cfdf423a96c'),  -- Enriched doughs under Yeast breads
  ('48a6300c-7153-4ef4-b616-fccd6a9aa6f9', 'a579c6c8-311b-4a21-8eff-7fc37988b84c'),  -- Brioche under Enriched doughs
  ('215ad9d4-d64b-475f-904a-feeaf4ef8482', 'a579c6c8-311b-4a21-8eff-7fc37988b84c'),  -- Babka under Enriched doughs
  ('67d08bdd-d16c-47e9-b8df-e3c1a8176990', '72a99296-9ad6-4c0a-8d1f-7ea0fd39a21c'),  -- Choux under Pastries
  ('4eef9653-cca6-468e-81f4-b69dc26e666e', '67d08bdd-d16c-47e9-b8df-e3c1a8176990'),  -- Éclairs under Choux
  ('500238e2-ed3b-4f7a-b011-b3aaed8e086f', '67d08bdd-d16c-47e9-b8df-e3c1a8176990'),  -- Profiteroles under Choux
  ('503807bc-8d86-4198-9e8f-0f84e19437ae', '67d08bdd-d16c-47e9-b8df-e3c1a8176990'),  -- Cream puffs under Choux
  ('8496531b-1a14-4974-93a1-769aee390fa3', '72a99296-9ad6-4c0a-8d1f-7ea0fd39a21c'),  -- Shortcrust & sablé under Pastries
  ('1d537420-d2ac-4bf9-867a-6b3e122323d7', '8496531b-1a14-4974-93a1-769aee390fa3'),  -- Shortbread under Shortcrust & sablé
  ('1d537420-d2ac-4bf9-867a-6b3e122323d7', 'cf6bb141-2a77-4bb4-a5d6-8a908b188897'),  -- Shortbread under Cookies
  ('d759185a-6886-4c0d-916e-657c163f7377', '8496531b-1a14-4974-93a1-769aee390fa3'),  -- Tart shells under Shortcrust & sablé
  ('d759185a-6886-4c0d-916e-657c163f7377', '1b8dbcb4-5faf-4325-9711-2be2ca96288e');  -- Tart shells under Pies & tarts

-- 1. The starter tags whose id and name are both free.
CREATE TEMP TABLE added (id TEXT PRIMARY KEY);
INSERT INTO temp.added (id)
SELECT s.id FROM temp.seed_tag s
WHERE NOT EXISTS (SELECT 1 FROM tag t WHERE t.id = s.id OR t.name_key = s.name_key);

INSERT INTO tag (id, name, name_key, kind)
SELECT s.id, s.name, s.name_key, 'type' FROM temp.seed_tag s JOIN temp.added USING (id);

-- 2. The links between two of them.
INSERT INTO tag_parent (tag_id, parent_id)
SELECT l.tag_id, l.parent_id FROM temp.seed_tag_parent l
WHERE l.tag_id IN (SELECT id FROM temp.added) AND l.parent_id IN (SELECT id FROM temp.added);

DROP TABLE temp.added;
DROP TABLE temp.seed_tag_parent;
DROP TABLE temp.seed_tag;
