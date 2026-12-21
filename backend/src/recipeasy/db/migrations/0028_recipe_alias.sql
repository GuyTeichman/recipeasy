-- Recipe aliases (#268): other names a recipe is known by. A vegan chocolate cake is also "Depression cake" and
-- "Wacky cake"; a Swiss meringue buttercream is "SMBC". Searched with the title, and offered on import like it.
-- In `position` order, at most 10 per recipe and 200 characters each (the app's limits, MAX_ALIASES and
-- MAX_ALIAS_LENGTH). Recipes only: a variant has its own name.
--
-- `alias_key` is the alias as recipe names are compared (`domain.recipe.recipe_name_key`: case, spacing,
-- punctuation and accents folded), written by the app with the alias. No two aliases in the library share one. That
-- an alias is not another recipe's title, nor a title another recipe's alias, the app checks on save: titles have no
-- stored key and may repeat, as before.
--
-- A recipe owns its aliases: they go when it goes, and a save rewrites them.
--
-- Existing data loads unchanged: this adds a table, and every recipe has no aliases.

CREATE TABLE recipe_alias (
  recipe_id TEXT NOT NULL REFERENCES recipe(id) ON DELETE CASCADE,
  position  INTEGER NOT NULL CHECK (position >= 0),
  alias     TEXT NOT NULL CHECK (trim(alias) <> ''),
  alias_key TEXT NOT NULL UNIQUE CHECK (alias_key <> ''),
  PRIMARY KEY (recipe_id, position)
) STRICT;
