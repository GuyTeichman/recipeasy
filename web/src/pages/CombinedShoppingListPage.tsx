import { type RefObject, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link, Navigate, useLocation, useNavigate, useSearchParams } from 'react-router';
import { apiError, checkServer, isRefusal } from '../api/errors';
import {
  useGetCombinedShoppingList,
  useListRecipes,
  useListVariants,
} from '../api/generated/recipeasy';
import type {
  CombinedShoppingListView,
  RecipeSummaryOut,
  ShoppingSourceView,
} from '../api/generated/recipeasy.schemas';
import { ScaleControl } from '../recipe/ScaleControl';
import { formatFactor } from '../recipe/format';
import { useUnitPreference } from '../recipe/useUnitPreference';
import {
  combinedListText,
  forRecipes,
  PROBLEM_LABELS,
  scaledSourceLabel,
  sourceLabels,
  sourceLines,
  unsummedLines,
} from '../shopping/format';
import {
  CopyAndPrint,
  CopyStatus,
  ListSettings,
  NeedsReviewAlert,
  UnitsControl,
} from '../shopping/parts';
import type { Entry } from '../shopping/marks';
import { ShoppingRows } from '../shopping/ShoppingRows';
import { useCopy } from '../shopping/useCopy';
import { type ListMarks, useMarks } from '../shopping/useMarks';
import {
  changeList,
  isUndoable,
  type Mark,
  myMark,
  type MyList,
  placeOf,
  type Taken,
  takeLink,
  undoTake,
  useMyList,
} from '../shopping/lists';
import { loadMarks, type Ticks } from '../shopping/marks';
import { restoreTicks } from '../shopping/useMarks';
import {
  addChosen,
  type Chosen,
  chosenFromParams,
  chosenToParams,
  encodeChosen,
  listPath,
  MAX_CHOSEN,
  toRequest,
} from '../shopping/selection';
import { isolated, plural } from '../text';

const STALE_MS = 30_000;

/** What my list's ticks are kept under, whichever recipes are chosen; a recipe's own list has its id. */
const LIST = 'chosen';
/** What a list from a link's marks go by: it has no ticks, and what is at home is the kitchen's. */
const LINK = 'link';

/** A list from a link made my list, or added to it, at which address, with what my list had ticked. */
interface Took {
  taken: Taken;
  adding: boolean;
  link: string;
  ticks: Ticks | undefined;
}

/**
 * One shopping list across several recipes and variants, each with its own scale (/shopping-list).
 * The chosen recipes live in the URL (`?r=…`), and my list is remembered in this browser
 * (`shopping/lists.ts`), so the header link and a recipe's "Add to list" carry on from it. Any other
 * list, from a link or a bookmark, is shown as one: it can be made my list, or added to it (#472).
 */
