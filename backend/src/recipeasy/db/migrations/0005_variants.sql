-- Variants (#27): a named change to a base recipe, stored as a patch (ADR-0003), and a sub-recipe
-- line's choice of one of its sub-recipe's variants.
--
-- Existing data loads unchanged: this adds a table and a nullable column, and touches no rows.
--
-- A variant patches a base recipe only, not another variant (#12). `operations` is the patch: a JSON
-- array in the format named by `format_version`, validated by the app (recipeasy.domain.patch) on
-- save and upgraded on read. Its ids point into the base from inside JSON, so they have no foreign
-- keys; an operation whose target is gone makes the variant `needs_review` (#29).
--
-- References use NO ACTION, as in 0002: a base that still has variants cannot be deleted, nor a
-- variant a line still uses; the app names them in the refusal.

CREATE TABLE variant (
  id             TEXT PRIMARY KEY CHECK (length(id) = 36 AND id = lower(id)),
  base_recipe_id TEXT NOT NULL REFERENCES recipe(id),
  name           TEXT NOT NULL CHECK (trim(name) <> ''),
  name_key       TEXT NOT NULL CHECK (name_key <> ''),
  format_version INTEGER NOT NULL CHECK (format_version >= 1),
  operations     TEXT NOT NULL CHECK (json_valid(operations) AND json_type(operations) = 'array'),
  status         TEXT NOT NULL DEFAULT 'ok' CHECK (status IN ('ok','needs_review')),
  created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  updated_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  UNIQUE (base_recipe_id, name_key)
) STRICT;

-- A variant's operations target its base's line and step ids, which mean nothing on another recipe.
CREATE TRIGGER variant_base_is_fixed
BEFORE UPDATE OF base_recipe_id ON variant
WHEN NEW.base_recipe_id IS NOT OLD.base_recipe_id
BEGIN
  SELECT RAISE(ABORT, 'a variant''s base recipe cannot be changed');
END;

-- Null means the sub-recipe itself. ADD COLUMN cannot add a composite foreign key, so "the variant is
-- one of this line's sub-recipe's" is kept by the triggers below (a table-level CHECK cannot read
-- another table). They also refuse a variant on an ingredient line, whose sub_recipe_id is null.
ALTER TABLE ingredient_line ADD COLUMN sub_recipe_variant_id TEXT REFERENCES variant(id);
CREATE INDEX ingredient_line_sub_recipe_variant ON ingredient_line(sub_recipe_variant_id)
  WHERE sub_recipe_variant_id IS NOT NULL;

CREATE TRIGGER ingredient_line_variant_of_sub_recipe_insert
BEFORE INSERT ON ingredient_line
WHEN NEW.sub_recipe_variant_id IS NOT NULL AND NOT EXISTS (
  SELECT 1 FROM variant WHERE id = NEW.sub_recipe_variant_id AND base_recipe_id = NEW.sub_recipe_id
)
BEGIN
  SELECT RAISE(ABORT, 'a line''s sub_recipe_variant_id must be a variant of its sub_recipe_id');
END;

CREATE TRIGGER ingredient_line_variant_of_sub_recipe_update
BEFORE UPDATE OF sub_recipe_id, sub_recipe_variant_id ON ingredient_line
WHEN NEW.sub_recipe_variant_id IS NOT NULL AND NOT EXISTS (
  SELECT 1 FROM variant WHERE id = NEW.sub_recipe_variant_id AND base_recipe_id = NEW.sub_recipe_id
)
BEGIN
  SELECT RAISE(ABORT, 'a line''s sub_recipe_variant_id must be a variant of its sub_recipe_id');
END;
