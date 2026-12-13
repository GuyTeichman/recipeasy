import { useQueryClient } from '@tanstack/react-query';
import { type ReactNode, useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import {
  createRecipe,
  readQuantityText,
  updateRecipe,
  useGetRecipe,
  useListRecipes,
  useListUnits,
} from '../api/generated/recipeasy';
import type { RecipeOut, RecipeReplace, UnitOut } from '../api/generated/recipeasy.schemas';
import {
  draftFromRecipe,
  emptyDraft,
  type RecipeDraft,
  type StepDraft,
} from '../recipe-form/draft';
import { PhotoAfterSaving, PhotoEditor } from '../recipe-form/PhotoEditor';
import { StepPhotoEditor, StepPhotosAfterSaving } from '../recipe-form/StepPhotoEditor';
import { RecipeForm } from '../recipe-form/RecipeForm';
import { useCatalogue } from '../recipe-form/useCatalogue';
import { useUnsavedChangesWarning } from '../recipe-form/useUnsavedChangesWarning';
import type { SavedState } from './RecipeViewPage';

const NO_UNITS: UnitOut[] = [];

/** The server's reading of typed amount text, for the form's "will not scale" note. */
const readQuantity = (text: string, subRecipe: boolean) =>
  readQuantityText({ text, sub_recipe: subRecipe });

const afterSaving = () => <StepPhotosAfterSaving />;

/** What the saved recipe's method uses more than all of, by name: "the wholemeal flour", "step 2". */
function overused(saved: RecipeOut): string[] {
  return saved.warnings
    .filter((flag) => flag.reason === 'portion_overused')
    .map((flag) => {
      if (flag.target === 'step') {
        return `step ${saved.steps.findIndex((step) => step.id === flag.target_id) + 1}`;
      }
      const line = saved.lines.find((l) => l.id === flag.target_id);
      return `the ${line?.ingredient_name ?? 'sub-recipe'}`;
    });
}

const removeStepQuestion = (stepNumber: number, photos: number) =>
  `Remove step ${stepNumber}? ${
    photos === 1 ? 'Its photo' : `Its ${photos} photos`
  } will be deleted when you save.`;

/** /recipes/new: a blank form; saving creates the recipe and opens it. */
export function NewRecipePage() {
  const initial = useMemo(() => emptyDraft(), []);
  return (
    <RecipeEditor
      heading="New recipe"
      initial={initial}
      submitLabel="Create recipe"
      cancelTo="/"
      photo={<PhotoAfterSaving />}
      stepPhotos={afterSaving}
      save={(body) => createRecipe(body)}
    />
  );
}

/** /recipes/:recipeId/edit: the stored recipe in the form; saving replaces it and opens it. */
export function EditRecipePage() {
  const { recipeId = '' } = useParams();
  const recipe = useGetRecipe(recipeId);
  // Sub-recipe lines carry only an id; the recipe list gives their titles.
  const recipes = useListRecipes();
  const initial = useMemo(
    () =>
      recipe.data && !recipes.isPending
        ? draftFromRecipe(recipe.data, new Map((recipes.data ?? []).map((r) => [r.id, r.title])))
        : null,
    [recipe.data, recipes.isPending, recipes.data],
  );

  if (recipe.isError) {
    return recipe.error.status === 404 ? (
      <>
        <h1>Recipe not found</h1>
        <p>
          <Link to="/">All recipes</Link>
        </p>
      </>
    ) : (
      <p role="alert" className="error">
        Could not load the recipe. Check that the server is running, then reload.
      </p>
    );
  }
  if (initial === null || recipe.data === undefined) return <p role="status">Loading recipe…</p>;
  return (
    <RecipeEditor
      // Opening another recipe's editor starts a fresh form.
      key={recipeId}
      heading={`Edit ${recipe.data.title}`}
      initial={initial}
      submitLabel="Save changes"
      cancelTo={`/recipes/${recipeId}`}
      excludeRecipeId={recipeId}
      photo={
        <PhotoEditor recipeId={recipeId} title={recipe.data.title} url={recipe.data.photo_url} />
      }
      confirmRemoveStep={(step, stepNumber) => {
        // Its photos go with it when the edit is saved; say so, as removing one photo does.
        const count = recipe.data.steps.find((s) => s.id === step.id)?.photos.length ?? 0;
        return count === 0 || window.confirm(removeStepQuestion(stepNumber, count));
      }}
      stepPhotos={(step, stepNumber) => {
        // Only a step the server holds can take photos; a step added in this edit is not saved yet.
        const stored = recipe.data.steps.find((s) => s.id === step.id);
        return stored === undefined ? (
          afterSaving()
        ) : (
          <StepPhotoEditor
            recipeId={recipeId}
            stepId={stored.id}
            stepNumber={stepNumber}
            photos={stored.photos}
          />
        );
      }}
      save={(body) => updateRecipe(recipeId, body)}
    />
  );
}

function RecipeEditor({
  heading,
  initial,
  submitLabel,
  cancelTo,
  excludeRecipeId,
  photo,
  stepPhotos,
  confirmRemoveStep,
  save,
}: {
  heading: string;
  initial: RecipeDraft;
  submitLabel: string;
  cancelTo: string;
  excludeRecipeId?: string;
  /** The photo section: outside the form, since a photo is saved on its own. */
  photo: ReactNode;
  /** Each step's photo area, saved on its own like the recipe photo. */
  stepPhotos: (step: StepDraft, stepNumber: number) => ReactNode;
  confirmRemoveStep?: (step: StepDraft, stepNumber: number) => boolean;
  save: (body: RecipeReplace) => Promise<RecipeOut>;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const units = useListUnits({ query: { staleTime: Infinity } });
  const catalogue = useCatalogue(excludeRecipeId);
  const [dirty, setDirty] = useState(false);
  const allowLeaving = useUnsavedChangesWarning(dirty);

  if (units.isPending) return <p role="status">Loading…</p>;

  const onSubmit = async (body: RecipeReplace) => {
    const saved = await save(body);
    // Every list, view and scaled view of recipes may now be out of date.
    await queryClient.invalidateQueries();
    allowLeaving();
    // Flagged on save, not refused: the saved recipe says so once, as it opens.
    const state: SavedState = { overused: overused(saved) };
    navigate(`/recipes/${saved.id}`, { state });
  };

  return (
    <>
      <p className="back">
        <Link to={cancelTo}>{excludeRecipeId ? 'Back to the recipe' : 'All recipes'}</Link>
      </p>
      <h1>{heading}</h1>
      {units.isError && (
        <p role="alert" className="inline-error">
          Could not load the list of units: type units by hand, or reload to try again.
        </p>
      )}
      {photo}
      <RecipeForm
        initial={initial}
        units={units.data ?? NO_UNITS}
        catalogue={catalogue}
        readQuantity={readQuantity}
        onSubmit={onSubmit}
        submitLabel={submitLabel}
        onDirtyChange={setDirty}
        stepPhotos={stepPhotos}
        confirmRemoveStep={confirmRemoveStep}
        cancel={
          <Link to={cancelTo} className="button-link">
            Cancel
          </Link>
        }
      />
    </>
  );
}
