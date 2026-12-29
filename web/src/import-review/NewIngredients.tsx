import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { getIngredient, updateIngredient } from '../api/generated/recipeasy';
import type { CategoryOut, FlagOut, IngredientOut } from '../api/generated/recipeasy.schemas';
import {
  draftFromIngredient,
  FORM_ERROR,
  ingredientRequest,
  ingredientSaveErrors,
  validateIngredient,
  type FieldErrors,
  type IngredientDraft,
} from '../ingredient-form/draft';
import { CategoryOptions, FlagChoice } from '../ingredient-form/FlagFields';
import { flagRowsOf, useFlagPicks } from '../ingredient-form/useFlagPicks';
import type { SavedState } from '../pages/RecipeViewPage';
import { useUnsavedChangesWarning } from '../recipe-form/useUnsavedChangesWarning';
import { featuredFlags, shownFlags } from './needingDetails';

/** One ingredient's card: what it was loaded as, what is typed, and what came of saving it. */
interface Card {
  stored: IngredientOut;
  initial: IngredientDraft;
  draft: IngredientDraft;
  errors: FieldErrors;
  saved: boolean;
  /** Given a category or a flag elsewhere since the step opened: left as it is. */
  elsewhere: boolean;
}

const changed = (card: Card) =>
  JSON.stringify(ingredientRequest(card.draft)) !== JSON.stringify(ingredientRequest(card.initial));

/**
 * "New ingredients" (#532): after an import is saved, a short form for each ingredient the recipe
 * uses that has no category and no recorded flag, category first. Each is saved as the ingredient
 * page saves it (the full PUT, the same rules), which also works out the recipe's diet tags again.
 * Optional: the recipe is saved already, and skipping loses nothing.
 */
