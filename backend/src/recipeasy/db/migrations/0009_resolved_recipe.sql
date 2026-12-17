-- Resolved recipes (#33, #34): one row per base recipe and per named variant, with what search reads.
--
-- Existing data loads unchanged: this only adds tables and touches no existing rows. Everything here is
-- derived data, rebuilt by the app (`repositories.resolved.rebuild_all`) in the same transaction as every
-- save that can change it, and at start-up when `resolved_meta.build_version` differs from the code's.
-- A migration cannot run resolution, so the first start-up after this one fills the rows. Never exported.
--
-- Because nothing here was entered by the cook, references cascade (ON DELETE CASCADE): deleting a
-- recipe, variant, ingredient or tag simply drops the derived rows that mention it.

CREATE TABLE resolved_recipe (
  id                  INTEGER PRIMARY KEY,   -- internal (the full-text index's rowid later), never exported
  recipe_id           TEXT NOT NULL REFERENCES recipe(id) ON DELETE CASCADE,
  variant_id          TEXT REFERENCES variant(id) ON DELETE CASCADE,   -- null: the base itself
  title               TEXT NOT NULL,
  variant_name        TEXT,
  -- The top recipe's own values after its patch's set_meta; never summed from sub-recipes.
  work_time_s         INTEGER,
  total_time_s        INTEGER,
  complexity          INTEGER,
  derived_tags_hidden INTEGER NOT NULL CHECK (derived_tags_hidden IN (0,1)),
  -- Set when the tree could not be resolved: the row then holds only its names, derived tags hidden.
  problem             TEXT CHECK (problem IN ('unreadable','unresolvable')),
  CHECK ((variant_id IS NULL) = (variant_name IS NULL)),
  CHECK (problem IS NULL OR derived_tags_hidden = 1)
) STRICT;
CREATE UNIQUE INDEX resolved_recipe_one_per_variant ON resolved_recipe(recipe_id, ifnull(variant_id, ''));
CREATE INDEX resolved_recipe_variant ON resolved_recipe(variant_id) WHERE variant_id IS NOT NULL;

-- Every ingredient of the flattened tree (sub-recipes included), once. `optional` only when every use of
-- it is optional; a line under an optional sub-recipe line counts as optional.
CREATE TABLE resolved_ingredient (
  resolved_id   INTEGER NOT NULL REFERENCES resolved_recipe(id) ON DELETE CASCADE,
  ingredient_id TEXT NOT NULL REFERENCES ingredient(id) ON DELETE CASCADE,
  optional      INTEGER NOT NULL CHECK (optional IN (0,1)),
  PRIMARY KEY (resolved_id, ingredient_id)
) STRICT, WITHOUT ROWID;
CREATE INDEX resolved_ingredient_ingredient ON resolved_ingredient(ingredient_id);

-- The final manual tag set: the base's, then the variant's add_tag/remove_tag. Sub-recipes pass none up.
CREATE TABLE resolved_tag (
  resolved_id INTEGER NOT NULL REFERENCES resolved_recipe(id) ON DELETE CASCADE,
  tag_id      TEXT NOT NULL REFERENCES tag(id) ON DELETE CASCADE,
  PRIMARY KEY (resolved_id, tag_id)
) STRICT, WITHOUT ROWID;
CREATE INDEX resolved_tag_tag ON resolved_tag(tag_id);

-- Which build of the rows is stored. 0 means never built, so the first start-up builds them.
CREATE TABLE resolved_meta (
  id            INTEGER PRIMARY KEY CHECK (id = 1),
  build_version INTEGER NOT NULL
) STRICT;
INSERT INTO resolved_meta (id, build_version) VALUES (1, 0);
