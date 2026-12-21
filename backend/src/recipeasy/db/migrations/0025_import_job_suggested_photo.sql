-- A photo suggested for an import in review (#220): cut from its original where the model saw the dish (a photo,
-- or a PDF page that is one image), or fetched from the photo a web page names. Only ever offered: the cook accepts
-- it, which moves it to `photo` (0024), or dismisses it.
--
-- The job owns the file as it owns `photo`: stored by the server under photos/, deleted only after the change that
-- dropped it has committed, and kept by the start-up sweep and a backup through `recipes.photo_paths`. Saving or
-- discarding the job deletes a suggestion never accepted. `suggested_photo_note` says, in a line, why a page's photo
-- could not be offered. Import jobs are not exported, so the export format is unchanged.
--
-- Existing data loads unchanged: this adds two nullable columns and an index, and every job reads NULL.

ALTER TABLE import_job ADD COLUMN suggested_photo TEXT CHECK (
  suggested_photo IS NULL OR (
    status = 'review'
    AND substr(suggested_photo, 1, 7) = 'photos/'
    AND length(suggested_photo) BETWEEN 43 AND 44
    AND substr(suggested_photo, 8, 32) NOT GLOB '*[^0-9a-f]*'
    AND substr(suggested_photo, 40) IN ('.jpg', '.png', '.webp')
    AND suggested_photo IS NOT photo
  )
);

ALTER TABLE import_job ADD COLUMN suggested_photo_note TEXT CHECK (
  suggested_photo_note IS NULL OR (status = 'review' AND length(suggested_photo_note) BETWEEN 1 AND 500)
);

-- One owner per file: dismissing one import's suggestion can never pull it from under another.
CREATE UNIQUE INDEX import_job_suggested_photo ON import_job(suggested_photo) WHERE suggested_photo IS NOT NULL;
