-- A variant's own photo of the finished dish (#176).
--
-- The variant row owns the file, as `recipe.photo` is owned by its recipe: the server names it (`recipeasy.photos`),
-- and the app deletes the old file only after the row's change has committed. It is a column beside `name`, not a
-- patch operation, so the patch format (ADR-0003) is unchanged: setting or removing it never rewrites `operations`,
-- even of a variant whose patch a newer Recipeasy wrote. NULL: the variant shows its base's photo.
--
-- Existing data loads unchanged: this adds a nullable column and an index, and every variant reads NULL.

ALTER TABLE variant ADD COLUMN photo TEXT CHECK (
  photo IS NULL OR (
    substr(photo, 1, 7) = 'photos/'
    AND length(photo) BETWEEN 43 AND 44
    AND substr(photo, 8, 32) NOT GLOB '*[^0-9a-f]*'
    AND substr(photo, 40) IN ('.jpg', '.png', '.webp')
  )
);

-- One owner per file: deleting one variant's photo can never pull it from under another.
CREATE UNIQUE INDEX variant_photo ON variant(photo) WHERE photo IS NOT NULL;
