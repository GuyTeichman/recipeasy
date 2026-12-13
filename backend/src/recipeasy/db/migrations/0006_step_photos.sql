-- Step photos (#95): images that show what a step should look like ("soft peaks", a laminated fold).
--
-- A photo belongs to its step and is deleted with it, so editing or reordering steps (which keeps
-- their ids) keeps the photos, and removing a step, or its recipe, removes them. A variant that
-- replaces or removes a step does so with its photos. Stored files are named and checked exactly as a
-- recipe's photo is (`recipeasy.photos`): `path` is relative to RECIPEASY_DATA_DIR, and the app
-- deletes the file only after the row's deletion has committed.
--
-- Order is `position`, 0, 1, 2, … within the step; the app keeps it gap-free and allows at most 6
-- photos a step. No CHECK on the range, because a reorder parks positions at negative values first,
-- as the recipe's lines and steps do. A blank caption is stored as NULL, never as ''.

CREATE TABLE step_photo (
  id         TEXT PRIMARY KEY CHECK (length(id) = 36 AND id = lower(id)),
  step_id    TEXT NOT NULL REFERENCES step(id) ON DELETE CASCADE,
  position   INTEGER NOT NULL,
  path       TEXT NOT NULL UNIQUE,
  caption    TEXT CHECK (trim(caption) <> ''),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  UNIQUE (step_id, position)
) STRICT;
