-- Type tags suggested as a background run (#584): the run, and the suggestions it leaves for the cook to review.
--
-- `tag_suggestion_run`: one row per run of the model over the Untagged shelf.
-- - `state`: 'queued' (claimed, about to start), 'running', 'done', 'stopped' (the cook said so) or 'failed'. At most
--   one is queued or running: it is claimed with one INSERT that finds none, and the index below holds to it.
-- - `provider`, `model`: the reader it was asked of, and its model that takes text.
-- - `batches`: JSON, the planned calls, each a list of recipe ids. `batches_done`: how many have been asked about.
-- - `stop_requested`: 1 once the cook asked to stop. `skipped`: recipes not sent (tagged, deleted or suggested since).
-- - `failures`: JSON, the plain words of each batch whose reply could not be used (the run went on).
-- - `started_at`, `finished_at`: when it was claimed, and when it ended (NULL while it goes on).
-- - `error`, `error_code`: why it failed, in plain words, and the code the web reads; only if failed.
--
-- `tag_suggestion`: one pending suggestion per recipe, until the cook accepts it, skips it or clears them all. `revision`
-- is the recipe's as it was read; `tag_ids` (JSON) the type tags suggested, possibly none.
--
-- Neither is library data: the export and its format are unchanged. Existing data loads unchanged: two empty tables.

CREATE TABLE tag_suggestion_run (
  id             TEXT PRIMARY KEY,
  provider       TEXT NOT NULL CHECK (provider IN ('anthropic', 'ollama')),
  model          TEXT NOT NULL CHECK (length(model) <= 200),
  state          TEXT NOT NULL CHECK (state IN ('queued', 'running', 'done', 'stopped', 'failed')),
  batches        TEXT NOT NULL CHECK (json_valid(batches) AND json_type(batches) = 'array'),
  batches_done   INTEGER NOT NULL DEFAULT 0 CHECK (batches_done >= 0 AND batches_done <= json_array_length(batches)),
  stop_requested INTEGER NOT NULL DEFAULT 0 CHECK (stop_requested IN (0, 1)),
  skipped        INTEGER NOT NULL DEFAULT 0 CHECK (skipped >= 0),
  failures       TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(failures) AND json_type(failures) = 'array'),
  started_at     TEXT NOT NULL,
  finished_at    TEXT CHECK ((finished_at IS NULL) = (state IN ('queued', 'running'))),
  error          TEXT CHECK (error IS NULL OR (state = 'failed' AND length(error) <= 1000)),
  error_code     TEXT CHECK ((error_code IS NULL) = (state <> 'failed') AND (error_code IS NULL OR length(error_code) <= 40))
) STRICT;

-- At most one run going on: every queued or running row has the same key.
CREATE UNIQUE INDEX tag_suggestion_run_one_going_on ON tag_suggestion_run (1) WHERE state IN ('queued', 'running');

CREATE TABLE tag_suggestion (
  recipe_id  TEXT PRIMARY KEY REFERENCES recipe(id) ON DELETE CASCADE,
  revision   INTEGER NOT NULL CHECK (revision >= 1),
  tag_ids    TEXT NOT NULL CHECK (json_valid(tag_ids) AND json_type(tag_ids) = 'array'),
  run_id     TEXT NOT NULL REFERENCES tag_suggestion_run(id),
  created_at TEXT NOT NULL
) STRICT;

CREATE INDEX tag_suggestion_run_id ON tag_suggestion (run_id);
