-- The starter taxonomy's second batch (#497): more desserts (confections, fruit desserts, puddings, frozen and plated
-- desserts, small cakes, fried doughs) and the savory side (savory bakes, mains, soups, salads, starters, sides,
-- condiments, breakfast). recipeasy/starter_tags.py's second batch as it stood when this shipped (checked by
-- tests/test_starter_tags.py); a later change needs a migration of its own.
--
-- It runs on a database the cook has been tagging, so it only adds, by 0029's rule and one more:
-- - A tag is added, as a type tag, unless a tag has its id or its name (by name key). The cook's tag of that name is
--   never merged, renamed or retyped.
-- - A link is made between two tags added here, or between one of them and a first-batch starter tag still as
--   seeded: its id, its name and the type kind. So none touches a tag of the cook's, nor a starter tag the cook
--   renamed, retyped or deleted (Small cakes is under Cakes only while Cakes is the starter Cakes); a tag that
--   cannot have a parent is left without it, at the top if it has no other.
-- - And only within the hierarchy's caps (recipeasy.domain.tag_hierarchy: at most 3 parents, at most 4 levels along
--   any path), which the cook's links may have used up.
-- Recipes keep their tags: nothing is retagged.
--
-- The import's seed catch-up (`repositories.tags.seed_starter_tags`) applies the same rule to an export from before
-- this migration. Ids are fixed; name_key is recipeasy.domain.names.name_key of each name.

CREATE TEMP TABLE seed_tag (id TEXT PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL);
-- The first-batch tags linked to, with their seeded names.
CREATE TEMP TABLE earlier_tag (id TEXT PRIMARY KEY, name TEXT NOT NULL);
-- Each new tag under its parents.
CREATE TEMP TABLE seed_tag_parent (tag_id TEXT NOT NULL, parent_id TEXT NOT NULL, PRIMARY KEY (tag_id, parent_id));
-- A first-batch tag under a new one.
CREATE TEMP TABLE seed_earlier_parent (tag_id TEXT NOT NULL, parent_id TEXT NOT NULL, PRIMARY KEY (tag_id, parent_id));