export function CombinedShoppingListPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [units, setUnits] = useUnitPreference();
  const chosen = chosenFromParams(searchParams);
  const key = chosenToParams(chosen, new URLSearchParams()).toString();
  const { state, search } = useLocation();
  const navigate = useNavigate();
  const mark = state as Mark | null;
  const mine = useMyList();
  const place = placeOf(mine, mark, chosen, searchParams.has('r'));
  const fromLink = place.at === 'link';
  const shown = place.at !== 'elsewhere';
  const recipes = useListRecipes({ query: { staleTime: STALE_MS } });
  const query = useGetCombinedShoppingList(toRequest(chosen, units), {
    query: {
      enabled: shown && chosen.length > 0,
      // Keep showing the last list while a change loads; rows are matched to it by recipe, not trusted.
      placeholderData: (previous) => previous,
    },
  });
  // The last list shown, so a refused change keeps it on screen with the error beside it.
  const [lastShown, setLastShown] = useState<CombinedShoppingListView | null>(null);
  if (query.data !== undefined && !query.isPlaceholderData && query.data !== lastShown) {
    setLastShown(query.data);
  }
  const list = chosen.length === 0 ? undefined : (query.data ?? lastShown ?? undefined);
  // By the list on screen, which is the one before a change until that loads: ticks go by its recipes.
  const listed = chosen.length === 0 ? [] : (list?.sources.map(entryOf) ?? null);
  // A list from a link has no ticks: they are my list's, and nothing of them is forgotten for it.
  const marks = useMarks(fromLink ? LINK : LIST, shown && !fromLink ? listed : null);
  // What is still to buy: not what is ticked, or at home.
  const [copy, copyText] = useCopy(() => {
    if (list === undefined) return '';
    const { todo, home } = marks.sort(list.items);
    return combinedListText({ ...list, items: todo }, home);
  });
  // Something the cook must put right in the settings: a refusal, or nothing to show.
  const refused = query.isError && isRefusal(query.error);
  const [settingsOpen, setSettingsOpen] = useState(shown && chosen.length === 0);
  const rowKeys = useRowKeys(chosen);
  // Where the keyboard goes once a removed row is gone: the row now at that place, else the one
  // before it, else adding another (#530). Waits for the list of that many rows.
  const afterRemove = useRef<{ at: number; rows: number } | null>(null);
  const chosenRecipes = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    const next = afterRemove.current;
    const section = chosenRecipes.current;
    if (next === null || next.rows !== chosen.length || section === null) return;
    afterRemove.current = null;
    const removes = section.querySelectorAll<HTMLElement>('.chosen-remove');
    const target =
      removes[Math.min(next.at, removes.length - 1)] ??
      section.querySelector<HTMLElement>('.add-recipe select');
    target?.focus();
  });

  const at = place.at;
  // Counts the changes made here, and how many there were when what is on screen was drawn: an effect
  // that runs late, after a newer change has gone to its own address, must not mark this address over
  // it (#550). Set as it is drawn, before any effect that waits for a paint.
  const changes = useRef(0);
  const drawnAfter = useRef(0);
  useLayoutEffect(() => {
    drawnAfter.current = changes.current;
  });
  useEffect(() => {
    if (at !== 'mine' && at !== 'change') return;
    // Its history entry is marked with my list as it shows it; the address stays as it is.
    // Known limit: a first visit drawn as a transition, with a change made before this runs, leaves
    // that first entry unmarked, so Back to it reads as a link or as elsewhere. Accepted: marking it
    // would lose the newer change, and nothing draws a first visit that way today.
    const marked =
      at === 'mine' ? myMark() : changeList(chosenFromParams(new URLSearchParams(key)));
    // The list is still remembered on purpose, so Back steps through this change as through any
    // other; only marking the address, which would replace the newer change's, is skipped.
    if (changes.current !== drawnAfter.current) return;
    void navigate({ search }, { replace: true, state: marked });
  }, [at, key, search, navigate]);
  const [took, setTook] = useState<Took | 'undone' | null>(null);
  // Where Undo goes back to: the link's address, unmarked. Until it is there, the entry Undo left (marked
  // with my list as it was) is not sent on to my list.
  const [returning, setReturning] = useState<string | null>(null);
  const here = `/shopping-list${search}`;
  const returned = returning === here && mark === null;
  if (returned) setReturning(null);
  // Where the keyboard goes once the button that had it is gone: Undo after the banner, and back.
  const makeMine = useRef<HTMLButtonElement>(null);
  const undoButton = useRef<HTMLButtonElement>(null);
  const focusNext = useRef<RefObject<HTMLButtonElement | null> | null>(null);
  useLayoutEffect(() => {
    const next = focusNext.current?.current;
    if (next === null || next === undefined) return;
    focusNext.current = null;
    next.focus();
  });

  if (returning !== null && !returned) return <Navigate replace to={returning} />;
  if (place.at === 'elsewhere') return <Navigate replace to={place.to} state={place.mark} />;

  /** Change the list: shown and remembered at once, so leaving the page right after keeps it. */
  const change = (next: Chosen[], replace = false) => {
    // A list from a link stays one, at its address alone; my list's entry is marked one change ahead.
    const now = fromLink ? null : myMark();
    const state = now === null ? null : { ...now, revision: now.revision + 1 };
    changes.current += 1;
    setSearchParams(chosenToParams(next, new URLSearchParams()), {
      replace,
      state,
      flushSync: true,
    });
  };
  /** Make this list from a link my list, or add it to mine, which it then shows. */
  const take = (adding: boolean) => {
    const ticks = loadMarks()?.lists[LIST];
    const taken = takeLink(chosen, adding);
    setTook({ taken, adding, link: here, ticks });
    if (taken.added > 0 || !adding) {
      focusNext.current = undoButton;
      void navigate(listPath(taken.chosen), { replace: true, state: taken.mark });
    }
  };
  /** My list as it was, with its ticks, and the list from the link shown again. */
  const undo = ({ taken, link, ticks }: Took) => {
    if (!undoTake(taken)) return;
    restoreTicks(LIST, ticks);
    setTook('undone');
    setReturning(link);
    focusNext.current = makeMine;
  };
  const titles = new Map((recipes.data ?? []).map((recipe) => [recipe.id, recipe.title]));
  const sources = list === undefined ? null : matched(list.sources, chosen);
  const labels = sources === null ? null : sourceLabels(sources);
  // An address with entries it cannot read (or past the most a list takes) says so, never drops them silently.
  const unread = searchParams.getAll('r').length - chosen.length;

  return (
    <article className="shopping-list combined">
      <p className="back recipe-nav">
        <Link to="/">All recipes</Link>
        {/* Not while the list shown is the one before a refused change: it may not match the rows. */}
        {list !== undefined && !refused && <CopyAndPrint onCopy={copyText} />}
      </p>
      <h1>Shopping list</h1>
      {unread > 0 && (
        <p role="status" className="inline-error no-print">
          {unread === 1 ? 'One recipe' : `${unread} recipes`} in this address{' '}
          {unread === 1 ? 'was' : 'were'} left out: unreadable, or past the {MAX_CHOSEN} a list
          holds.
        </p>
      )}
      <CopyStatus copy={copy} />
      <TakenNotice took={took} mine={mine} undoButton={undoButton} onUndo={undo} />
      {fromLink && (
        <LinkBanner mine={mine} empty={chosen.length === 0} makeMine={makeMine} onTake={take} />
      )}
      <ListSettings
        summary="Recipes, scales and units"
        open={settingsOpen}
        needed={chosen.length === 0 || refused || (query.isError && list === undefined)}
        onToggle={setSettingsOpen}
      >
        <section
          className="controls chosen-recipes"
          aria-label="Recipes on the list"
          ref={chosenRecipes}
        >
          {chosen.length === 0 ? (
            <p className="muted">
              No recipes on the list yet. Add one here, or with &ldquo;Add to list&rdquo; on a
              recipe&apos;s page.
            </p>
          ) : (
            <ul className="chosen-list">
              {chosen.map((one, index) => (
                <ChosenRow
                  // Kept as the rows around it come and go, and for another variant: the cook's
                  // keyboard is on the row then (#530). Its scale control is drawn anew for a variant.
                  key={rowKeys.keyOf(index)}
                  chosen={one}
                  label={labels?.[index] ?? titles.get(one.recipeId) ?? null}
                  recipeTitle={titles.get(one.recipeId) ?? null}
                  missing={recipes.data !== undefined && !titles.has(one.recipeId)}
                  source={sources?.[index] ?? null}
                  failed={query.isError}
                  onChange={(next) =>
                    change(
                      chosen.map((c, i) => (i === index ? next : c)),
                      true,
                    )
                  }
                  onRemove={() => {
                    afterRemove.current = { at: index, rows: chosen.length - 1 };
                    rowKeys.removing(index);
                    change(chosen.filter((_, i) => i !== index));
                  }}
                />
              ))}
            </ul>
          )}
          <AddRecipe
            recipes={recipes.data}
            full={chosen.length >= MAX_CHOSEN}
            onAdd={(recipeId) => {
              setSettingsOpen(true); // more are likely to follow the first
              change(addChosen(chosen, { recipeId, variantId: null, scale: null }));
            }}
          />
          {chosen.length > 0 && <UnitsControl units={units} onChange={setUnits} />}
        </section>
      </ListSettings>
      {query.isError && (
        <p role="alert" className="inline-error no-print">
          {failureText(
            query.error,
            labels ?? chosen.map((c) => titles.get(c.recipeId) ?? ''),
            list !== undefined,
          )}
        </p>
      )}
      {list !== undefined && (
        <ListBody list={list} labels={labels} marks={marks} locked={fromLink} />
      )}
      {list === undefined && chosen.length > 0 && !query.isError && (
        <p role="status">Loading shopping list…</p>
      )}
    </article>
  );
}

