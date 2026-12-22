-- Photos suggested for the steps of an import in review (#310): cut from its original where a model saw them, or
-- taken from the article a web page holds. Only ever offered: the cook accepts each, or dismisses it.
--
-- Which step a photo is for is the draft's to say (each step lists its photos' ids), so a photo stays with its step
-- when steps are moved, inserted or removed; whether it was accepted is this table's. Neither says the other's.
--
-- The import owns each file as it owns `photo` (0024): stored by the server under photos/, deleted only after the
-- change that dropped it has committed, and kept by the start-up sweep and a backup through
-- `recipe_photos.photo_paths`. Saving the import moves the accepted ones to `step_photo` and drops the rest, so a
-- saved job has no rows here. Import jobs are not exported, so the export format is unchanged.
--
-- Existing data loads unchanged: this only adds a table.

CREATE TABLE import_step_photo (
  id            TEXT PRIMARY KEY CHECK (length(id) = 36 AND id = lower(id)),
  import_job_id TEXT NOT NULL REFERENCES import_job(id) ON DELETE CASCADE,
  path          TEXT NOT NULL UNIQUE CHECK (
    substr(path, 1, 7) = 'photos/'
    AND length(path) BETWEEN 43 AND 44
    AND substr(path, 8, 32) NOT GLOB '*[^0-9a-f]*'
    AND substr(path, 40) IN ('.jpg', '.png', '.webp')
  ),
  state         TEXT NOT NULL DEFAULT 'offered' CHECK (state IN ('offered', 'accepted')),
  -- 1: paired with its step by what it shows and its order alone, with no number or caption to go by.
  best_guess    INTEGER NOT NULL CHECK (best_guess IN (0, 1)),
  created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
) STRICT;

CREATE INDEX import_step_photo_job ON import_step_photo(import_job_id);
