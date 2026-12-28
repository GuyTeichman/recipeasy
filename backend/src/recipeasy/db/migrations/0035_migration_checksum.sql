-- A checksum of each applied migration's file (#371), so an edit to a migration that has already run is noticed.
-- SHA-256 in lowercase hex of the file's text with LF line endings and no BOM, so a Windows and a Linux checkout agree.
-- The runner fills it: with its row for every migration applied from here on, and at start-up for the rows applied
-- before this column existed, from the files as they are then. NULL only until that first start.
ALTER TABLE schema_version ADD COLUMN checksum TEXT
    CHECK (checksum IS NULL OR (length(checksum) = 64 AND checksum NOT GLOB '*[^0-9a-f]*'));