/**
 * What the page says of a list from a link: that it is one, beside mine, which it leaves alone until the
 * cook makes it their list or adds it to theirs.
 */
function LinkBanner({
  mine,
  empty,
  makeMine,
  onTake,
}: {
  mine: MyList;
  /** Nothing in the address could be read: nothing to take, so my list is only to be opened. */
  empty: boolean;
  makeMine: RefObject<HTMLButtonElement | null>;
  onTake: (adding: boolean) => void;
}) {
  const count = mine.chosen.length;
  if (empty) {
    return (
      <section className="link-list no-print" aria-label="A list from a link">
        <p>
          <strong>This link holds no recipes this app can read.</strong> Your own list is kept as it
          is.
        </p>
        <Link to="/shopping-list">Open my list</Link>
      </section>
    );
  }
  return (
    <section className="link-list no-print" aria-label="A list from a link">
      <p>
        <strong>This is a list from a link.</strong>{' '}
        {count === 0
          ? 'Your own list is empty.'
          : `Your own list (${plural(count, 'recipe')}) is kept as it is.`}
      </p>
      <div className="link-list-actions">
        <button
          type="button"
          className="button-link primary"
          ref={makeMine}
          onClick={() => onTake(false)}
        >
          Make it my list
        </button>
        <button type="button" className="button-link" onClick={() => onTake(true)}>
          Add to my list
        </button>
      </div>
      <Link to="/shopping-list">Open my list</Link>
    </section>
  );
}

