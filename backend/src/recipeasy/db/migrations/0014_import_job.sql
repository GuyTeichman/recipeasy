-- Import jobs (#39): one capture (a fetched page, an uploaded PDF or photo, typed text), its stored original
-- and its draft, from capture until the cook saves it as a recipe or discards it.
--
-- - Only adds a table and its indexes; no existing row changes, and nothing refers to `import_job`.
-- - `original_path` is named by the server (`imports/<uuid4 hex>.<ext>`); the CHECK, and a regex in
--   `imports.py` on every read and delete, keep even a tampered row from pointing outside `imports/`.
-- - `sha256` is of the bytes as received (before a photo is re-encoded); `size_bytes` is the stored file's.
-- - `draft` is JSON of `draft_version` (validated by `domain/draft.py`), not tables: a draft is transient,
--   edited whole, never searched and looser than a recipe. Extractor output that fails validation is kept
--   as text in `draft_raw`, with the first problem in `draft_problem`.
-- - Saving sets `recipe_id` and clears the draft in the same statement that sets `status = 'saved'`; the
--   job and its original then live as long as the recipe (ON DELETE CASCADE). Discarding deletes the row.
CREATE TABLE import_job (
  id            TEXT PRIMARY KEY CHECK (length(id) = 36 AND id = lower(id)),
  status        TEXT NOT NULL DEFAULT 'review' CHECK (status IN ('review', 'saved')),
  source_kind   TEXT NOT NULL CHECK (source_kind IN ('url', 'file', 'text')),
  source_url    TEXT CHECK (length(source_url) BETWEEN 1 AND 2048),
  final_url     TEXT CHECK (length(final_url) BETWEEN 1 AND 2048),
  original_name TEXT CHECK (length(original_name) BETWEEN 1 AND 255),
  original_path TEXT NOT NULL UNIQUE CHECK (
    substr(original_path, 1, 8) = 'imports/'
    AND length(substr(original_path, 9, 32)) = 32
    AND substr(original_path, 9, 32) NOT GLOB '*[^0-9a-f]*'
    AND substr(original_path, 41) IN ('.html', '.pdf', '.jpg', '.png', '.webp', '.txt')),
  media_type    TEXT NOT NULL CHECK (media_type IN ('text/html', 'application/xhtml+xml', 'application/pdf',
                                                    'image/jpeg', 'image/png', 'image/webp', 'text/plain')),
  charset       TEXT CHECK (length(charset) <= 40),
  size_bytes    INTEGER NOT NULL CHECK (size_bytes BETWEEN 1 AND 20971520),
  sha256        TEXT NOT NULL CHECK (length(sha256) = 64 AND sha256 NOT GLOB '*[^0-9a-f]*'),
  draft_version INTEGER CHECK (draft_version >= 1),
  draft         TEXT CHECK (json_valid(draft) AND length(draft) <= 1048576),
  draft_raw     TEXT CHECK (length(draft_raw) <= 1048576),
  draft_problem TEXT CHECK (length(draft_problem) <= 1000),
  recipe_id     TEXT REFERENCES recipe(id) ON DELETE CASCADE,
  created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  updated_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  CHECK ((source_kind = 'url') = (source_url IS NOT NULL)),
  CHECK (final_url IS NULL OR source_kind = 'url'),
  CHECK (original_name IS NULL OR source_kind = 'file'),
  CHECK ((source_kind = 'url') = (media_type IN ('text/html', 'application/xhtml+xml'))),
  CHECK ((source_kind = 'text') = (media_type = 'text/plain')),
  CHECK (charset IS NULL OR source_kind = 'url'),
  CHECK ((draft IS NULL) = (draft_version IS NULL)),
  CHECK ((draft_raw IS NULL) OR (draft IS NULL)),
  CHECK ((status = 'saved') = (recipe_id IS NOT NULL)),
  CHECK (status = 'review' OR (draft IS NULL AND draft_raw IS NULL AND draft_problem IS NULL))
) STRICT;

CREATE INDEX import_job_status ON import_job(status, created_at);
CREATE INDEX import_job_sha256 ON import_job(sha256);
CREATE INDEX import_job_recipe ON import_job(recipe_id) WHERE recipe_id IS NOT NULL;
