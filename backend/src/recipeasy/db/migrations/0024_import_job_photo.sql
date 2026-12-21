-- A photo added while reviewing an import (#220), before its recipe exists.
--
-- The job owns the file while it is in review, as `recipe.photo` is owned by its recipe: the server names it
-- (`recipeasy.photos`), and the app deletes a replaced or discarded file only after the change has committed.
-- Saving the import moves the path to the new recipe's `photo` and clears it here in the same transaction, so a
-- saved job never holds one; discarding the job hands it back to be deleted. The start-up sweep and a backup keep
-- it through `recipes.photo_paths`. Import jobs are not exported, so the export format is unchanged.
--
-- Existing data loads unchanged: this adds a nullable column and an index, and every job reads NULL.

ALTER TABLE import_job ADD COLUMN photo TEXT CHECK (
  photo IS NULL OR (
    status = 'review'
    AND substr(photo, 1, 7) = 'photos/'
    AND length(photo) BETWEEN 43 AND 44
    AND substr(photo, 8, 32) NOT GLOB '*[^0-9a-f]*'
    AND substr(photo, 40) IN ('.jpg', '.png', '.webp')
  )
);

-- One owner per file: discarding one import's photo can never pull it from under another.
CREATE UNIQUE INDEX import_job_photo ON import_job(photo) WHERE photo IS NOT NULL;
