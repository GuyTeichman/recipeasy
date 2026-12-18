-- Contents complete (#132): whether everything a resolved recipe holds is written down, for exclusions.
--
-- Existing data loads unchanged: no row the cook entered is changed or removed.
-- - `contents_complete` is 1 when every recipe in the row's tree has at least one line and every sub-recipe
--   line resolved (`domain.resolved._contents_known`, the rule that already caps derived tags at unknown).
--   An exclusion ("without hazelnuts") claims something is absent, so it needs this: lines beside an empty
--   sub-recipe are not the whole recipe.
-- - The default 0 is the safe direction: a row written without it fails exclusions rather than passing them.
--   A problem row (unreadable, unresolvable) is never complete: its contents were never read.
-- - The resolved rows are derived data (0009). They are cleared here, children first (the runner turns
--   foreign keys off while migrating, so ON DELETE CASCADE does not fire), and the first start-up builds them
--   again (`resolved_meta.build_version` set to 0).

DELETE FROM resolved_derived_tag;
DELETE FROM resolved_tag;
DELETE FROM resolved_ingredient;
DELETE FROM resolved_recipe;
UPDATE resolved_meta SET build_version = 0;

ALTER TABLE resolved_recipe ADD COLUMN contents_complete INTEGER NOT NULL DEFAULT 0
  CHECK (contents_complete IN (0, 1))
  CHECK (problem IS NULL OR contents_complete = 0);