INSERT INTO temp.seed_tag (id, name, name_key) VALUES
  ('6859023c-b591-4579-a6ed-f10ba2d80827', 'Small cakes', 'small cakes'),
  ('ff460205-98fc-4e13-84b2-e1de359b6e5f', 'Fried doughs', 'fried doughs'),
  ('a241adae-6ad8-4d65-ada5-647fb8df29ab', 'Confections', 'confections'),
  ('cf1faa1c-17c9-41e7-a4b2-74708bf18b81', 'Fudge & milk sweets', 'fudge & milk sweets'),
  ('9e62db2d-befc-4973-8c58-3fd21a26dd79', 'Chocolates & truffles', 'chocolates & truffles'),
  ('7587131f-70f6-4374-b017-fca9f759836b', 'Candies & brittles', 'candies & brittles'),
  ('ac64ef02-59da-4ecf-8af7-4f0198ddb7dd', 'Marshmallows', 'marshmallows'),
  ('eeff699c-7ca1-486f-89ce-ddd2f905c3da', 'Fruit desserts', 'fruit desserts'),
  ('6db0638a-72eb-489c-8789-591365a15312', 'Crumbles & cobblers', 'crumbles & cobblers'),
  ('c2343cd2-9871-44db-9186-88d3cb75082c', 'Baked & poached fruit', 'baked & poached fruit'),
  ('50e85a93-d033-4908-b97d-30f5b79bfa8a', 'Puddings & spoon desserts', 'puddings & spoon desserts'),
  ('2de22c87-a13c-4887-8a3b-df7aee8af39f', 'Puddings', 'puddings'),
  ('d36f96e1-8146-4786-8563-d1f5a3e549a0', 'Panna cotta & jellies', 'panna cotta & jellies'),
  ('666c7a6f-ffd3-4a24-81dc-87aae3c18296', 'Soufflés', 'soufflés'),
  ('e444d93b-fb68-4e79-902a-606b2abc027b', 'Frozen desserts', 'frozen desserts'),
  ('1084cf3d-ccf2-4593-9eec-4f4cda62096a', 'Ice cream', 'ice cream'),
  ('a83f66cc-c62b-4b6b-a733-0f4dffacddbf', 'Sorbets', 'sorbets'),
  ('6a165cbf-3172-479d-94ed-35083f08df6b', 'Semifreddo', 'semifreddo'),
  ('e4c1c8a1-ee8d-4334-b851-95392993c53e', 'Plated desserts', 'plated desserts'),
  ('6827d2e9-89cd-436e-843c-1f1e625791e3', 'Savory bakes', 'savory bakes'),
  ('1483ac6a-8aed-4bd0-9d18-c9bdea7693a9', 'Savory pies & quiches', 'savory pies & quiches'),
  ('8aa32ed9-630c-4247-8386-7bea32c12dfa', 'Savory pastries', 'savory pastries'),
  ('3ab7c212-c1f6-4617-b4de-8e0c8fa28e78', 'Pizza & flatbreads', 'pizza & flatbreads'),
  ('bdb68b5e-cd5c-4dc9-a9ae-3eade0925fd0', 'Crackers & savory biscuits', 'crackers & savory biscuits'),
  ('3e3e6ba7-4128-4957-8cd4-ee972dadf17e', 'Mains', 'mains'),
  ('569f0f12-a149-464e-8d9c-580d66a0cc76', 'Pasta & noodles', 'pasta & noodles'),
  ('c309c252-46bb-4676-bc3c-0a22b11b4ef3', 'Rice & grains', 'rice & grains'),
  ('1e2518d5-fe77-4df5-8f11-d5001a552cca', 'Stews & curries', 'stews & curries'),
  ('37347d13-2386-45e7-af6e-12b0ed81659c', 'Roasts', 'roasts'),
  ('76212be8-5f8e-41a0-8418-90e092a4a933', 'Soups', 'soups'),
  ('ec7637ad-b499-432f-9b72-e7ab1f7dc1c0', 'Salads', 'salads'),
  ('4bf34094-07c9-4ca0-9c09-242801998e0e', 'Starters & snacks', 'starters & snacks'),
  ('ab0d4448-329c-4d9a-a53f-6a983e7ee814', 'Sides', 'sides'),
  ('fd07d9fa-404e-4d17-8237-579603b19281', 'Condiments & preserves', 'condiments & preserves'),
  ('96d1a49e-cf98-42eb-b35a-b68e97a326bd', 'Jams', 'jams'),
  ('ef8af5e3-c6ae-4579-a398-0292c88ab1d9', 'Breakfast', 'breakfast'),
  ('e2775783-7d5e-4d42-9009-1a1832ebb9e5', 'Crêpes & pancakes', 'crêpes & pancakes');

INSERT INTO temp.earlier_tag (id, name) VALUES
  ('f13dce63-009e-44d5-a2bc-19d38d5bd0b1', 'Cakes'),
  ('d5b34c13-50af-4b98-bcd5-a549f3e89a3c', 'Custards & pastry creams'),
  ('6f656c6a-e5bc-47e9-b784-5c1be963c244', 'Fruit fillings'),
  ('8ba2e60f-c606-47ea-b007-8cfdf423a96c', 'Yeast breads'),
  ('72a99296-9ad6-4c0a-8d1f-7ea0fd39a21c', 'Pastries');

