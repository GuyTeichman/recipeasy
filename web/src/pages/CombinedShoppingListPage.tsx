import { useEffect, useLayoutEffect, useRef, useState } from 'react';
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
import { changeList, type Mark, openList, placeOf, showList, useLists } from '../shopping/lists';
import {
  addChosen,
  type Chosen,
  chosenFromParams,
  chosenToParams,
  encodeChosen,
  MAX_CHOSEN,
  toRequest,
} from '../shopping/selection';
import { isolated } from '../text';

const STALE_MS = 30_000;

/** What this list's ticks are kept under, whichever recipes are chosen; a recipe's own list has its id. */
const LIST = 'chosen';

/**
 * One shopping list across several recipes and variants, each with its own scale (/shopping-list).
 * The chosen recipes live in the URL (`?r=…`), and the lists are remembered in this browser
 * (`shopping/lists.ts`), so the header link and a recipe's "Add to list" carry on from the current one.
 */
export function CombinedShoppingListPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [units, setUnits] = useUnitPreference();
  const chosen = chosenFromParams(searchParams);
  const key = chosenToParams(chosen, new URLSearchParams()).toString();
  const { state, search } = useLocation();
  const navigate = useNavigate();
  const mark = state as Mark | null;
  const lists = useLists();
  const place = placeOf(lists, mark, chosen, searchParams.has('r'));
  const changed = place.at === 'change' ? place.list : null;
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
  const marks = useMarks(LIST, shown ? listed : null);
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
  useEffect(() => {
    if (at !== 'new' && changed === null) return;
    const now = chosenFromParams(new URLSearchParams(key));
    // Its history entry is marked with the list it shows; the address stays as it is.
    const marked = changed === null ? openList(now) : changeList(changed, now);
    void navigate({ search }, { replace: true, state: marked });
  }, [at, changed, key, search, navigate]);
  // Once per list looked at: a tab left open does not take over from a list opened since in another.
  const listId = mark?.list;
  useEffect(() => {
    if (listId !== undefined) showList(listId);
  }, [listId]);

  if (place.at === 'elsewhere') return <Navigate replace to={place.to} state={place.mark} />;

  /** Change the list: shown and remembered at once, so leaving the page right after keeps it. */
  const change = (next: Chosen[], replace = false) => {
    const kept = mark === null ? undefined : lists.kept[mark.list];
    // Unmarked, it is opened as a list of its own.
    const state = kept === undefined ? null : { ...mark, revision: kept.revision + 1 };
    setSearchParams(chosenToParams(next, new URLSearchParams()), {
      replace,
      state,
      flushSync: true,
    });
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
      {list !== undefined && <ListBody list={list} labels={labels} marks={marks} />}
      {list === undefined && chosen.length > 0 && !query.isError && (
        <p role="status">Loading shopping list…</p>
      )}
    </article>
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
}: {
  list: CombinedShoppingListView;
  labels: string[] | null;
  marks: ListMarks;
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
