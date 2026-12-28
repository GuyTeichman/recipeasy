import {
  Fragment,
  type KeyboardEvent,
  type ReactNode,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from 'react';
import type { UnitOut } from '../api/generated/recipeasy.schemas';
import { createFailure } from '../recipe-form/createFailure';
import type { LineDraft } from '../recipe-form/draft';
import { inputId } from '../recipe-form/formTools';
import type { Catalogue } from '../recipe-form/IngredientPicker';
import { lineParts, SIZE_LABELS } from '../recipe-form/lineLabel';
import type { LineRowProps } from '../recipe-form/LinesSection';
import { isolated } from '../text';
import { AliasOffer, RecipeOffers } from './LineMatch';
import { QuantityHintNote } from './LineReview';
import { UNWEIGHED_TEXT } from './quantityChecks';
import {
  type Facts,
  lineGuesses,
  lineName,
  type LineQuestion,
  lineQuestions,
  neighbours,
  numberText,
  rangeEnd,
  readAs,
  unlikeRead,
} from './questions';
import { type ImportedLine, tied } from './review';
import type { AliasOffers } from './useAliasOffers';
import type { QuantityChecks } from './useQuantityChecks';

/** Whether a line's inputs are open; kept by the page, as a line moved to another group is drawn anew. */
export type LineOpen = 'open' | 'closed' | undefined;

const PARTS: Record<string, string> = {
  quantity_text: 'amount',
  unit: 'unit',
  item: 'ingredient',
  item_size: 'size',
  prep_note: 'prep note',
};
const LINE_FIELDS = [...Object.keys(PARTS), 'optional'];
/** The longest name a draft holds, and so the longest the import proposes (draft.py `MAX_NAME`). */
const MAX_NAME = 200;

/**
 * An imported line in the review (#376): a compact row while there is nothing to ask of it, else a box
 * with each question and its one-tap answers. "Edit" opens the form's own inputs in either, under the
 * line as the original writes it.
 */
export function ReviewLine({
  line,
  index,
  errors,
  change,
  choose,
  editor,
  amountNote,
  facts,
  units,
  names,
  amounts,
  aliases,
  catalogue,
  opened,
  setOpened,
  keep,
  askAgain,
  hasNoItem,
}: LineRowProps & {
  facts: Facts;
  units: readonly UnitOut[];
  /** The catalogue's ingredients by id. */
  names: ReadonlyMap<string, string>;
  amounts: QuantityChecks;
  aliases: AliasOffers;
  catalogue: Catalogue;
  opened: LineOpen;
  setOpened: (now: LineOpen) => void;
  /** Keep these form paths as they are: the cook's word that they are right. */
  keep: (paths: readonly string[]) => void;
  /** Take back every answer on this line. */
  askAgain: () => void;
  /** Whether nothing is picked for the line as it is now, not as it was when this was drawn. */
  hasNoItem: () => boolean;
}) {
  const { review, initial } = facts;
  const imported = review.lines[line.key];
  const added = !(line.key in review.lineSources);
  const questions = lineQuestions(line, facts);
  const guesses = lineGuesses(line, facts);
  const path = (field: string) => `lines.${line.key}.${field}`;
  const label = `line ${index + 1}`;
  const name = lineName(line, facts);

  // An error a question is about is said in its box; any other needs the inputs it is on.
  const asked = new Set(questions.flatMap((question) => question.paths));
  const held = Object.keys(errors).some((field) => !asked.has(path(field)));
  const editing = held || (opened === undefined ? added : opened !== 'closed');
  useEffect(() => {
    if (held && opened !== 'open') setOpened('open');
  }, [held, opened, setOpened]);

  const root = useRef<HTMLDivElement>(null);
  /** What to focus once the change is on the page: an input's id, or what is left to do on the line. */
  const focusNext = useRef<{ id: string } | 'next' | null>(null);
  useLayoutEffect(() => {
    const next = focusNext.current;
    if (next === null) return;
    focusNext.current = null;
    const target =
      next === 'next'
        ? (root.current?.querySelector<HTMLElement>('.answers button, .answers a') ??
          root.current?.querySelector<HTMLElement>('.line-edit'))
        : (document.getElementById(next.id) ??
          root.current?.querySelector<HTMLElement>('.line-edit'));
    target?.focus();
  });
  const edit = (field = 'quantity_text') => {
    focusNext.current = { id: inputId(path(field)) };
    setOpened('open');
  };
  /** An answer: its question goes, with the button that had focus. */
  const answer = (settle: () => void) => {
    focusNext.current = 'next';
    settle();
  };
  const keepFields = (paths: readonly string[]) =>
    answer(() => {
      keep(paths);
      // No change of the line: an error on what is kept is answered.
      change({}, ...paths.map((kept) => kept.split('.')[2] ?? ''));
    });
  const close = () => {
    if (held) {
      root.current?.querySelector<HTMLElement>('[aria-invalid="true"], .item-error')?.focus();
      return;
    }
    focusNext.current = 'next';
    setOpened('closed');
  };
  const read = initial.lines.find((other) => other.key === line.key);
  const changed = unlikeRead(line, facts) || amounts.dismissed(line.key);
  // Changes kept in an earlier visit are in the draft in place of what was read, which is not stored.
  const changedBefore = (review.lineSources[line.key]?.checked ?? []).length > 0;
  const goBack = (was: LineDraft) => {
    focusNext.current = 'next';
    askAgain();
    // All but its group: moving a line is not undone by this.
    change(
      { ...was, known: was.known, reading: was.reading, groupLabel: line.groupLabel },
      ...LINE_FIELDS,
    );
    setOpened('closed');
  };

  const ask = (question: LineQuestion) => (
    <Question
      question={question}
      line={line}
      label={label}
      imported={imported}
      units={units}
      names={names}
      variantNames={facts.variantNames}
      catalogue={catalogue}
      hasNoItem={hasNoItem}
      pick={(item) => answer(() => choose(item))}
      keep={keepFields}
      setAmount={(quantityText) =>
        answer(() =>
          change({ quantityText, known: undefined, reading: undefined }, 'quantity_text'),
        )
      }
      edit={edit}
      dismiss={(hint) => answer(() => amounts.dismiss(hint))}
      showAnswers={!editing}
    />
  );
  const extras = (
    <>
      {imported?.originalAmount && (
        <p className="field-hint">From the original: {isolated(imported.originalAmount)}</p>
      )}
      {line.item !== null && (
        <AliasOffer
          name={line.item.name}
          alias={aliases.offerFor(line)}
          remembered={aliases.ticked(line)}
          error={aliases.errors[line.key] ?? null}
          toggle={() => aliases.toggle(line)}
        />
      )}
    </>
  );

  const asking = questions.length > 0;
  const { amount } = lineParts(line, units);
  const more = [
    line.itemSize !== null && line.item?.kind !== 'recipe' && SIZE_LABELS[line.itemSize],
    line.prepNote.trim(),
    line.optional && 'optional',
  ].filter(Boolean);
  const said = questions.flatMap((question) =>
    question.paths.flatMap((p) => errors[p.split('.')[2] ?? ''] ?? []),
  );
  return (
    // One tree for every state, so an input keeps its focus as the last question goes while it is typed in.
    <div
      ref={root}
      className={asking ? 'line-asked' : editing ? 'edit-item line-card' : 'line-read'}
    >
      {asking && (
        <div className="line-questions" key="questions">
          <div>
            {questions.map((question) => (
              <div key={`${question.kind} ${question.paths.join(' ')}`} className="line-question">
                {ask(question)}
              </div>
            ))}
            {!editing && said.length > 0 && (
              <span className="field-error item-error" tabIndex={-1}>
                {[...new Set(said)].join(' ')}
              </span>
            )}
          </div>
          <button
            type="button"
            className="button quiet line-edit"
            aria-label={editing ? `Close ${label}` : `Edit ${label}: ${name}`}
            onClick={
              editing ? close : () => edit(questions[0]?.kind === 'ingredient' ? 'item' : undefined)
            }
          >
            {editing ? 'Close' : 'Edit line'}
          </button>
        </div>
      )}
      {!asking && !editing && (
        <div className="line-row" key="row">
          {guesses.length > 0 && (
            <span
              role="img"
              className="guess-dot"
              aria-label={`Worth a look: ${guesses.map((guess) => guess.text).join(' ')}`}
            />
          )}
          {amount && (
            <strong className="line-row-amount">
              <bdi>{amount}</bdi>
            </strong>
          )}
          <span className="line-row-name">
            <bdi>{name}</bdi>
            {line.item?.kind === 'recipe' && line.item.variantId === undefined && (
              <span className="muted"> (recipe)</span>
            )}
            {more.length > 0 && (
              <span className="muted">
                {', '}
                <bdi>{more.join(', ')}</bdi>
              </span>
            )}
          </span>
          <button
            type="button"
            className="button quiet line-edit"
            aria-label={`Edit ${label}: ${name}`}
            onClick={() => edit()}
          >
            Edit
          </button>
        </div>
      )}
      {editing && (
        <div key="editor">
          {imported && <LineContext texts={neighbours(review, line.key)} />}
          {editor}
          {amounts.unweighed.includes(line.key) && <p className="field-hint">{UNWEIGHED_TEXT}</p>}
        </div>
      )}
      {!asking && !editing && amountNote}
      {extras}
      {editing && (
        <div className="line-editor-actions" key="actions">
          <button
            type="button"
            className="button primary"
            aria-label={`Done with ${label}`}
            onClick={close}
          >
            Done
          </button>
          {changed && read !== undefined && (
            <button className="button" type="button" onClick={() => goBack(read)}>
              {changedBefore ? 'Back to how you left it' : 'Back to what was read'}
            </button>
          )}
        </div>
      )}
    </div>
  );
}

/**
 * The line as the original writes it, marked, between its neighbours: right above the inputs. Each is
 * a block of its own direction (#546), so a Hebrew line sits on the right, as in the Original sheet.
 */
function LineContext({ texts: [before, text, after] }: { texts: ReturnType<typeof neighbours> }) {
  return (
    <div className="line-original" role="group" aria-label="The original">
      <span className="line-original-title" aria-hidden="true">
        Original
      </span>
      {before !== null && (
        <span className="neighbour" dir="auto">
          {before}
        </span>
      )}
      <span dir="auto">
        <mark>{text}</mark>
      </span>
      {after !== null && (
        <span className="neighbour" dir="auto">
          {after}
        </span>
      )}
    </div>
  );
}

const LEAVE_WITHOUT = 'Leave it without an amount';
const SAVED_WITHOUT = 'Left as it is, it is saved with no amount.';

/** One question on a line, in words, and its answers. */
function Question({
  question,
  line,
  label,
  imported,
  units,
  names,
  variantNames,
  catalogue,
  hasNoItem,
  pick,
  keep,
  setAmount,
  edit,
  dismiss,
  showAnswers,
}: {
  question: LineQuestion;
  line: LineDraft;
  label: string;
  imported: ImportedLine | undefined;
  units: readonly UnitOut[];
  names: ReadonlyMap<string, string>;
  variantNames: Facts['variantNames'];
  catalogue: Catalogue;
  hasNoItem: () => boolean;
  pick: LineRowProps['choose'];
  keep: (paths: readonly string[]) => void;
  setAmount: (text: string) => void;
  edit: (field?: string) => void;
  dismiss: QuantityChecks['dismiss'];
  /** Not while the inputs are open: they are the answer then. */
  showAnswers: boolean;
}) {
  const written = <strong dir="auto">{imported?.text}</strong>;
  const answers = (children: ReactNode) => showAnswers && <div className="answers">{children}</div>;
  const button = (text: string, act: () => void) => (
    <button className="button" type="button" onClick={act}>
      {text}
    </button>
  );
  switch (question.kind) {
    case 'line':
      return (
        <>
          <p>{written} could not be read.</p>
          {answers(button('Fill it in', () => edit()))}
        </>
      );
    case 'ingredient':
      return imported === undefined ? (
        <>
          <p>This line has no ingredient yet.</p>
          {answers(button('Pick the ingredient', () => edit('item')))}
        </>
      ) : (
        <PickIngredient
          imported={imported}
          written={written}
          catalogue={catalogue}
          hasNoItem={hasNoItem}
          pick={pick}
          edit={() => edit('item')}
          showAnswers={showAnswers}
        />
      );
    case 'unsure': {
      return (
        <>
          <p>
            The import was not sure of {written}. Read as{' '}
            {readAs(line, units, variantNames).map((part, index) => (
              <Fragment key={`${index} ${part}`}>
                {index > 0 && ', '}
                <bdi>{part}</bdi>
              </Fragment>
            ))}
            .
          </p>
          {answers(button('It is right', () => keep(question.paths)))}
        </>
      );
    }
    case 'unread': {
      const part = PARTS[question.field] ?? question.field;
      const isAmount = question.field === 'quantity_text';
      const noAmount = isAmount && line.quantityText.trim() === '';
      return (
        <>
          <p>
            The {part} in {written} could not be read.{noAmount && ` ${SAVED_WITHOUT}`}
          </p>
          {answers(
            <>
              {button(
                noAmount
                  ? LEAVE_WITHOUT
                  : isAmount
                    ? 'Keep as written'
                    : `Leave the ${part} as it is`,
                () => keep(question.paths),
              )}
              {button(isAmount ? 'Set an amount' : `Set the ${part}`, () => edit(question.field))}
            </>,
          )}
        </>
      );
    }
    case 'no-amount':
      return (
        <>
          <p>
            The amount in {written} could not be read. {SAVED_WITHOUT}
          </p>
          {answers(
            <>
              {button(LEAVE_WITHOUT, () => keep(question.paths))}
              {button('Set an amount', () => edit())}
            </>,
          )}
        </>
      );
    case 'range': {
      const { low, high } = question;
      const { amount } = lineParts(line, units);
      return (
        <>
          <p>
            The original says {written}. Read as <bdi>{amount}</bdi>, and counted as{' '}
            {numberText(high)}.
          </p>
          {answers(
            <>
              {button(`Use ${numberText(low)}`, () => setAmount(rangeEnd(line.quantityText, low)))}
              {button(`Use ${numberText(high)}`, () =>
                setAmount(rangeEnd(line.quantityText, high)),
              )}
              {button('Keep the range', () => keep(question.paths))}
            </>,
          )}
        </>
      );
    }
    case 'unusual':
      return (
        <QuantityHintNote
          hint={question.hint}
          ingredientName={names.get(question.hint.ingredient_id) ?? 'This ingredient'}
          units={units}
          lineLabel={label}
          dismiss={() => dismiss(question.hint)}
          className=""
        />
      );
  }
}

/**
 * A line whose ingredient is not known: those it may be, and the new one it proposes, made only when
 * asked, by a name the cook sees and may change first (#384).
 */
function PickIngredient({
  imported,
  written,
  catalogue,
  hasNoItem,
  pick,
  edit,
  showAnswers,
}: {
  imported: ImportedLine;
  written: ReactNode;
  catalogue: Catalogue;
  hasNoItem: () => boolean;
  pick: LineRowProps['choose'];
  edit: () => void;
  showAnswers: boolean;
}) {
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // The new ingredient's name while it is being chosen; null while only offered.
  const [naming, setNaming] = useState<string | null>(null);
  const nameId = useId();
  const nameInput = useRef<HTMLInputElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  // Where focus goes when the name opens or is put away: its field, or the button that opened it.
  const focusNext = useRef<'name' | 'opener' | null>(null);
  useLayoutEffect(() => {
    if (focusNext.current === 'name') {
      nameInput.current?.focus();
      nameInput.current?.select();
    }
    if (focusNext.current === 'opener') opener.current?.focus();
    focusNext.current = null;
  });
  const { candidates, recipeOffers, newIngredientName } = imported;
  const name = imported.name ?? imported.text;
  const openName = (proposed: string) => {
    focusNext.current = 'name';
    setNaming(proposed);
  };
  const cancel = () => {
    focusNext.current = 'opener';
    setNaming(null);
    setError(null);
  };
  const create = async (typed: string) => {
    const proposed = typed.trim();
    if (proposed === '') return;
    setCreating(true);
    setError(null);
    try {
      const made = await catalogue.createIngredient(proposed);
      // Another was picked by hand while this was on its way: that pick stands.
      if (hasNoItem()) pick(made);
      else setCreating(false);
    } catch (failure) {
      setError(createFailure(failure));
      setCreating(false);
    }
  };
  // Enter creates the ingredient, never submitting the whole recipe; Escape puts the name away.
  const onNameKey = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.nativeEvent.isComposing) return; // Enter that ends an IME composition is the typing's
    if (event.key === 'Enter') {
      event.preventDefault();
      if (naming !== null && !creating) void create(naming);
    } else if (event.key === 'Escape' && !creating) {
      event.preventDefault();
      event.stopPropagation();
      cancel();
    }
  };
  return (
    <>
      <p>
        {tied(candidates) ? (
          <>
            {written} matches each of these equally once spelling is set aside (case, accents,
            punctuation, plurals, or words such as “chopped” or “large”).
          </>
        ) : (
          <>
            {written} matches nothing in your ingredients.
            {showAnswers && candidates.length > 0 && ' Similar ones, most alike first:'}
          </>
        )}
      </p>
      {showAnswers && (
        <>
          {recipeOffers.length > 0 && (
            <RecipeOffers name={name} offers={recipeOffers} pick={pick} disabled={creating} />
          )}
          <div className="answers">
            {candidates.length > 0 && (
              <ul className="candidates" aria-label={`Ingredients for “${isolated(name)}”`}>
                {candidates.map((candidate) => (
                  <li key={candidate.id}>
                    <button
                      className="button"
                      type="button"
                      disabled={creating}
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
            {newIngredientName !== null && naming !== null ? (
              <span className="inline-inputs new-ingredient-name">
                <label htmlFor={nameId} className="sr-only">
                  New ingredient’s name
                </label>
                <input
                  ref={nameInput}
                  id={nameId}
                  type="text"
                  dir="auto"
                  value={naming}
                  maxLength={MAX_NAME}
                  readOnly={creating}
                  aria-invalid={error !== null || undefined}
                  aria-describedby={error !== null ? `${nameId}-error` : undefined}
                  onChange={(event) => setNaming(event.target.value)}
                  onKeyDown={onNameKey}
                />
                {/* Not disabled while creating, only marked so: a disabled button would drop the focus on it. */}
                <button
                  className="button"
                  type="button"
                  disabled={naming.trim() === ''}
                  aria-disabled={creating || undefined}
                  onClick={() => {
                    if (!creating) void create(naming);
                  }}
                >
                  {creating ? 'Creating…' : 'Create'}
                </button>
                <button
                  className="button"
                  type="button"
                  aria-disabled={creating || undefined}
                  onClick={() => {
                    if (!creating) cancel();
                  }}
                >
                  Cancel
                </button>
              </span>
            ) : newIngredientName !== null ? (
              <button
                className="button"
                ref={opener}
                type="button"
                disabled={creating}
                onClick={() => openName(newIngredientName)}
              >
                {/* One child: the button is a flex box, which drops the spaces between its children. */}
                <span>
                  Create “<bdi>{newIngredientName}</bdi>”…
                </span>
              </button>
            ) : (
              candidates.length === 0 && (
                <button className="button" type="button" onClick={edit}>
                  Pick the ingredient
                </button>
              )
            )}
          </div>
          {error !== null && (
            <p id={`${nameId}-error`} role="alert" className="field-error">
              {error}
            </p>
          )}
        </>
      )}
    </>
  );
}
