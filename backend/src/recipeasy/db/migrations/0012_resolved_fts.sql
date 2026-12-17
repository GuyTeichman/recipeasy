-- Full-text search (#36): the text each resolved recipe indexes, and an FTS5 index over it.
--
-- Existing data loads unchanged: no row the cook entered is changed or removed.
-- - The five search columns hold normalised text (`domain.search.normalise`: casefolded, marks and
--   format characters dropped), written by the rebuild; the index reads them from `resolved_recipe`
--   (an external-content table), so the text is stored once.
-- - unicode61 splits words (letters and digits of any script); `remove_diacritics 2` is a second guard,
--   since the text arrives with its marks already dropped. Queries are prefix matches of quoted words.
-- - Three triggers keep the index in step with every insert, delete and update of `resolved_recipe`,
--   including rows a cascade deletes, so it cannot drift from the table.
-- - The resolved rows are derived data (0009). They are cleared here, children first (the runner turns
--   foreign keys off while migrating, so ON DELETE CASCADE does not fire), so the index starts empty and
--   matching the table; the first start-up builds them again (`resolved_meta.build_version` set to 0).

DELETE FROM resolved_derived_tag;
DELETE FROM resolved_tag;
DELETE FROM resolved_ingredient;
DELETE FROM resolved_recipe;
UPDATE resolved_meta SET build_version = 0;

ALTER TABLE resolved_recipe ADD COLUMN search_title TEXT NOT NULL DEFAULT '';        -- title and variant name
ALTER TABLE resolved_recipe ADD COLUMN search_tags TEXT NOT NULL DEFAULT '';         -- manual tag names
ALTER TABLE resolved_recipe ADD COLUMN search_ingredients TEXT NOT NULL DEFAULT '';  -- the whole tree's
ALTER TABLE resolved_recipe ADD COLUMN search_notes TEXT NOT NULL DEFAULT '';        -- description and notes
ALTER TABLE resolved_recipe ADD COLUMN search_steps TEXT NOT NULL DEFAULT '';        -- its own steps

-- Column order is the ranking weights' order (`domain.search.COLUMN_WEIGHTS`).
CREATE VIRTUAL TABLE resolved_fts USING fts5(
  search_title, search_tags, search_ingredients, search_notes, search_steps,
  content = 'resolved_recipe', content_rowid = 'id',
  tokenize = 'unicode61 remove_diacritics 2'
);

CREATE TRIGGER resolved_fts_insert AFTER INSERT ON resolved_recipe BEGIN
  INSERT INTO resolved_fts (rowid, search_title, search_tags, search_ingredients, search_notes, search_steps)
  VALUES (new.id, new.search_title, new.search_tags, new.search_ingredients, new.search_notes, new.search_steps);
END;

CREATE TRIGGER resolved_fts_delete AFTER DELETE ON resolved_recipe BEGIN
  INSERT INTO resolved_fts (resolved_fts, rowid, search_title, search_tags, search_ingredients, search_notes,
    search_steps)
  VALUES ('delete', old.id, old.search_title, old.search_tags, old.search_ingredients, old.search_notes,
    old.search_steps);
END;

CREATE TRIGGER resolved_fts_update AFTER UPDATE ON resolved_recipe BEGIN
  INSERT INTO resolved_fts (resolved_fts, rowid, search_title, search_tags, search_ingredients, search_notes,
    search_steps)
  VALUES ('delete', old.id, old.search_title, old.search_tags, old.search_ingredients, old.search_notes,
    old.search_steps);
  INSERT INTO resolved_fts (rowid, search_title, search_tags, search_ingredients, search_notes, search_steps)
  VALUES (new.id, new.search_title, new.search_tags, new.search_ingredients, new.search_notes, new.search_steps);
END;
