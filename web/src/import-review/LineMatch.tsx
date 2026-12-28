import { type KeyboardEvent, useLayoutEffect, useRef, useState } from 'react';
import { Link } from 'react-router';
import { createFailure } from '../recipe-form/createFailure';
import type { LineDraft, LineItem } from '../recipe-form/draft';
import type { Catalogue } from '../recipe-form/IngredientPicker';
import { isolated } from '../text';
import { type ImportedLine, type RecipeOffer, tied } from './review';

/**
 * An imported line's match: the line as written, what it matched, and while nothing is picked, the
 * candidates to pick with one tap and the new ingredient it proposes, created only on request.
 */
export function LineMatch({
  line,
  imported,
  choose,
  catalogue,
  alias,
  remembered,
  aliasError,
  toggleRemember,
}: {
  line: LineDraft;
  imported: ImportedLine;
  choose: (item: LineItem) => void;
  catalogue: Catalogue;
  /** The line's name to offer as an alias of the ingredient picked for it, if any (#177). */
  alias: string | null;
  remembered: boolean;
  aliasError: string | null;
  toggleRemember: () => void;
}) {
  const name = imported.name ?? imported.text;
  // A candidate's button goes once it is picked: focus moves to what the line now says.
  const status = useRef<HTMLParagraphElement>(null);
  const pickedHere = useRef(false);
  useLayoutEffect(() => {
    if (!pickedHere.current || line.item === null) return;
    pickedHere.current = false;
    status.current?.focus();
  });
  const pick = (item: LineItem) => {
    pickedHere.current = true;
    choose(item);
  };
  return (
    <div className="line-match">
      <p>
        <span className="muted">As written: </span>
        <span className="as-written" dir="auto">
          {imported.text}
        </span>
      </p>
      {line.item === null ? (
        <>
          {imported.recipeOffers.length > 0 && (
            <RecipeOffers name={name} offers={imported.recipeOffers} pick={pick} />
          )}
          {imported.unparsed ? (
            <p>Not read: fill in the amount and the ingredient from the line as written.</p>
          ) : imported.candidates.length === 0 ? (
            <p className="muted">No ingredient in the catalogue by that name, or one like it.</p>
          ) : tied(imported.candidates) ? (
            <p>
              “{isolated(name)}” matches each of these equally once spelling is set aside (case,
              accents, punctuation, plurals, or words such as “chopped” or “large”), so none was
              picked for you:
            </p>
          ) : (
            <p>No ingredient by that name. Similar ones, most alike first:</p>
          )}
          {imported.candidates.length > 0 && (
            <ul className="candidates" aria-label={`Ingredients for “${isolated(name)}”`}>
              {imported.candidates.map((candidate) => (
                <li key={candidate.id}>
                  <button
                    className="button"
                    type="button"
                    onClick={() =>
                      pick({ kind: 'ingredient', id: candidate.id, name: candidate.name })
                    }
                  >
                    {/* One child: the button is a flex box, which drops the spaces between its children. */}
                    <span>
                      <bdi>{candidate.name}</bdi>
                      {candidate.score < 1 && (
                        <>
                          {' '}
                          <span className="muted">
                            · {Math.floor(candidate.score * 100)}% alike
                          </span>
                        </>
                      )}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {imported.newIngredientName !== null && (
            <NewIngredient
              lineKey={line.key}
              proposed={imported.newIngredientName}
              catalogue={catalogue}
              choose={pick}
            />
          )}
        </>
      ) : line.item.kind === 'ingredient' && line.item.id === imported.matchedId ? (
        <p className="muted">Matched by the import.</p>
      ) : (
        <>
          <p ref={status} tabIndex={-1} className="muted">
            Picked by you.
          </p>
          <AliasOffer
            name={line.item.name}
            alias={alias}
            remembered={remembered}
            error={aliasError}
            toggle={toggleRemember}
          />
        </>
      )}
    </div>
  );
}

/** Offers to remember the line's name as an alias of the ingredient the cook picked for it (#177). */
export function AliasOffer({
  name,
  alias,
  remembered,
  error,
  toggle,
}: {
  /** The ingredient's. */
  name: string;
  alias: string | null;
  remembered: boolean;
  error: string | null;
  toggle: () => void;
}) {
  if (alias === null) return null;
  return (
    <>
      {/* Off by default: a name is learnt only when the cook says so. */}
      <label className="remember-alias">
        <input type="checkbox" checked={remembered} onChange={toggle} />
        Remember “{isolated(alias)}” as {isolated(name)}
      </label>
      {remembered && error === null && (
        <p className="field-hint">
          Saved as an alias of {isolated(name)} when the recipe is saved, so a later import matches
          it.
        </p>
      )}
      {error !== null && (
        <p role="alert" className="notice notice-error">
          {error}
        </p>
      )}
    </>
  );
}

/**
 * The recipes a line's name may be, offered and never picked for the cook: a saved recipe is picked
 * with one tap; another import still in review cannot be used until it is saved, so it opens in a
 * new tab, with a word on saving it first. Once saved there, reloading this page offers its recipe.
 */
export function RecipeOffers({
  name,
  offers,
  pick,
  disabled = false,
}: {
  name: string;
  offers: readonly RecipeOffer[];
  pick: (item: LineItem) => void;
  disabled?: boolean;
}) {
  const anyDraft = offers.some((offer) => offer.kind === 'import');
  return (
    <>
      <p>A recipe by that name, to use as this line’s sub-recipe:</p>
      <ul className="candidates" aria-label={`Recipes for “${isolated(name)}”`}>
        {offers.map((offer) =>
          offer.kind === 'recipe' ? (
            <li key={`r-${offer.id}`}>
              <button
                className="button"
                type="button"
                disabled={disabled}
                onClick={() => pick({ kind: 'recipe', id: offer.id, name: offer.title })}
              >
                <bdi>{offer.title}</bdi>
              </button>
            </li>
          ) : (
            <li key={`i-${offer.id}`}>
              <Link to={`/imports/${offer.id}`} dir="auto" target="_blank" rel="noopener">
                {offer.title}
              </Link>{' '}
              <span className="muted">— still a draft: save it first</span>
            </li>
          ),
        )}
      </ul>
      {anyDraft && (
        <p className="field-hint">
          Save the draft it names first (it opens in a new tab), then reload this page to use its
          recipe here.
        </p>
      )}
    </>
  );
}

/** The ingredient the import proposes, by a name the cook may change; created only when asked. */
function NewIngredient({
  lineKey,
  proposed,
  catalogue,
  choose,
}: {
  lineKey: string;
  proposed: string;
  catalogue: Catalogue;
  choose: (item: LineItem) => void;
}) {
  const [name, setName] = useState(proposed);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const id = `new-ingredient-${lineKey}`;

  const create = async () => {
    if (name.trim() === '') return;
    setBusy(true);
    setError(null);
    try {
      choose(await catalogue.createIngredient(name.trim()));
    } catch (failure) {
      setError(createFailure(failure));
      setBusy(false);
    }
  };
  // Enter here creates the ingredient; it must not submit the whole recipe.
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key !== 'Enter' || event.nativeEvent.isComposing) return; // an IME's Enter is the typing's
    event.preventDefault();
    void create();
  };

  return (
    <div className="new-ingredient">
      <label htmlFor={id}>Or create a new ingredient</label>
      <span className="inline-inputs">
        <input
          id={id}
          type="text"
          dir="auto"
          value={name}
          aria-invalid={error !== null || undefined}
          aria-describedby={error !== null ? `${id}-error` : undefined}
          onChange={(event) => setName(event.target.value)}
          onKeyDown={onKeyDown}
        />
        <button
          className="button"
          type="button"
          disabled={busy || name.trim() === ''}
          onClick={() => void create()}
        >
          {busy ? 'Creating…' : 'Create'}
        </button>
      </span>
      {error && (
        <span id={`${id}-error`} role="alert" className="field-error">
          {error}
        </span>
      )}
    </div>
  );
}