/** What making a list from a link mine, or adding it to mine, did, with Undo while my list is as it left it. */
function TakenNotice({
  took,
  mine,
  undoButton,
  onUndo,
}: {
  took: Took | 'undone' | null;
  mine: MyList;
  undoButton: RefObject<HTMLButtonElement | null>;
  onUndo: (took: Took) => void;
}) {
  let text = '';
  let undoable: Took | null = null;
  if (took === 'undone') {
    text = 'Your list is back as it was.';
  } else if (took !== null) {
    const { added, refused, chosen } = took.taken;
    if (!took.adding) {
      text = 'This is your list now.';
    } else if (added === 0) {
      text = `Not added: your list holds at most ${MAX_CHOSEN} recipes. Remove some from it to make room.`;
    } else {
      const left =
        refused === 0
          ? ''
          : ` ${refused} ${refused === 1 ? 'was' : 'were'} not added: a list holds at most ${MAX_CHOSEN} recipes.`;
      text = `Added ${plural(added, 'recipe')}. Your list has ${chosen.length}.${left}`;
    }
    if (added > 0 || !took.adding) undoable = isUndoable(took.taken, mine) ? took : null;
  }
  return (
    <div className={text === '' ? 'taken-notice no-print' : 'taken-notice save-notice no-print'}>
      {/* Always there, so that a screen reader hears it change. */}
      <p role="status">{text}</p>
      {undoable !== null && (
        <button
          type="button"
          className="text-button"
          ref={undoButton}
          onClick={() => onUndo(undoable)}
        >
          Undo
        </button>
      )}
    </div>
  );
}

let lastRowKey = 0;

/**
 * A key for each row that stays with it while rows before it are removed, even among copies of
 * one recipe, so the rows that stay are not drawn anew. A removal is told of first; any other
 * change (Back, Forward, another variant or scale) keeps the keys of the rows that stay in order,
 * the same choice before the same recipe, and gives the rest new ones.
 */
function useRowKeys(chosen: Chosen[]) {
  const now = chosen.map(rowChoice);
  const [rows, setRows] = useState(() => rowKeysFor([], now, null));
  const [removed, setRemoved] = useState<Removed | null>(null);
  if (
    !sameChoices(
      rows.map((row) => row.choice),
      now.map((row) => row.choice),
    )
  ) {
    setRows(rowKeysFor(rows, now, removed));
    setRemoved(null);
  }
  return {
    keyOf: (index: number) =>
      rows[index]?.choice === now[index]?.choice ? String(rows[index]!.key) : `new-${index}`,
    removing: (index: number) => setRemoved({ index, from: now.map((row) => row.choice) }),
  };
}

/** What a row is matched by: its recipe, and the whole choice (variant and scale too). */
interface RowChoice {
  recipeId: string;
  choice: string;
}

