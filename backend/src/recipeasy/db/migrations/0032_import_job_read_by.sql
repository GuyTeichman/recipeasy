-- Which models read an import's draft (#462): the ones used, not the ones set. The review names them.
--
-- - `read_provider`: 'anthropic' (Claude) or 'ollama' (the models on this PC).
-- - `read_models`: JSON, {"models": [...], "translated_by": [...]}: the models that read the original, and on this PC
--   those that then translated it (a scan is read by one model and translated by another).
--
-- Both are written with the draft a reading leaves and stay with it; a reading that leaves no draft changes neither.
-- Import jobs are not exported, so the export format is unchanged.
--
-- Existing data loads unchanged: this adds two nullable columns, and every job reads NULL. Which model read an earlier
-- import was not stored, so nothing is filled in.

ALTER TABLE import_job ADD COLUMN read_provider TEXT CHECK (read_provider IN ('anthropic', 'ollama'));

ALTER TABLE import_job ADD COLUMN read_models TEXT CHECK (
  (read_models IS NULL) = (read_provider IS NULL)
  AND (read_models IS NULL OR (json_valid(read_models) AND length(read_models) <= 4000))
);
