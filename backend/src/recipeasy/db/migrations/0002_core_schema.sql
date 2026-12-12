-- Core schema (#14): recipes, ingredient lines, steps and step inputs, the ingredient catalogue
-- (categories, item weights, aliases, diet/allergen flags) and manual tags.
--
-- Ids are app-generated lowercase uuid4 text, so they survive export/import and can be referenced
-- from inside JSON patches. Order lives in `position`, never in the id. Times are in seconds.
-- A flag or item weight with no row is unknown: that is the only representation of unknown.
--
-- What a recipe or ingredient owns is deleted with it (ON DELETE CASCADE). Every other reference
-- (ingredient, sub-recipe, category, parent category, tag kind, flag) uses the default NO ACTION:
-- deleting something still in use is refused, never silently un-linked (an un-categorised walnut
-- would pass "exclude nuts"). NO ACTION rather than RESTRICT because SQLite checks it at the end
-- of the statement, so one DELETE that also removes everything using the row (a wipe-and-restore
-- import) still works.

CREATE TABLE recipe (
  id             TEXT PRIMARY KEY CHECK (length(id) = 36 AND id = lower(id)),
  title          TEXT NOT NULL CHECK (trim(title) <> ''),
  description    TEXT,
  yield_quantity REAL CHECK (yield_quantity > 0),
  yield_unit     TEXT,
  yield_label    TEXT CHECK (trim(yield_label) <> ''),
  work_time_s    INTEGER CHECK (work_time_s >= 0),
  total_time_s   INTEGER CHECK (total_time_s >= 0),
  complexity     INTEGER CHECK (complexity BETWEEN 1 AND 10),
  tin_size       TEXT CHECK (trim(tin_size) <> ''),   -- free text, e.g. 23 cm round
  photo          TEXT,                       -- path relative to RECIPEASY_DATA_DIR
  source         TEXT,
  notes          TEXT,
  created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  updated_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  CHECK ((yield_quantity IS NULL) = (yield_unit IS NULL)),
  CHECK (yield_quantity IS NULL OR yield_label IS NULL),
  CHECK (total_time_s IS NULL OR work_time_s IS NULL OR total_time_s >= work_time_s)
) STRICT;

CREATE TABLE ingredient_category (
  id        TEXT PRIMARY KEY CHECK (length(id) = 36 AND id = lower(id)),
  name      TEXT NOT NULL CHECK (trim(name) <> ''),
  name_key  TEXT NOT NULL UNIQUE CHECK (name_key <> ''),
  parent_id TEXT REFERENCES ingredient_category(id),
  CHECK (parent_id <> id)                    -- longer cycles: app (#16)
) STRICT;
CREATE INDEX ingredient_category_parent ON ingredient_category(parent_id);

CREATE TABLE ingredient (
  id                TEXT PRIMARY KEY CHECK (length(id) = 36 AND id = lower(id)),
  name              TEXT NOT NULL CHECK (trim(name) <> ''),
  name_key          TEXT NOT NULL UNIQUE CHECK (name_key <> ''),
  category_id       TEXT REFERENCES ingredient_category(id),
  density_g_per_ml  REAL CHECK (density_g_per_ml > 0),
  density_source    TEXT,
  default_item_size TEXT CHECK (default_item_size IN ('each','s','m','l','xl')),
  -- A plain boolean, not a flag row: "not a leavening" is a safe default, unlike a diet flag.
  leavening         INTEGER NOT NULL DEFAULT 0 CHECK (leavening IN (0,1)),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
) STRICT;
CREATE INDEX ingredient_category_id ON ingredient(category_id);

CREATE TABLE ingredient_item_weight (        -- no row for a size = weight unknown
  ingredient_id TEXT NOT NULL REFERENCES ingredient(id) ON DELETE CASCADE,
  size          TEXT NOT NULL CHECK (size IN ('each','s','m','l','xl')),
  weight_g      REAL NOT NULL CHECK (weight_g > 0),
  source        TEXT,
  PRIMARY KEY (ingredient_id, size)
) STRICT, WITHOUT ROWID;

CREATE TABLE ingredient_alias (
  alias_key     TEXT PRIMARY KEY CHECK (alias_key <> ''),
  alias         TEXT NOT NULL CHECK (trim(alias) <> ''),
  ingredient_id TEXT NOT NULL REFERENCES ingredient(id) ON DELETE CASCADE
) STRICT;
CREATE INDEX ingredient_alias_ingredient ON ingredient_alias(ingredient_id);

CREATE TABLE flag (
  key   TEXT PRIMARY KEY CHECK (key GLOB '[a-z]*' AND key NOT GLOB '*[^a-z_]*'),
  label TEXT NOT NULL
) STRICT;

CREATE TABLE ingredient_flag (               -- no row = unknown
  ingredient_id TEXT NOT NULL REFERENCES ingredient(id) ON DELETE CASCADE,
  flag          TEXT NOT NULL REFERENCES flag(key),
  value         TEXT NOT NULL CHECK (value IN ('yes','no')),
  PRIMARY KEY (ingredient_id, flag)
) STRICT, WITHOUT ROWID;

CREATE TABLE tag_kind (key TEXT PRIMARY KEY, label TEXT NOT NULL) STRICT;
INSERT INTO tag_kind VALUES ('type','Type'), ('cuisine','Cuisine'), ('occasion','Occasion'), ('other','Other');

CREATE TABLE tag (                           -- manual tags only; diet tags are derived
  id       TEXT PRIMARY KEY CHECK (length(id) = 36 AND id = lower(id)),
  name     TEXT NOT NULL CHECK (trim(name) <> ''),
  name_key TEXT NOT NULL UNIQUE CHECK (name_key <> ''),
  kind     TEXT NOT NULL REFERENCES tag_kind(key)
) STRICT;

CREATE TABLE recipe_tag (
  recipe_id TEXT NOT NULL REFERENCES recipe(id) ON DELETE CASCADE,
  tag_id    TEXT NOT NULL REFERENCES tag(id) ON DELETE CASCADE,
  PRIMARY KEY (recipe_id, tag_id)
) STRICT, WITHOUT ROWID;
CREATE INDEX recipe_tag_tag ON recipe_tag(tag_id);

CREATE TABLE ingredient_line (
  id                  TEXT PRIMARY KEY CHECK (length(id) = 36 AND id = lower(id)),
  recipe_id           TEXT NOT NULL REFERENCES recipe(id) ON DELETE CASCADE,
  position            INTEGER NOT NULL,
  group_label         TEXT,
  quantity_text       TEXT,                  -- as typed
  quantity            REAL CHECK (quantity > 0),   -- for a range, the high end
  unit                TEXT,                  -- unit code; 'x' = multiple of sub-recipe yield
  item_size           TEXT CHECK (item_size IN ('each','s','m','l','xl')),
  normalised_quantity REAL CHECK (normalised_quantity >= 0),
  normalised_unit     TEXT CHECK (normalised_unit IN ('g','ml')),
  ingredient_id       TEXT REFERENCES ingredient(id),
  sub_recipe_id       TEXT REFERENCES recipe(id),   -- phase 2 (#25)
  optional            INTEGER NOT NULL DEFAULT 0 CHECK (optional IN (0,1)),
  prep_note           TEXT,
  UNIQUE (recipe_id, position),
  UNIQUE (id, recipe_id),
  CHECK ((ingredient_id IS NULL) <> (sub_recipe_id IS NULL)),
  CHECK (sub_recipe_id <> recipe_id),
  CHECK ((normalised_quantity IS NULL) = (normalised_unit IS NULL)),
  CHECK (normalised_quantity IS NULL OR quantity IS NOT NULL),
  CHECK (item_size IS NULL OR ingredient_id IS NOT NULL)
) STRICT;
CREATE INDEX ingredient_line_ingredient ON ingredient_line(ingredient_id);
CREATE INDEX ingredient_line_sub_recipe ON ingredient_line(sub_recipe_id) WHERE sub_recipe_id IS NOT NULL;

CREATE TABLE step (
  id               TEXT PRIMARY KEY CHECK (length(id) = 36 AND id = lower(id)),
  recipe_id        TEXT NOT NULL REFERENCES recipe(id) ON DELETE CASCADE,
  position         INTEGER NOT NULL,
  text             TEXT NOT NULL CHECK (trim(text) <> ''),
  duration_s       INTEGER CHECK (duration_s >= 0),
  temperature      REAL,
  temperature_unit TEXT CHECK (temperature_unit IN ('C','F')),
  UNIQUE (recipe_id, position),
  UNIQUE (id, recipe_id),
  CHECK ((temperature IS NULL) = (temperature_unit IS NULL))
) STRICT;

-- Each input is exactly one of an ingredient line or an earlier step of the same recipe. "Same
-- recipe" is enforced here by the composite foreign keys; "earlier" (which also rules out cycles)
-- is checked by the app on save.
CREATE TABLE step_input (
  recipe_id    TEXT NOT NULL,
  step_id      TEXT NOT NULL,
  line_id      TEXT,
  from_step_id TEXT,
  FOREIGN KEY (step_id, recipe_id)      REFERENCES step(id, recipe_id)            ON DELETE CASCADE,
  FOREIGN KEY (line_id, recipe_id)      REFERENCES ingredient_line(id, recipe_id) ON DELETE CASCADE,
  FOREIGN KEY (from_step_id, recipe_id) REFERENCES step(id, recipe_id)            ON DELETE CASCADE,
  CHECK ((line_id IS NULL) <> (from_step_id IS NULL)),
  CHECK (from_step_id <> step_id)
) STRICT;
CREATE UNIQUE INDEX step_input_line_uq ON step_input(step_id, line_id)      WHERE line_id IS NOT NULL;
CREATE UNIQUE INDEX step_input_step_uq ON step_input(step_id, from_step_id) WHERE from_step_id IS NOT NULL;
CREATE INDEX step_input_by_line      ON step_input(line_id);
CREATE INDEX step_input_by_from_step ON step_input(from_step_id);