interface RowKey extends RowChoice {
  key: number;
}

/** The row at `index` taken off a list of these choices. */
interface Removed {
  index: number;
  from: string[];
}

const rowChoice = (one: Chosen): RowChoice => ({
  recipeId: one.recipeId,
  choice: encodeChosen(one),
});

const sameChoices = (a: string[], b: string[]) =>
  a.length === b.length && a.every((choice, i) => choice === b[i]);

/** How well a row before fits a row now: the same choice, else the same recipe, else not at all. */
const fit = (before: RowChoice, now: RowChoice) =>
  before.choice === now.choice ? 2 : before.recipeId === now.recipeId ? 1 : 0;

/**
 * The keys for rows of these choices, kept from those before where they are the same rows: the
 * removal told of, else the best match that keeps the rows in order, so none of them is moved.
 */
function rowKeysFor(before: RowKey[], now: RowChoice[], removed: Removed | null): RowKey[] {
  const held = before.map((row) => row.choice);
  const choices = now.map((row) => row.choice);
  if (
    removed !== null &&
    sameChoices(held, removed.from) &&
    sameChoices(choices, held.toSpliced(removed.index, 1))
  ) {
    return before.toSpliced(removed.index, 1);
  }
  // best[i][j]: the most fit between the rows before from i on and the rows now from j on.
  const best = Array.from({ length: before.length + 1 }, () =>
    Array<number>(now.length + 1).fill(0),
  );
  for (let i = before.length - 1; i >= 0; i--) {
    for (let j = now.length - 1; j >= 0; j--) {
      const here = fit(before[i]!, now[j]!);
      best[i]![j] = Math.max(
        best[i + 1]![j]!,
        best[i]![j + 1]!,
        here > 0 ? here + best[i + 1]![j + 1]! : 0,
      );
    }
  }
  const next: RowKey[] = [];
  let i = 0;
  for (let j = 0; j < now.length;) {
    const here = i < before.length ? fit(before[i]!, now[j]!) : 0;
    if (here > 0 && best[i]![j] === here + best[i + 1]![j + 1]!) {
      next.push({ ...now[j]!, key: before[i]!.key });
      i++;
      j++;
    } else if (i < before.length && best[i]![j] === best[i + 1]![j]) {
      i++;
    } else {
      next.push({ ...now[j]!, key: ++lastRowKey });
      j++;
    }
  }
  return next;
}

/** A recipe on the list as ticks know it: its variant is another, and so is a copy at another scale. */
function entryOf({ recipe_id, variant, factor }: ShoppingSourceView): Entry {
  return { id: variant === null ? recipe_id : `${recipe_id}_${variant.id}`, factor };
}

/** The list's sources, if they are this selection's (a placeholder may be the one before a change). */
function matched(sources: ShoppingSourceView[], chosen: Chosen[]): ShoppingSourceView[] | null {
  const same =
    sources.length === chosen.length &&
    sources.every(
      (source, i) =>
        source.recipe_id === chosen[i]!.recipeId &&
        (source.variant?.id ?? null) === chosen[i]!.variantId,
    );
  return same ? sources : null;
}

function failureText(error: unknown, labels: string[], shown: boolean): string {
  const { status, detail, problems } = apiError(error);
  const last = shown ? ' Showing the list as last loaded.' : '';
  if (status === 404) {
    return `A recipe or variant on the list was not found: it may have been deleted. Remove it, or choose another variant.${last}`;
  }
  if (status === 409) {
    // Its sub-recipes cannot be followed, or a scaled amount is out of range: the server says which.
    const why = detail !== null ? `: ${detail}` : '';
    return `Could not make the list at these scales${why}. Try a smaller scale.${last}`;
  }
  if (status === 422) {
    // FastAPI points at the entry: ["body", "recipes", 2, "yield_amount"].
    const first = problems?.[0];
    const index = first?.loc[2];
    const which = typeof index === 'number' && labels[index] ? ` of ${labels[index]}` : '';
    return `Could not use the scale${which}${first?.msg ? `: ${first.msg}` : ''}.${last}`;
  }
  // Nothing to put right here: it may pass, and is asked for again by itself. Reloading would lose the list.
  if (shown) return 'Could not update the list; showing it as last loaded.';
  return checkServer('Could not make the shopping list', 'reload');
}

