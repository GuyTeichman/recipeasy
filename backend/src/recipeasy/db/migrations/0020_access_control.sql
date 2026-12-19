-- Access control (#47): the accounts the owner creates, and their signed-in sessions.
--
-- While `app_user` is empty the app needs no sign-in, as before; the first owner is created only on the server's own
-- terminal (`recipeasy-user add --owner`), never over the network. Only hashes are stored: an argon2id hash of each
-- password, and the sha256 of each session token, so a copied database or backup can't be replayed as a session.
-- Neither table is exported (#49): accounts belong to one install, and an export is meant to be shared or restored
-- anywhere. Backups (#48) copy the whole database, hashes included.
--
-- Existing data loads unchanged: this only adds tables.

CREATE TABLE app_user (
  id                  TEXT PRIMARY KEY CHECK (length(id) = 36 AND id = lower(id)),
  username            TEXT NOT NULL CHECK (trim(username) <> '' AND length(username) <= 64),
  -- The name key of the username, so `Dana` and `dana ` are one account.
  username_key        TEXT NOT NULL UNIQUE CHECK (username_key <> ''),
  password_hash       TEXT NOT NULL CHECK (password_hash GLOB '$argon2id$*'),
  role                TEXT NOT NULL CHECK (role IN ('owner', 'reader')),
  disabled            INTEGER NOT NULL DEFAULT 0 CHECK (disabled IN (0, 1)),
  created_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  updated_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  password_changed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
) STRICT;

CREATE TABLE user_session (
  -- sha256 of the cookie's token, in hex. The token itself is never stored.
  token_hash   TEXT PRIMARY KEY CHECK (length(token_hash) = 64 AND token_hash NOT GLOB '*[^0-9a-f]*'),
  user_id      TEXT NOT NULL REFERENCES app_user (id) ON DELETE CASCADE,
  -- 32 random bytes, base64url: the X-CSRF-Token every write of this session must carry.
  csrf_token   TEXT NOT NULL CHECK (length(csrf_token) = 43),
  created_at   TEXT NOT NULL,
  last_seen_at TEXT NOT NULL,
  -- 30 days after it was last used, and never more than 180 days after it began.
  expires_at   TEXT NOT NULL,
  -- For the owner's list of sessions only ("Firefox on Android"); never used to decide anything.
  user_agent   TEXT CHECK (length(user_agent) <= 300)
) STRICT;

CREATE INDEX user_session_user ON user_session (user_id);
