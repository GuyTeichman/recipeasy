-- The model usage ledger (#45): every call to a cloud model, for the cost caps.
--
-- - A row is inserted, `pending`, with the call's worst-case cost reserved, in the same transaction as the cap
--   check, before anything is sent; it is settled from the reply's usage afterwards. An unsettled row counts at its
--   reservation, and one left `pending` by a crash is settled at it on start-up: the safe direction for a cap.
-- - Money is in millionths of a US dollar, rounded up.
-- - Operational data: not exported. Backed up with the database. Spend outlives the import it was for (SET NULL).
-- - Only adds a table; nothing existing changes.
CREATE TABLE model_usage (
  id                TEXT PRIMARY KEY CHECK (length(id) = 36 AND id = lower(id)),
  import_job_id     TEXT REFERENCES import_job(id) ON DELETE SET NULL,
  provider          TEXT NOT NULL CHECK (length(provider) BETWEEN 1 AND 40),
  model             TEXT NOT NULL CHECK (length(model) BETWEEN 1 AND 200),
  created_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  settled_at        TEXT,
  reserved_microusd INTEGER NOT NULL CHECK (reserved_microusd >= 0),
  input_tokens      INTEGER CHECK (input_tokens >= 0),
  output_tokens     INTEGER CHECK (output_tokens >= 0),
  cost_microusd     INTEGER CHECK (cost_microusd >= 0),
  outcome           TEXT NOT NULL DEFAULT 'pending' CHECK (outcome IN ('pending', 'ok', 'invalid_output', 'no_recipe',
                                                                       'refused', 'truncated', 'error')),
  CHECK ((outcome = 'pending') = (settled_at IS NULL)),
  CHECK ((outcome = 'pending') = (cost_microusd IS NULL))
) STRICT;

CREATE INDEX model_usage_month ON model_usage(created_at);