/** A scale as a row's summary says it: "1.5×", "makes 36 cookies", "1×". */
function scaleSummary(chosen: Chosen, source: ShoppingSourceView | null): string {
  const factor = source !== null ? formatFactor(source.factor) : null;
  if (chosen.scale?.kind === 'weight') {
    return `weighs ${chosen.scale.value} ${chosen.scale.unit}${factor ? ` (${factor})` : ''}`;
  }
  if (chosen.scale?.kind === 'yield') {
    // One of the extra yields' units, kept in the choice itself; else the main yield's.
    const unit = chosen.scale.unit ?? source?.yield_unit;
    return `makes ${chosen.scale.value}${unit ? ` ${isolated(unit)}` : ''}${factor ? ` (${factor})` : ''}`;
  }
  const made = source?.yield_text ? `, makes ${isolated(source.yield_text)}` : '';
  return `${factor ?? formatFactor(chosen.scale?.value ?? 1)}${made}`;
}

function ChosenRow({
  chosen,
  label,
  recipeTitle,
  missing,
  source,
  failed,
  onChange,
  onRemove,
}: {
  chosen: Chosen;
  label: string | null;
  recipeTitle: string | null;
  missing: boolean;
  source: ShoppingSourceView | null;
  /** The list failed to load: a row with no scale to edit offers to reset it instead. */
  failed: boolean;
  onChange: (next: Chosen) => void;
  onRemove: () => void;
}) {
  const name = missing ? 'A recipe that was not found' : (label ?? 'Loading…');
  const path =
    chosen.variantId === null
      ? `/recipes/${chosen.recipeId}`
      : `/recipes/${chosen.recipeId}/variants/${chosen.variantId}`;
  return (
    <li className="chosen-recipe">
      <div className="chosen-head">
        {missing ? (
          <span>{name}</span>
        ) : (
          <Link to={path} dir="auto">
            {name}
          </Link>
        )}
        <button
          type="button"
          className="button-link chosen-remove"
          aria-label={`Remove ${name}`}
          onClick={onRemove}
        >
          Remove
        </button>
      </div>
      {!missing && (
        <div className="chosen-settings">
          <VariantSelect
            chosen={chosen}
            name={name}
            recipeTitle={recipeTitle}
            onChange={(variantId) => onChange({ ...chosen, variantId })}
          />
          <details className="chosen-scale">
            <summary>Scale: {scaleSummary(chosen, source)}</summary>
            {source === null && failed && chosen.scale !== null ? (
              <p className="muted">
                Not loaded.{' '}
                <button
                  type="button"
                  className="button-link"
                  onClick={() => onChange({ ...chosen, scale: null })}
                >
                  Reset to 1×
                </button>
              </p>
            ) : source === null ? (
              <p className="muted">{failed ? 'Not loaded.' : 'Loading…'}</p>
            ) : (
              <ScaleControl
                key={chosen.variantId ?? ''}
                factor={source.factor}
                yieldQuantity={source.yield_quantity}
                yieldUnit={source.yield_unit}
                extraYields={source.extra_yields}
                measuredWeightG={source.measured_weight_g}
                targetsMeasuredWeight={source.targets_measured_weight}
                initialKind={chosen.scale?.kind}
                initialYieldUnit={chosen.scale?.kind === 'yield' ? chosen.scale.unit : undefined}
                initialWeightUnit={chosen.scale?.kind === 'weight' ? chosen.scale.unit : undefined}
                onChange={(scale) => onChange({ ...chosen, scale })}
              />
            )}
          </details>
        </div>
      )}
    </li>
  );
}