INSERT INTO temp.seed_tag_parent (tag_id, parent_id) VALUES
  ('6859023c-b591-4579-a6ed-f10ba2d80827', 'f13dce63-009e-44d5-a2bc-19d38d5bd0b1'),  -- Small cakes under Cakes
  ('ff460205-98fc-4e13-84b2-e1de359b6e5f', '72a99296-9ad6-4c0a-8d1f-7ea0fd39a21c'),  -- Fried doughs under Pastries
  ('cf1faa1c-17c9-41e7-a4b2-74708bf18b81', 'a241adae-6ad8-4d65-ada5-647fb8df29ab'),  -- Fudge & milk sweets under Confections
  ('9e62db2d-befc-4973-8c58-3fd21a26dd79', 'a241adae-6ad8-4d65-ada5-647fb8df29ab'),  -- Chocolates & truffles under Confections
  ('7587131f-70f6-4374-b017-fca9f759836b', 'a241adae-6ad8-4d65-ada5-647fb8df29ab'),  -- Candies & brittles under Confections
  ('ac64ef02-59da-4ecf-8af7-4f0198ddb7dd', 'a241adae-6ad8-4d65-ada5-647fb8df29ab'),  -- Marshmallows under Confections
  ('6db0638a-72eb-489c-8789-591365a15312', 'eeff699c-7ca1-486f-89ce-ddd2f905c3da'),  -- Crumbles & cobblers under Fruit desserts
  ('c2343cd2-9871-44db-9186-88d3cb75082c', 'eeff699c-7ca1-486f-89ce-ddd2f905c3da'),  -- Baked & poached fruit under Fruit desserts
  ('2de22c87-a13c-4887-8a3b-df7aee8af39f', '50e85a93-d033-4908-b97d-30f5b79bfa8a'),  -- Puddings under Puddings & spoon desserts
  ('d36f96e1-8146-4786-8563-d1f5a3e549a0', '50e85a93-d033-4908-b97d-30f5b79bfa8a'),  -- Panna cotta & jellies under Puddings & spoon desserts
  ('666c7a6f-ffd3-4a24-81dc-87aae3c18296', '50e85a93-d033-4908-b97d-30f5b79bfa8a'),  -- Soufflés under Puddings & spoon desserts
  ('1084cf3d-ccf2-4593-9eec-4f4cda62096a', 'e444d93b-fb68-4e79-902a-606b2abc027b'),  -- Ice cream under Frozen desserts
  ('a83f66cc-c62b-4b6b-a733-0f4dffacddbf', 'e444d93b-fb68-4e79-902a-606b2abc027b'),  -- Sorbets under Frozen desserts
  ('6a165cbf-3172-479d-94ed-35083f08df6b', 'e444d93b-fb68-4e79-902a-606b2abc027b'),  -- Semifreddo under Frozen desserts
  ('1483ac6a-8aed-4bd0-9d18-c9bdea7693a9', '6827d2e9-89cd-436e-843c-1f1e625791e3'),  -- Savory pies & quiches under Savory bakes
  ('8aa32ed9-630c-4247-8386-7bea32c12dfa', '6827d2e9-89cd-436e-843c-1f1e625791e3'),  -- Savory pastries under Savory bakes
  ('8aa32ed9-630c-4247-8386-7bea32c12dfa', '72a99296-9ad6-4c0a-8d1f-7ea0fd39a21c'),  -- Savory pastries under Pastries
  ('3ab7c212-c1f6-4617-b4de-8e0c8fa28e78', '6827d2e9-89cd-436e-843c-1f1e625791e3'),  -- Pizza & flatbreads under Savory bakes
  ('3ab7c212-c1f6-4617-b4de-8e0c8fa28e78', '8ba2e60f-c606-47ea-b007-8cfdf423a96c'),  -- Pizza & flatbreads under Yeast breads
  ('bdb68b5e-cd5c-4dc9-a9ae-3eade0925fd0', '6827d2e9-89cd-436e-843c-1f1e625791e3'),  -- Crackers & savory biscuits under Savory bakes
  ('569f0f12-a149-464e-8d9c-580d66a0cc76', '3e3e6ba7-4128-4957-8cd4-ee972dadf17e'),  -- Pasta & noodles under Mains
  ('c309c252-46bb-4676-bc3c-0a22b11b4ef3', '3e3e6ba7-4128-4957-8cd4-ee972dadf17e'),  -- Rice & grains under Mains
  ('1e2518d5-fe77-4df5-8f11-d5001a552cca', '3e3e6ba7-4128-4957-8cd4-ee972dadf17e'),  -- Stews & curries under Mains
  ('37347d13-2386-45e7-af6e-12b0ed81659c', '3e3e6ba7-4128-4957-8cd4-ee972dadf17e'),  -- Roasts under Mains
  ('96d1a49e-cf98-42eb-b35a-b68e97a326bd', 'fd07d9fa-404e-4d17-8237-579603b19281'),  -- Jams under Condiments & preserves
  ('96d1a49e-cf98-42eb-b35a-b68e97a326bd', '6f656c6a-e5bc-47e9-b784-5c1be963c244'),  -- Jams under Fruit fillings
  ('e2775783-7d5e-4d42-9009-1a1832ebb9e5', 'ef8af5e3-c6ae-4579-a398-0292c88ab1d9');  -- Crêpes & pancakes under Breakfast

