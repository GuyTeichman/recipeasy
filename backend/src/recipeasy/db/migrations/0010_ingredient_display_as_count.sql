-- Count-first display (#67, PR 0 of its plan): an ingredient bought by the piece can be shown as a count.
--
-- Under the metric weight display, a line of such an ingredient entered as a count reads count first
-- with its grams beside it, "3 large eggs (150 g)", because grams alone are awkward for eggs even when
-- the rest of the recipe reads fine in metric. Display only: stored and normalised grams, scaling,
-- sub-recipes and totals are unchanged. Per ingredient, not per unit: a stick of butter is a count
-- too, but butter in grams reads fine, so it stays off.
--
-- Existing data loads unchanged: one column with a default, no row rewritten but the three below.
-- Seeded on for the eggs 0003 seeds (Egg, Egg white, Egg yolk). Like 0004, this yields to the user's
-- own data: an egg is switched on only while it still has its seeded id and name, so a seeded row the
-- user renamed into something else ("Aquafaba") stays off, and a deleted one is not re-created. An
-- egg the user only re-weighed is still an egg, and is switched on.

ALTER TABLE ingredient ADD COLUMN display_as_count INTEGER NOT NULL DEFAULT 0 CHECK (display_as_count IN (0,1));

UPDATE ingredient SET display_as_count = 1
WHERE (id, name_key) IN (VALUES
  ('a3a6b963-6907-4629-95a0-320bde2fd067', 'egg'),
  ('e8683088-8ea9-43c2-8126-c70777236012', 'egg white'),
  ('2a3ae74a-bfd0-4927-b3a9-64ab6458da4b', 'egg yolk')
);