export function NewIngredients({
  ingredients,
  recipeId,
  title,
  saved: savedState,
  flags,
  flagsFailed,
  categories,
}: {
  ingredients: readonly IngredientOut[];
  recipeId: string;
  /** The saved recipe's title, once known. */
  title: string | undefined;
  /** What the recipe page says on opening, as the save left it. */
  saved: SavedState | null;
  flags: FlagOut[] | undefined;
  flagsFailed: boolean;
  categories: CategoryOut[] | undefined;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [cards, setCards] = useState<Card[]>(() =>
    ingredients.map((stored) => {
      const initial = draftFromIngredient(stored);
      return { stored, initial, draft: initial, errors: {}, saved: false, elsewhere: false };
    }),
  );
  const [saving, setSaving] = useState(false);
  const dirty = cards.some((card) => !card.saved && changed(card));
  const allowLeaving = useUnsavedChangesWarning(dirty);

  const update = (id: string, change: (card: Card) => Card) =>
    setCards((was) => was.map((card) => (card.stored.id === id ? change(card) : card)));

  const openRecipe = () => {
    allowLeaving();
    const state: SavedState = savedState ?? { recipeId, overused: [] };
    void navigate(`/recipes/${recipeId}`, { replace: true, state });
  };

  /** Save each card that changed, one at a time; one refused keeps its error, the others are kept. */
  const save = async () => {
    setSaving(true);
    let failed = false;
    let any = false;
    for (const card of cards) {
      if (card.saved || card.elsewhere || !changed(card)) continue;
      const id = card.stored.id;
      // Only the category and flags are the step's: put onto the ingredient as it is now, so a change
      // made elsewhere since the step opened (a name, a weight) is kept rather than written over.
      let sent = card.draft;
      try {
        const now = await getIngredient(id);
        if (now.category_id !== null || Object.keys(now.flags).length > 0) {
          // Filled in elsewhere meanwhile: never written over with what was picked here.
          failed = true;
          update(id, (was) => ({ ...was, errors: {}, elsewhere: true }));
          continue;
        }
        sent = {
          ...draftFromIngredient(now),
          categoryId: card.draft.categoryId,
          flags: card.draft.flags,
          depends: card.draft.depends,
        };
        const found = validateIngredient(sent);
        if (Object.keys(found).length > 0) {
          failed = true;
          update(id, (was) => ({ ...was, errors: found }));
          continue;
        }
        const result = await updateIngredient(id, ingredientRequest(sent));
        any = true;
        const draft = draftFromIngredient(result);
        update(id, (was) => ({
          ...was,
          stored: result,
          initial: draft,
          draft,
          errors: {},
          saved: true,
        }));
      } catch (error) {
        failed = true;
        update(id, (was) => ({ ...was, errors: ingredientSaveErrors(error, sent) }));
      }
    }
    // The recipes using them now have other diet tags: every cached view may be stale.
    if (any) void queryClient.invalidateQueries();
    setSaving(false);
    if (!failed) openRecipe();
  };

  const these = cards.length === 1 ? 'this' : 'these';
  return (
    <div className="recipe-form new-ingredients">
      <p className="back">
        <Link to="/imports">All imports</Link>
      </p>
      <h1>New ingredients</h1>
      <p className="notice notice-warning" role="status">
        {title === undefined ? (
          'Saved.'
        ) : (
          <>
            Saved as <b dir="auto">{title}</b>.
          </>
        )}{' '}
        Filling {these} in is optional. Left empty, the recipe’s diet tags read “unknown”.
      </p>
      {flags === undefined &&
        (flagsFailed ? (
          <p role="alert" className="notice notice-error">
            Could not load the list of flags. Reload to try again, or skip and fill them in on the
            ingredient’s page later.
          </p>
        ) : (
          <p role="status">Loading flags…</p>
        ))}
      <ul className="new-ingredient-list">
        {cards.map((card) => (
          <NewIngredientCard
            key={card.stored.id}
            card={card}
            flags={flags}
            categories={categories}
            disabled={saving}
            onChange={(draft, ...paths) =>
              update(card.stored.id, (was) => ({
                ...was,
                draft,
                errors: Object.fromEntries(
                  Object.entries(was.errors).filter(
                    ([key]) => key !== FORM_ERROR && !paths.includes(key),
                  ),
                ),
              }))
            }
          />
        ))}
      </ul>
      <div className="form-actions">
        <button
          type="button"
          className="button primary"
          disabled={saving}
          onClick={() => void save()}
        >
          {saving ? 'Saving…' : 'Save details'}
        </button>
        <button className="button" type="button" disabled={saving} onClick={openRecipe}>
          Skip, open the recipe
        </button>
      </div>
    </div>
  );
}

function NewIngredientCard({
  card,
  flags,
  categories,
  disabled,
  onChange,
}: {
  card: Card;
  flags: FlagOut[] | undefined;
  categories: CategoryOut[] | undefined;
  disabled: boolean;
  /** The draft as changed, and the paths whose errors it settles. */
  onChange: (draft: IngredientDraft, ...paths: string[]) => void;
}) {
  const id = `new-${card.stored.id}`;
  const { draft, errors } = card;
  const { prefilled, pickCategory, chooseFlag } = useFlagPicks(categories);
  // The flags shown unfolded, chosen afresh at each category pick so none moves while being set.
  const [featured, setFeatured] = useState<string[]>([]);
  const [open, setOpen] = useState(false);
  const rows = flagRowsOf(flags, draft.flags);
  const { shown, folded } = shownFlags(rows, featured, draft.flags);
  const recorded = folded.filter((flag) => flag.key in draft.flags).length;
  const foldedError = folded.some((flag) => `flags.${flag.key}` in errors);
  // What has no input here (a name another ingredient took meanwhile) is said on the card.
  const elsewhere = Object.entries(errors)
    .filter(([key]) => key !== 'category_id' && !key.startsWith('flags.'))
    .map(([, message]) => message);

  const flagChoice = (flag: FlagOut) => (
    <FlagChoice
      key={flag.key}
      id={`${id}-flags-${flag.key}`}
      flag={flag}
      flags={draft.flags}
      depends={draft.depends}
      rows={rows}
      error={errors[`flags.${flag.key}`]}
      onChoose={(value) =>
        onChange(chooseFlag(draft, flag.key, value), `flags.${flag.key}`, 'flags.animal_derived')
      }
    />
  );

  return (
    <li className="edit-item new-ingredient" aria-labelledby={`${id}-name`}>
      <h2 id={`${id}-name`} dir="auto">
        {card.stored.name}
        {!card.saved && !card.elsewhere && draft.categoryId === null && (
          <span className="summary-hint"> · choose a category</span>
        )}
      </h2>
      {card.saved && (
        <p className="save-status" role="status">
          Saved.
        </p>
      )}
      {card.elsewhere && (
        <p className="save-status" role="status">
          Already filled in elsewhere.
        </p>
      )}
      {elsewhere.length > 0 && (
        <p role="alert" className="notice notice-error">
          {elsewhere.join(' ')}
        </p>
      )}
      <fieldset className="form-body" disabled={disabled || card.saved || card.elsewhere}>
        <div className="field">
          <label htmlFor={`${id}-category`}>Category</label>
          <select
            id={`${id}-category`}
            aria-invalid={'category_id' in errors || undefined}
            aria-describedby={'category_id' in errors ? `${id}-category-error` : undefined}
            value={draft.categoryId ?? ''}
            onChange={(event) => {
              const picked = pickCategory(draft, event.target.value || null);
              setFeatured(
                picked.draft.categoryId === null ? [] : featuredFlags(rows, picked.draft.flags),
              );
              onChange(
                picked.draft,
                'category_id',
                ...picked.implied.map((key) => `flags.${key}`),
                'flags.animal_derived',
              );
            }}
          >
            <CategoryOptions value={draft.categoryId} categories={categories} />
          </select>
          {errors.category_id && (
            <span id={`${id}-category-error`} className="field-error">
              {errors.category_id}
            </span>
          )}
        </div>
        {prefilled.length > 0 && (
          <p role="status" className="field-hint">
            Filled in from the category: check and change if needed.
          </p>
        )}
        {shown.length > 0 && <div className="flag-edit-list">{shown.map(flagChoice)}</div>}
        {folded.length > 0 && (
          <details
            className="more-details"
            open={open || foldedError}
            onToggle={(event) => setOpen(event.currentTarget.open)}
          >
            <summary>
              {shown.length > 0
                ? `${folded.length} more ${folded.length === 1 ? 'flag' : 'flags'}`
                : 'Diet and allergen flags'}
              <span className="summary-hint">
                {' '}
                · {recorded} filled in, {folded.length - recorded} unknown
              </span>
            </summary>
            <div className="flag-edit-list">{folded.map(flagChoice)}</div>
          </details>
        )}
      </fieldset>
    </li>
  );
}