INSERT INTO temp.seed_earlier_parent (tag_id, parent_id) VALUES
  ('d5b34c13-50af-4b98-bcd5-a549f3e89a3c', '50e85a93-d033-4908-b97d-30f5b79bfa8a');  -- Custards & pastry creams under Puddings & spoon desserts

-- 1. The tags whose id and name are both free.
CREATE TEMP TABLE added (id TEXT PRIMARY KEY);
INSERT INTO temp.added (id)
SELECT s.id FROM temp.seed_tag s
WHERE NOT EXISTS (SELECT 1 FROM tag t WHERE t.id = s.id OR t.name_key = s.name_key);

INSERT INTO tag (id, name, name_key, kind)
SELECT s.id, s.name, s.name_key, 'type' FROM temp.seed_tag s JOIN temp.added USING (id);

-- 2. The tags a link may touch: those just added, and the first-batch ones still as seeded.
CREATE TEMP TABLE usable (id TEXT PRIMARY KEY);
INSERT INTO temp.usable (id)
SELECT id FROM temp.added
UNION
SELECT e.id FROM temp.earlier_tag e JOIN tag t ON t.id = e.id AND t.name = e.name AND t.kind = 'type';

-- 3. The new tags' own links. Each child here is a leaf (no tag of this batch is under one that has parents), so a
-- path through the link is the parent's longest path up, plus one: made only while that is at most 4. Under a new
-- top tag that is 2; under Cakes, Pastries, Yeast breads or Fruit fillings it depends on what the cook put above
-- them. The cycle and parent-count caps cannot bite: the child is new, with no other parents and nothing under it.
CREATE TEMP TABLE above (id TEXT PRIMARY KEY, levels INTEGER NOT NULL);
INSERT INTO temp.above (id, levels)
WITH RECURSIVE up (start, id, n) AS (
  SELECT parent_id, parent_id, 1 FROM temp.seed_tag_parent
  UNION ALL
  SELECT up.start, tp.parent_id, up.n + 1 FROM up JOIN tag_parent tp ON tp.tag_id = up.id WHERE up.n < 16
)
SELECT start, max(n) FROM up GROUP BY start;

INSERT INTO tag_parent (tag_id, parent_id)
SELECT l.tag_id, l.parent_id FROM temp.seed_tag_parent l
JOIN temp.added a ON a.id = l.tag_id
JOIN temp.usable u ON u.id = l.parent_id
JOIN temp.above ab ON ab.id = l.parent_id
WHERE ab.levels + 1 <= 4;

-- 4. Custards & pastry creams under Puddings & spoon desserts: a new top tag, so no cycle, and a path through the
-- link is 1 plus the child's longest path down (counted after step 3). Made only while the child has fewer than 3
-- parents and that path is at most 4.
CREATE TEMP TABLE below (id TEXT PRIMARY KEY, levels INTEGER NOT NULL);
INSERT INTO temp.below (id, levels)
WITH RECURSIVE down (start, id, n) AS (
  SELECT tag_id, tag_id, 1 FROM temp.seed_earlier_parent
  UNION ALL
  SELECT down.start, tp.tag_id, down.n + 1 FROM down JOIN tag_parent tp ON tp.parent_id = down.id WHERE down.n < 16
)
SELECT start, max(n) FROM down GROUP BY start;

INSERT INTO tag_parent (tag_id, parent_id)
SELECT l.tag_id, l.parent_id FROM temp.seed_earlier_parent l
JOIN temp.usable u ON u.id = l.tag_id
JOIN temp.added a ON a.id = l.parent_id
JOIN temp.below b ON b.id = l.tag_id
WHERE (SELECT count(*) FROM tag_parent tp WHERE tp.tag_id = l.tag_id) < 3
  AND NOT EXISTS (SELECT 1 FROM tag_parent tp WHERE tp.tag_id = l.parent_id)
  AND 1 + b.levels <= 4;

DROP TABLE temp.below;
DROP TABLE temp.above;
DROP TABLE temp.usable;
DROP TABLE temp.added;
DROP TABLE temp.seed_earlier_parent;
DROP TABLE temp.seed_tag_parent;
DROP TABLE temp.earlier_tag;
DROP TABLE temp.seed_tag;
