-- Several drafts from one original (#45): a document a model reads may hold several recipes (a cookbook's PDF, a
-- card with a base and its variants). Each draft keeps its own job, so a job is still one draft and, once saved,
-- one recipe's provenance; the jobs drafted from one original share its stored file.
--
-- - `original_path` loses UNIQUE (SQLite can drop it only by rebuilding the table) and gets a plain index. The
--   app deletes a file only once no job refers to it.
-- - `extracted_from` names the job a sibling was extracted from; NULL for every capture, and for every row that
--   exists today. A sibling outlives the job it came from (SET NULL).
-- - `model_outcome` is what the last model extraction left (#45), with `model_extracted_at` its time: NULL until a
--   model has read the job, so a batch re-run never sends a document twice. A failed call leaves both NULL.
-- - `size_bytes` may reach 64 MiB (was 20): a scanned cookbook's PDF can be ~50 MB, read by a model in page ranges.
--   The app's own upload limit is what decides; this only leaves room for it, so it needs no second rebuild.
-- - Every other column, CHECK and index is copied as it was in 0014, and every row is copied unchanged, so older
--   jobs and their drafts load as before. Nothing else refers to `import_job`.
CREATE TABLE import_job_new (
  id             TEXT PRIMARY KEY CHECK (length(id) = 36 AND id = lower(id)),
  status         TEXT NOT NULL DEFAULT 'review' CHECK (status IN ('review', 'saved')),
  source_kind    TEXT NOT NULL CHECK (source_kind IN ('url', 'file', 'text')),
  source_url     TEXT CHECK (length(source_url) BETWEEN 1 AND 2048),
  final_url      TEXT CHECK (length(final_url) BETWEEN 1 AND 2048),
  original_name  TEXT CHECK (length(original_name) BETWEEN 1 AND 255),
  original_path  TEXT NOT NULL CHECK (
    substr(original_path, 1, 8) = 'imports/'
    AND length(substr(original_path, 9, 32)) = 32
    AND substr(original_path, 9, 32) NOT GLOB '*[^0-9a-f]*'
    AND substr(original_path, 41) IN ('.html', '.pdf', '.jpg', '.png', '.webp', '.txt')),
  media_type     TEXT NOT NULL CHECK (media_type IN ('text/html', 'application/xhtml+xml', 'application/pdf',
                                                     'image/jpeg', 'image/png', 'image/webp', 'text/plain')),
  charset        TEXT CHECK (length(charset) <= 40),
  size_bytes     INTEGER NOT NULL CHECK (size_bytes BETWEEN 1 AND 67108864),
  sha256         TEXT NOT NULL CHECK (length(sha256) = 64 AND sha256 NOT GLOB '*[^0-9a-f]*'),
  draft_version  INTEGER CHECK (draft_version >= 1),
  draft          TEXT CHECK (json_valid(draft) AND length(draft) <= 1048576),
  draft_raw      TEXT CHECK (length(draft_raw) <= 1048576),
  draft_problem  TEXT CHECK (length(draft_problem) <= 1000),
  recipe_id      TEXT REFERENCES recipe(id) ON DELETE CASCADE,
  created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  updated_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  extracted_from TEXT REFERENCES import_job_new(id) ON DELETE SET NULL CHECK (extracted_from <> id),
  model_outcome  TEXT CHECK (model_outcome IN ('ok', 'invalid_output', 'no_recipe', 'refused', 'truncated')),
  model_extracted_at TEXT,
  CHECK ((model_outcome IS NULL) = (model_extracted_at IS NULL)),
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

INSERT INTO import_job_new (id, status, source_kind, source_url, final_url, original_name, original_path, media_type,
                            charset, size_bytes, sha256, draft_version, draft, draft_raw, draft_problem, recipe_id,
                            created_at, updated_at)
SELECT id, status, source_kind, source_url, final_url, original_name, original_path, media_type, charset, size_bytes,
       sha256, draft_version, draft, draft_raw, draft_problem, recipe_id, created_at, updated_at
FROM import_job;

DROP TABLE import_job;
ALTER TABLE import_job_new RENAME TO import_job;

CREATE INDEX import_job_status ON import_job(status, created_at);
CREATE INDEX import_job_sha256 ON import_job(sha256);
CREATE INDEX import_job_recipe ON import_job(recipe_id) WHERE recipe_id IS NOT NULL;
CREATE INDEX import_job_original ON import_job(original_path);
CREATE INDEX import_job_extracted_from ON import_job(extracted_from) WHERE extracted_from IS NOT NULL;