/** Which variant of the recipe to shop for, shown only when it has variants (or one is chosen). */
function VariantSelect({
  chosen,
  name,
  recipeTitle,
  onChange,
}: {
  chosen: Chosen;
  name: string;
  recipeTitle: string | null;
  onChange: (variantId: string | null) => void;
}) {
  const variants = useListVariants(chosen.recipeId, { query: { staleTime: STALE_MS } });
  const listed = variants.data ?? [];
  if (listed.length === 0 && chosen.variantId === null) return null;
  const known = listed.some((variant) => variant.id === chosen.variantId);
  return (
    <label className="chosen-variant">
      <span>Variant</span>
      <select
        aria-label={`Variant of ${name}`}
        value={chosen.variantId ?? ''}
        onChange={(event) => onChange(event.target.value === '' ? null : event.target.value)}
      >
        <option value="">{recipeTitle ? `${recipeTitle} itself` : 'The recipe itself'}</option>
        {chosen.variantId !== null && !known && (
          // Still loading, or gone: keep the choice rather than switching it silently.
          <option value={chosen.variantId}>The variant chosen before</option>
        )}
        {listed.map((variant) => (
          <option key={variant.id} value={variant.id} disabled={variant.status === 'unreadable'}>
            {variant.name}
            {variant.status === 'needs_review' && ' (needs review)'}
            {variant.status === 'unreadable' && ' (cannot be read)'}
          </option>
        ))}
      </select>
    </label>
  );
}

function AddRecipe({
  recipes,
  full,
  onAdd,
}: {
  recipes: RecipeSummaryOut[] | undefined;
  full: boolean;
  onAdd: (recipeId: string) => void;
}) {
  const [picked, setPicked] = useState('');
  const sorted = [...(recipes ?? [])].sort((a, b) => a.title.localeCompare(b.title));
  return (
    <form
      className="add-recipe"
      onSubmit={(event) => {
        event.preventDefault();
        if (picked === '' || full) return;
        onAdd(picked);
        setPicked('');
      }}
    >
      <label>
        <span>Add a recipe</span>
        <select value={picked} onChange={(event) => setPicked(event.target.value)}>
          <option value="">{recipes === undefined ? 'Loading recipes…' : 'Choose a recipe'}</option>
          {sorted.map((recipe) => (
            <option key={recipe.id} value={recipe.id}>
              {recipe.title}
            </option>
          ))}
        </select>
      </label>
      <button type="submit" disabled={picked === '' || full}>
        Add
      </button>
      {full && (
        <p className="field-hint">
          A list holds at most {MAX_CHOSEN} recipes: remove one to add another.
        </p>
      )}
    </form>
  );
}

function ListBody({
  list,
  labels,
  marks,
  locked,
}: {
  list: CombinedShoppingListView;
  labels: string[] | null;
  marks: ListMarks;
  /** A list from a link: shown, but not ticked. */
  locked: boolean;
}) {
  // While a change loads, the list shown may be the one before it: name its recipes from itself.
  const names = labels ?? sourceLabels(list.sources);
  const several = list.sources.length > 1;
  return (
    <>
      <p className="print-only">
        For: {list.sources.map((s, i) => scaledSourceLabel(s, isolated(names[i]!))).join(', ')}
      </p>
      <NeedsReviewAlert stale={list.needs_review} />
      {list.flagged.length > 0 && (
        <section className="shopping-flagged" aria-label="Needs checking">
          <ul className="flags">
            {list.flagged.map((flag, index) => (
              <li key={`${index}-${flag.line_id}-${flag.problem}`} className="flag">
                <span aria-hidden="true">⚠ </span>
                {several ? `${isolated(names[flag.source] ?? '')} › ` : ''}
                {isolated(flag.title)}: {PROBLEM_LABELS[flag.problem]}
              </li>
            ))}
          </ul>
        </section>
      )}
      {list.items.length === 0 && list.flagged.length === 0 ? (
        <p className="muted">Nothing to buy: these recipes have no ingredients.</p>
      ) : list.items.length === 0 ? null : (
        <ShoppingRows
          items={list.items}
          marks={marks}
          locked={locked ? 'Make it your list to tick things off.' : null}
          lead={forRecipes(list.sources.length)}
          about="Every recipe's ingredients are added up, sub-recipes included. Optional amounts are given apart, not added in."
          sourcesOf={(item) => {
            // With one recipe on the list, every total is its own: no need to say so.
            if (!several) return { heading: null, lines: unsummedLines(item) };
            const lines = sourceLines(item, list.sources, names);
            return { heading: forRecipes(lines.length), lines };
          }}
          neededOf={(item) =>
            list.sources.map(
              (_, index) => item.by_source.find((share) => share.source === index)?.needs ?? [],
            )
          }
        />
      )}
    </>
  );
}
