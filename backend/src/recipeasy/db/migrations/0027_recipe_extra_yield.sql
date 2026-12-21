-- Extra yields (#257): the same batch as a recipe's main yield, stated in other terms. A buttercream that makes
-- "1 batch" also makes "6 cups", or enough "to frost" "30 cupcakes"; a cake batter that makes "2 layers" in an 8″
-- round also makes "18 cupcakes" in a muffin tin. The recipe's own yield columns (and its tin size) stay the main
-- yield; these rows follow it, in `position` order, at most 5 per recipe (the app's limit, MAX_EXTRA_YIELDS).
--
-- Each is a positive quantity in a unit (a unit name or free text, as the main yield's), with an optional note and
-- an optional tin. A recipe owns its extra yields: they go when it goes, and a save rewrites them with its lines.
--
-- Existing data loads unchanged: this adds a table, and every recipe has no extra yields.

CREATE TABLE recipe_extra_yield (
  recipe_id TEXT NOT NULL REFERENCES recipe(id) ON DELETE CASCADE,
  position  INTEGER NOT NULL CHECK (position >= 0),
  quantity  REAL NOT NULL CHECK (quantity > 0),
  unit      TEXT NOT NULL CHECK (trim(unit) <> ''),
  note      TEXT CHECK (trim(note) <> ''),
  tin       TEXT CHECK (trim(tin) <> ''),
  PRIMARY KEY (recipe_id, position)
) STRICT;
