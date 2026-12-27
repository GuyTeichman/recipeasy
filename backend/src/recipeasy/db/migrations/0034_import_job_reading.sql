-- A model's reading of an import runs as a background job (#360), not inside the request: its state is kept on the job.
--
-- - `reading_state`: 'queued' (claimed, about to start), 'running', 'done' or 'failed'; NULL: never read this way.
--   One reading per import: it is claimed with one UPDATE that finds the job neither queued nor running.
-- - `reading_provider`: the reader it was asked of, 'anthropic' or 'ollama'; "Try again" asks the same one.
-- - `reading_replace`: 1 if it may replace a draft (the cook agreed), as the request said.
-- - `reading_started_at`, `reading_finished_at`: when it was claimed, and when it ended (NULL while it goes on).
-- - `reading_error`, `reading_error_code`: why it failed, in plain words, and the code the web reads; only if failed.
-- - `reading_replies`: JSON, the model's replies as they arrived, by a digest of what was sent, stored before they are
--   parsed: "Try again" after a failure past that point reads them again and is not charged twice. Cleared when the
--   reading's drafts are stored, and when a new reading starts.
--
-- Import jobs are not exported, so the export format is unchanged. Existing data loads unchanged: this adds nullable
-- columns (and one 0 by default), and every job reads as having no reading in progress.

ALTER TABLE import_job ADD COLUMN reading_state TEXT CHECK (reading_state IN ('queued', 'running', 'done', 'failed'));

ALTER TABLE import_job ADD COLUMN reading_provider TEXT CHECK (
  (reading_provider IS NULL) = (reading_state IS NULL)
  AND (reading_provider IS NULL OR reading_provider IN ('anthropic', 'ollama'))
);

ALTER TABLE import_job ADD COLUMN reading_replace INTEGER NOT NULL DEFAULT 0 CHECK (reading_replace IN (0, 1));

ALTER TABLE import_job ADD COLUMN reading_started_at TEXT CHECK (
  (reading_started_at IS NULL) = (reading_state IS NULL)
);

ALTER TABLE import_job ADD COLUMN reading_finished_at TEXT CHECK (
  (reading_finished_at IS NULL) = (reading_state IS NULL OR reading_state IN ('queued', 'running'))
);

ALTER TABLE import_job ADD COLUMN reading_error TEXT CHECK (
  reading_error IS NULL OR (reading_state = 'failed' AND length(reading_error) <= 1000)
);

ALTER TABLE import_job ADD COLUMN reading_error_code TEXT CHECK (
  reading_error_code IS NULL OR (reading_state = 'failed' AND length(reading_error_code) <= 40)
);

ALTER TABLE import_job ADD COLUMN reading_replies TEXT CHECK (reading_replies IS NULL OR json_valid(reading_replies));
