import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useMemo, useState } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router';
import {
  createIngredient,
  deleteIngredient,
  getGetIngredientQueryKey,
  getListIngredientsQueryKey,
  updateIngredient,
  useGetDerivedTagGuide,
  useGetIngredient,
  useListCategories,
} from '../api/generated/recipeasy';
import type { IngredientOut, IngredientReplace } from '../api/generated/recipeasy.schemas';
import { draftFromIngredient, emptyIngredientDraft } from '../ingredient-form/draft';
import { IngredientForm } from '../ingredient-form/IngredientForm';
import { sentence } from '../recipe-form/draft';
import { useUnsavedChangesWarning } from '../recipe-form/useUnsavedChangesWarning';

/** What the edit page says when it opens after a create. */
interface CreatedState {
  created: true;
}

/** The flag list and categories the form offers; both rarely change. */
function useFormLists() {
  const guide = useGetDerivedTagGuide({ query: { staleTime: Infinity } });
  const categories = useListCategories({ query: { staleTime: 60_000 } });
  return {
    flags: guide.data?.flags,
    flagsFailed: guide.isError,
    categories: categories.data,
  };
}

const allIngredients = (
  <p className="back">
    <Link to="/ingredients">All ingredients</Link>
  </p>
);

/** /ingredients/new: a blank ingredient; saving creates it and opens it. */
export function NewIngredientPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const lists = useFormLists();
  const initial = useMemo(() => emptyIngredientDraft(), []);
  const [dirty, setDirty] = useState(false);
  const allowLeaving = useUnsavedChangesWarning(dirty);

  const save = async (body: IngredientReplace) => {
    const created = await createIngredient(body);
    queryClient.setQueryData(getGetIngredientQueryKey(created.id), created);
    void queryClient.invalidateQueries({ queryKey: getListIngredientsQueryKey() });
    allowLeaving();
    const state: CreatedState = { created: true };
    void navigate(`/ingredients/${created.id}`, { state });
  };

  return (
    <>
      {allIngredients}
      <h1>New ingredient</h1>
      <IngredientForm
        {...lists}
        initial={initial}
        submitLabel="Create ingredient"
        onSubmit={save}
        onDirtyChange={setDirty}
        showRecipeEffects={false}
        cancel={
          <Link to="/ingredients" className="button-link">
            Cancel
          </Link>
        }
      />
    </>
  );
}

/** /ingredients/:ingredientId: the stored ingredient in the form; saving replaces it. */
export function EditIngredientPage() {
  const { ingredientId = '' } = useParams();
  const ingredient = useGetIngredient(ingredientId);

  // Opening another ingredient starts a fresh editor. Once loaded it stays, even if a later
  // background reload fails: swapping it for an error would throw away what is being typed.
  if (ingredient.data !== undefined)
    return <IngredientEditor key={ingredientId} stored={ingredient.data} />;
  if (ingredient.isError) {
    return ingredient.error.status === 404 ? (
      <>
        <h1>Ingredient not found</h1>
        <p>
          <Link to="/ingredients">All ingredients</Link>
        </p>
      </>
    ) : (
      <p role="alert" className="error">
        Could not load the ingredient. Check that the server is running, then reload.
      </p>
    );
  }
  return <p role="status">Loading ingredient…</p>;
}

function IngredientEditor({ stored }: { stored: IngredientOut }) {
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const lists = useFormLists();
  // The form starts from what was loaded, and again from what each save stored; later refetches
  // of the same ingredient don't reset what is being typed.
  const [saved, setSaved] = useState(() => ({ ingredient: stored, version: 0 }));
  const initial = useMemo(() => draftFromIngredient(saved.ingredient), [saved]);
  const [status, setStatus] = useState(() =>
    (location.state as CreatedState | null)?.created ? 'Ingredient created.' : '',
  );
  // Said once: the history entry is cleared, so a reload or coming back doesn't say it again.
  const carriesState = location.state !== null;
  useEffect(() => {
    if (carriesState) void navigate(location.pathname, { replace: true, state: null });
  }, [carriesState, navigate, location.pathname]);
  const [deleteError, setDeleteError] = useState('');
  const [dirty, setDirty] = useState(false);
  const allowLeaving = useUnsavedChangesWarning(dirty);
  const id = stored.id;

  const save = async (body: IngredientReplace) => {
    setStatus('');
    const result = await updateIngredient(id, body);
    queryClient.setQueryData(getGetIngredientQueryKey(id), result);
    // Recipes using it now have new grams, tags or search rows: every cached view may be stale.
    // They reload in the background; the save is done once the server has answered.
    void queryClient.invalidateQueries();
    const filledIn =
      body.flags.animal_derived === undefined && result.flags.animal_derived === true;
    setSaved((current) => ({ ingredient: result, version: current.version + 1 }));
    setStatus(filledIn ? 'Saved. Animal-derived was recorded as yes.' : 'Saved.');
  };

  const remove = async () => {
    if (!window.confirm(`Delete ${saved.ingredient.name}? This cannot be undone.`)) return;
    setDeleteError('');
    try {
      await deleteIngredient(id);
    } catch (error) {
      const { info } = (error ?? {}) as { info?: { detail?: unknown } };
      // A recipe or a variant still using it: the server says which, so say it as it does.
      setDeleteError(
        typeof info?.detail === 'string'
          ? `Could not delete: ${sentence(info.detail)}`
          : 'Could not delete the ingredient. Check that the server is running, then try again.',
      );
      return;
    }
    queryClient.removeQueries({ queryKey: getGetIngredientQueryKey(id) });
    await queryClient.invalidateQueries({ queryKey: getListIngredientsQueryKey() });
    allowLeaving();
    void navigate('/ingredients');
  };

  return (
    <>
      {allIngredients}
      <h1 dir="auto">{saved.ingredient.name}</h1>
      <p role="status" className="save-status">
        {status}
      </p>
      <IngredientForm
        {...lists}
        key={saved.version}
        initial={initial}
        submitLabel="Save changes"
        onSubmit={save}
        onDirtyChange={setDirty}
        showRecipeEffects
        cancel={
          <Link to="/ingredients" className="button-link">
            Back
          </Link>
        }
      />
      <section className="form-section danger-zone" aria-labelledby="delete-heading">
        <h2 id="delete-heading">Delete</h2>
        <p className="field-hint">
          An ingredient a recipe or a variant uses cannot be deleted: remove it from them first.
        </p>
        {deleteError && (
          <p role="alert" className="inline-error">
            {deleteError}
          </p>
        )}
        <button type="button" className="button-link" onClick={() => void remove()}>
          Delete ingredient
        </button>
      </section>
    </>
  );
}
