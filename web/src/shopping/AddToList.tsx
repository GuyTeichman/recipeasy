import { type ReactNode, useRef, useState } from 'react';
import { scaleLabel } from '../recipe/format';
import { type AddedCopy, addToList, isStillOn, loadChosen, undoAdd, useLists } from './lists';
import { type Chosen, encodeChosen, MAX_CHOSEN } from './selection';

/** What the last press did: a copy added (`again`: beside another of the recipe), or why nothing was. */
type Outcome = (AddedCopy & { kind: 'added'; again: boolean }) | { kind: 'full' | 'undone' };

/**
 * A recipe page's buttons, with "Add to list" first: it puts the recipe on the shopping list across
 * recipes, at the scale shown, and says so in place, with Undo (#390). It goes by the list as it is:
 * once the copy it added has gone from there, in this tab or another, there is nothing to undo.
 */
export function AddToList({
  recipe,
  yieldUnit,
  offered,
  children,
}: {
  recipe: Chosen;
  yieldUnit: string | null;
  offered: boolean;
  /** The buttons after it. */
  children: ReactNode;
}) {
  const lists = useLists();
  const [last, setLast] = useState<Outcome | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const outcome = last?.kind === 'added' && !isStillOn(last, lists) ? null : last;
  const added = outcome?.kind === 'added' ? outcome : null;
  // Added just as it is shown: a second press, a double tap say, adds no second copy.
  const done = added !== null && encodeChosen(added.one) === encodeChosen(recipe);

  const add = () => {
    if (done) return;
    const again = loadChosen().some(
      ({ recipeId, variantId }) => recipeId === recipe.recipeId && variantId === recipe.variantId,
    );
    const copy = addToList(recipe);
    setLast(copy === null ? { kind: 'full' } : { ...copy, kind: 'added', again });
  };
  const undo = (copy: AddedCopy) => {
    undoAdd(copy);
    setLast({ kind: 'undone' });
    button.current?.focus();
  };

  let text = '';
  if (added !== null) {
    const { scale } = added.one;
    // Unscaled goes without saying, until the page shows another scale.
    const scaled =
      scale !== null ? `, scaled ${scaleLabel(scale, yieldUnit)}` : done ? '' : ', unscaled';
    text = `Added to the shopping list${scaled}.${added.again ? ' It was on the list already, and both are added up.' : ''}`;
  } else if (outcome?.kind === 'full') {
    text = `Not added: a shopping list holds at most ${MAX_CHOSEN} recipes. Remove one from it to make room.`;
  } else if (outcome?.kind === 'undone') {
    text = 'Taken off the shopping list again.';
  }
  return (
    <>
      <div className="recipe-actions">
        {offered && (
          <button
            type="button"
            className="button-link add-to-list"
            ref={button}
            aria-disabled={done || undefined}
            onClick={add}
          >
            {done ? 'Added' : 'Add to list'}
          </button>
        )}
        {children}
      </div>
      <div className={text === '' ? 'add-notice' : 'add-notice save-notice'}>
        {/* Always there, so that a screen reader hears it change. */}
        <p role="status">{text}</p>
        {added !== null && (
          <button type="button" className="text-button" onClick={() => undo(added)}>
            Undo
          </button>
        )}
      </div>
    </>
  );
}
