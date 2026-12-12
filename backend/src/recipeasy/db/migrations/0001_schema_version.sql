-- Bookkeeping for the migration runner: one row per applied migration.
-- The runner treats a database without this table as version 0, and inserts each migration's row
-- in the same transaction as the migration itself, so this table never disagrees with the schema.
CREATE TABLE schema_version (
    version    INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    applied_at TEXT NOT NULL
) STRICT;
