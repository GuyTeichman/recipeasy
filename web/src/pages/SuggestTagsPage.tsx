import { type UseQueryResult, useQueries, useQueryClient } from '@tanstack/react-query';
import {
  type ReactNode,
  type RefObject,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from 'react';
import { Link } from 'react-router';
import { apiError } from '../api/errors';
import { LoadError } from '../api/LoadError';
import {
  acceptTypeTags,
  getEstimateTagSuggestionsQueryKey,
  getEstimateTagSuggestionsQueryOptions,
  getGetModelUsageQueryKey,
  getListTagsQueryKey,
  suggestTypeTags,
  useEstimateTagSuggestions,
  useListTags,
} from '../api/generated/recipeasy';
import type {
  TagBatchOut,
  TagNodeOut,
  TagSuggestionEstimate,
} from '../api/generated/recipeasy.schemas';
import { costText } from '../import-review/extract';
import { sentence } from '../recipe-form/draft';
import { busyImport } from '../readers/busy';
import { Elapsed } from '../readers/Elapsed';
import {
  ANOTHER_MAY_DO,
  forWork,
  insteadText,
  type Reader,
  readerName,
  useReaders,
} from '../readers/readers';
import { type TagChoice, tagChoices } from '../recipe-form/tagChoices';
import { useUnsavedChangesWarning } from '../recipe-form/useUnsavedChangesWarning';
import {
  afterAdding,
  besides,
  callFailure,
  canTick,
  leftCost,
  MAX_TAGS,
  recipesIn,
  type Row,
  rowsFrom,
  sentText,
  toAdd,
  withKnownTags,
  withoutTag,
  withTag,
} from '../tag-suggestions/suggestions';
import { plural } from '../text';

const NO_TAGS: TagNodeOut[] = [];
/** A reply that cannot be used is paid for: after this many in a row the run stops. */
const MAX_UNUSABLE = 2;
const STOPPED = 'Stopped, as two answers in a row could not be used.';

/** A call that failed, as said; with the import the model is reading instead, to go to (#583). */
interface Failure {
  text: string;
  importId: string | null;
}
const MAX_ADDED_AT_ONCE = 1000; // the server's limit (api/tag_suggestions.py)

const typeTagIds = (tags: unknown): Set<string> =>
  new Set(
    (Array.isArray(tags) ? (tags as TagNodeOut[]) : [])
      .filter((tag) => tag.kind === 'type')
      .map((tag) => tag.id),
  );

/** Whether nothing has the focus: the button that had it is gone, or cannot be pressed now. */
const focusLost = () => {
  const active = document.activeElement;
  return active === null || active === document.body || active.matches(':disabled');
};

/**
 * /suggest-tags: have the model suggest type tags for the recipes on the Untagged shelf (#288).
 * The page says what would be sent and its likely cost, and asks only when the button is pressed,
 * one batch after another, so a call that fails loses only its own. The cook then ticks, edits or
 * skips each recipe; nothing is stored before "Add tags".
 */
export function SuggestTagsPage() {
  const queryClient = useQueryClient();
  const readers = useReaders();
  /** The reader the last run began with: what is left of it is asked of that one unless the cook says otherwise. */
  const [provider, setProvider] = useState<Reader['provider'] | null>(null);
  const listed = (readers.data?.readers ?? []).map((each) => forWork(each, 'text'));
  // Each reader with a button of its own, as on the import review (#577), and its own estimate.
  // Never from the cache: a cost and a list of recipes from an earlier visit would mislead.
  const offered = listed;
  const estimates = useQueries({
    queries: offered.map((each) =>
      getEstimateTagSuggestionsQueryOptions(
        { reader: each.provider },
        { query: { enabled: each.problem === null, gcTime: 0 } },
      ),
    ),
  });
  // With no reader that can be asked, the server's own says how many recipes there are.
  const bare = useEstimateTagSuggestions(undefined, {
    query: {
      enabled: readers.isSuccess && !offered.some((each) => each.problem === null),
      gcTime: 0,
    },
  });
  const offers = useRef<HTMLDivElement>(null);
  const reader = offered.find((each) => each.provider === provider);
  const tagList = useListTags();
  const tags = Array.isArray(tagList.data) ? tagList.data : NO_TAGS;

  /** As suggested and edited; `rows` has only what the tags as last read still allow. */
  const [reviewed, setRows] = useState<Row[]>([]);
  const known = typeTagIds(tags);
  const rows = reviewed.map((row) => withKnownTags(row, known));
  /** The batches a run has still to ask about; null before the first run. */
  const [left, setLeft] = useState<TagBatchOut[] | null>(null);
  const [asking, setAsking] = useState<TagBatchOut | null>(null);
  const [stopping, setStopping] = useState(false);
  const [failures, setFailures] = useState<Failure[]>([]);
  const [skipped, setSkipped] = useState(0);
  const [adding, setAdding] = useState(false);
  const [notice, setNotice] = useState('');
  const [addFailure, setAddFailure] = useState('');
  const stop = useRef(false);
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
    };
  }, []);

  // Where the focus goes once the button that had it is gone, or disabled: the first there is, else
  // the page's heading. Only a lost focus is put back: the cook may have moved on meanwhile.
  const heading = useRef<HTMLHeadingElement>(null);
  const reviewHeading = useRef<HTMLHeadingElement>(null);
  const progress = useRef<HTMLParagraphElement>(null);
  const addButton = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const [focus, setFocus] = useState<{
    on: () => readonly (HTMLElement | null | undefined)[];
    still?: boolean;
  } | null>(null);
  useLayoutEffect(() => {
    if (focus === null || !focusLost()) return;
    const target = focus.on().find((element) => element && !element.matches(':disabled'));
    (target ?? heading.current)?.focus({ preventScroll: focus.still ?? false });
  }, [focus]);
  // At the end of a run, without scrolling: the cook may be reading an earlier batch's rows.
  const focusReview = () => setFocus({ on: () => [reviewHeading.current], still: true });
  const focusProgress = () => setFocus({ on: () => [progress.current] });
  const inRow = (recipeId: string | undefined, selector: string) => [
    ...(list.current?.querySelectorAll<HTMLElement>(
      `li[data-recipe="${CSS.escape(recipeId ?? '')}"] ${selector}`,
    ) ?? []),
  ];

  useUnsavedChangesWarning(asking !== null || rows.some((row) => !row.closed));

  /** Ask `who`, for the whole run and for what is left of it: never whatever the default is by then. */
  const ask = async (batches: readonly TagBatchOut[], who: Reader['provider']) => {
    setProvider(who);
    const asked = offered.find((each) => each.provider === who);
    const failed: TagBatchOut[] = [];
    let queue = [...batches];
    let unusable = 0; // in a row
    focusProgress();
    stop.current = false;
    setStopping(false);
    setFailures([]);
    setNotice('');
    while (queue.length > 0 && !stop.current) {
      const [batch, ...rest] = queue as [TagBatchOut, ...TagBatchOut[]];
      setAsking(batch);
      setLeft([...rest, ...failed]);
      try {
        const out = await suggestTypeTags({
          recipe_ids: batch.recipe_ids,
          reader: who,
        });
        if (!here.current) return; // the cook left: no further call is made
        // A tag made since the list was read: its name is needed before it is shown.
        const listed = typeTagIds(queryClient.getQueryData(getListTagsQueryKey()));
        if (out.suggestions.some((found) => found.tag_ids.some((id) => !listed.has(id)))) {
          await tagList.refetch();
          if (!here.current) return;
        }
        unusable = 0;
        setRows((current) => [...current, ...rowsFrom(out)]);
        setSkipped((count) => count + out.skipped.length);
        queue = rest;
      } catch (error) {
        if (!here.current) return;
        const { message, goOn, code, busy } = callFailure(error);
        const instead =
          asked !== undefined && code !== null && ANOTHER_MAY_DO.has(code)
            ? insteadText(asked, offered)
            : null;
        const said = instead === null ? message : `${message} ${instead}`;
        const failure = { text: said, importId: busyImport(busy) };
        setFailures((current) =>
          current.some((was) => was.text === said) ? current : [...current, failure],
        );
        if (!goOn) break;
        failed.push(batch);
        queue = rest;
        unusable += 1;
        if (unusable === MAX_UNUSABLE && queue.length > 0) {
          setFailures((current) => [...current, { text: STOPPED, importId: null }]);
          break;
        }
      }
    }
    // The ones never asked about first, so that asking again does not begin with what failed.
    setLeft([...queue, ...failed]);
    setAsking(null);
    focusReview();
    void queryClient.invalidateQueries({ queryKey: getEstimateTagSuggestionsQueryKey() });
    void queryClient.invalidateQueries({ queryKey: getGetModelUsageQueryKey() });
  };

  const change = (recipeId: string, to: (row: Row) => Row) =>
    setRows((current) =>
      current.map((row) => (row.recipeId === recipeId ? to(withKnownTags(row, known)) : row)),
    );

  const chosen = toAdd(rows);
  const add = async () => {
    setAdding(true);
    setNotice('');
    setAddFailure('');
    try {
      const { results } = await acceptTypeTags({
        recipes: chosen.slice(0, MAX_ADDED_AT_ONCE).map((row) => ({
          recipe_id: row.recipeId,
          revision: row.revision,
          tag_ids: [...row.tagIds],
        })),
      });
      const added = results.filter((result) => result.status === 'added').length;
      const refused = results.length - added;
      setRows((current) => afterAdding(current, results));
      setNotice(
        `Type tags added to ${plural(added, 'recipe')}.` +
          (refused > 0 ? ` Not to ${refused}: see why below.` : ''),
      );
      // The shelves, search and the recipes themselves all show their tags.
      await queryClient.invalidateQueries();
      setFocus({ on: () => [reviewHeading.current] });
    } catch (error) {
      const { reason } = apiError(error);
      setAddFailure(
        reason !== null
          ? `Nothing was added. ${sentence(reason)}`
          : 'No answer from the server: check that it is running, then try again.',
      );
      setFocus({ on: () => [addButton.current] });
    }
    setAdding(false);
  };

  const untickedReady = rows.filter((row) => canTick(row) && !row.ticked).length;
  const choices = tagChoices(tags).filter(({ tag }) => tag.kind === 'type');

  return (
    <>
      <p className="back">
        <Link to="/">← Recipes</Link>
      </p>
      <h1 ref={heading} tabIndex={-1}>
        Suggest type tags
      </h1>
      <p className="muted">
        A model suggests type tags you already have. Only what you tick is added.
      </p>

      {left === null ? (
        <Start
          readers={offered}
          estimates={estimates}
          bare={bare.data}
          reviewed={rows}
          disabled={adding}
          failed={
            tagList.isError
              ? 'the recipes with no type tag'
              : readers.isError
                ? 'the models that suggest tags'
                : bare.isError
                  ? 'the recipes with no type tag'
                  : null
          }
          ready={tagList.isSuccess && readers.isSuccess}
          offers={offers}
          onStart={(batches, who) => void ask(batches, who)}
        />
      ) : (
        <Progress
          asking={asking}
          local={reader?.local ?? false}
          left={left}
          stopping={stopping}
          failures={failures}
          skipped={skipped}
          status={progress}
          onStop={() => {
            stop.current = true;
            setStopping(true);
            focusProgress();
          }}
          onAsk={() => provider !== null && void ask(left, provider)}
          onAnother={
            offered.some((each) => each.provider !== provider && each.problem === null)
              ? () => {
                  // What is left is asked about anew, at the other reader's cost; the rows stay.
                  setLeft(null);
                  setFailures([]);
                  // On the first button there is; on the heading while they load.
                  setFocus({
                    on: () => [
                      offers.current?.querySelector<HTMLButtonElement>('button:not(:disabled)'),
                    ],
                  });
                }
              : null
          }
        />
      )}

      <p role="status" className="live-status">
        {notice}
      </p>

      {rows.length > 0 && (
        <section aria-labelledby="review-heading" className="suggest-review">
          <div className="page-heading">
            <h2 id="review-heading" ref={reviewHeading} tabIndex={-1}>
              To review ({rows.length})
            </h2>
            {untickedReady > 0 && (
              <button
                type="button"
                className="button"
                disabled={adding}
                onClick={() => {
                  setRows((current) =>
                    current.map((row) =>
                      canTick(withKnownTags(row, known)) ? { ...row, ticked: true } : row,
                    ),
                  );
                  setFocus({ on: () => [addButton.current] });
                }}
              >
                Tick all {untickedReady} with tags
              </button>
            )}
          </div>
          <ul className="suggest-list" ref={list}>
            {rows.map((row, at) => (
              <SuggestionRow
                key={row.recipeId}
                row={row}
                choices={choices}
                busy={adding}
                onChange={(to) => change(row.recipeId, to)}
                onRemove={(tagId) => {
                  const chip = row.tagIds.indexOf(tagId);
                  change(row.recipeId, (r) => withoutTag(r, tagId));
                  setFocus({
                    on: () => {
                      const chips = inRow(row.recipeId, '.chip-remove');
                      return [chips[chip] ?? chips.at(-1), ...inRow(row.recipeId, 'select')];
                    },
                  });
                }}
                onSkip={() => {
                  const next = (rows[at + 1] ?? rows[at - 1])?.recipeId;
                  setRows((current) => current.filter((r) => r.recipeId !== row.recipeId));
                  setFocus({ on: () => inRow(next, '.suggest-skip') });
                }}
              />
            ))}
          </ul>
          <div className="suggest-actions">
            {addFailure !== '' && (
              <p role="alert" className="notice notice-error">
                {addFailure}
              </p>
            )}
            <button
              ref={addButton}
              type="button"
              className="button primary"
              disabled={adding || chosen.length === 0}
              onClick={() => void add()}
            >
              {chosen.length === 0
                ? 'Tick a recipe to add its tags'
                : `Add tags to ${plural(chosen.length, 'recipe')}`}
            </button>
          </div>
        </section>
      )}
      {left !== null && left.length === 0 && asking === null && rows.length === 0 && (
        <p>
          Nothing left to review. <Link to="/">See the shelves</Link>
        </p>
      )}
    </>
  );
}

/** One reader's estimate as the page has it: read, failed, or on its way. */
type Estimated = Pick<UseQueryResult<TagSuggestionEstimate>, 'data' | 'isError'>;

/** What the batches are likely to cost together; null for a local model, or when one is not known. */
function likelyOf(batches: readonly TagBatchOut[]): number | null {
  if (batches.some((batch) => batch.likely_usd === null)) return null;
  return batches.reduce((sum, batch) => sum + (batch.likely_usd ?? 0), 0);
}

/** Before a run: what it would send, and a button for each reader, saying to whom and at what cost; or why there is nothing to ask. */
function Start({
  readers,
  estimates,
  bare,
  reviewed,
  disabled,
  failed,
  ready,
  offers,
  onStart,
}: {
  readers: readonly Reader[];
  /** Each reader's own, in the same order. */
  estimates: readonly Estimated[];
  /** With no reader to ask: the server's own, for how many recipes there are. */
  bare: TagSuggestionEstimate | undefined;
  /** The recipes listed for review already, and so not asked about again. */
  reviewed: readonly Row[];
  disabled: boolean;
  /** The readers or the tags could not be loaded. */
  failed: string | null;
  ready: boolean;
  offers: RefObject<HTMLDivElement | null>;
  onStart: (batches: readonly TagBatchOut[], who: Reader['provider']) => void;
}) {
  if (failed !== null) return <LoadError what={failed} />;
  if (!ready) return <p role="status">Loading…</p>;
  // How many recipes there are and how many type tags is the same whoever reads them: from any
  // reader whose estimate came, so that one that failed hides no other (#577).
  const found = estimates.find((each) => each.data !== undefined)?.data ?? bare;
  const usable = readers.filter((reader) => reader.problem === null);
  const waiting = usable.some((reader) => estimates[readers.indexOf(reader)]?.isError !== true);
  if (found === undefined && waiting) return <p role="status">Loading…</p>;
  let untagged = '';
  if (found !== undefined) {
    const recipes = recipesIn(besides(found.batches, reviewed));
    if (recipes === 0 && reviewed.length > 0) return null;
    if (recipes === 0) return <p>Every recipe has a type tag: there is nothing to suggest.</p>;
    untagged = `${plural(recipes, 'recipe has', 'recipes have')} no type tag.`;
    if (found.type_tags === 0) {
      return (
        <p>
          {untagged} There are no type tags to suggest from: add one to a recipe in its form first.
        </p>
      );
    }
  }
  if (readers.length === 0) {
    return (
      <p>
        {untagged} No model is set up to suggest any: set RECIPEASY_EXTRACT_PROVIDER, or tag them
        yourself in each recipe&rsquo;s form.
      </p>
    );
  }
  return (
    <div className="model-reading" ref={offers}>
      {untagged !== '' && <p>{untagged}</p>}
      {readers.map((reader, at) => (
        <ReaderOffer
          key={reader.provider}
          reader={reader}
          estimate={estimates[at] ?? { data: undefined, isError: false }}
          reviewed={reviewed}
          disabled={disabled}
          onStart={(batches) => onStart(batches, reader.provider)}
        />
      ))}
    </div>
  );
}

/** One reader's button, with what it sends, where, and its likely cost: the import review's row (#577). */
function ReaderOffer({
  reader,
  estimate: own,
  reviewed,
  disabled,
  onStart,
}: {
  reader: Reader;
  /** This reader's own, never the default of the moment's: what its button sends is what it says. */
  estimate: Estimated;
  reviewed: readonly Row[];
  disabled: boolean;
  onStart: (batches: readonly TagBatchOut[]) => void;
}) {
  if (reader.problem !== null) {
    return (
      <div className="reader-row">
        <p className="muted">
          {reader.local ? 'The model on this PC' : 'Claude'} cannot be used now: {reader.problem}.
        </p>
      </div>
    );
  }
  if (own.data === undefined) {
    return (
      <div className="reader-row">
        {own.isError ? (
          <LoadError inline what={`what ${readerName(reader)} would be sent`} />
        ) : (
          <p role="status">Loading…</p>
        )}
      </div>
    );
  }
  const batches = besides(own.data.batches, reviewed);
  if (recipesIn(batches) === 0) return null;
  // The recipes left only: those listed for review already are not asked about again, nor paid for.
  const likely_usd = own.data.likely_usd === null ? null : likelyOf(batches);
  const estimate = { ...own.data, batches, likely_usd };
  const cost = costText(estimate);
  return (
    <div className="reader-row">
      <p>{sentText(estimate)}</p>
      {cost !== '' && <p>{cost}</p>}
      {reader.note !== null && <p className="muted">{reader.note}.</p>}
      {estimate.over_cap && (
        <p className="notice notice-error">
          This month&rsquo;s cap has no room for it: a call is only made if the most it could cost
          fits. Raise RECIPEASY_MODEL_MONTHLY_CAP_USD, or wait for next month.
        </p>
      )}
      <button
        className="button"
        type="button"
        disabled={disabled || estimate.over_cap}
        onClick={() => onStart(estimate.batches)}
      >
        Suggest tags with {readerName(reader)}
      </button>
    </div>
  );
}

/** During and after a run: what is being asked, what went wrong, and what is still to ask. */
function Progress({
  asking,
  local,
  left,
  stopping,
  failures,
  skipped,
  status,
  onStop,
  onAsk,
  onAnother,
}: {
  asking: TagBatchOut | null;
  local: boolean;
  left: readonly TagBatchOut[];
  stopping: boolean;
  failures: readonly Failure[];
  skipped: number;
  /** The line that says what is being asked, for the focus of a button that goes. */
  status: RefObject<HTMLParagraphElement | null>;
  onStop: () => void;
  onAsk: () => void;
  /** Back to every reader's button, for what is left; null when there is no other to use. */
  onAnother: (() => void) | null;
}) {
  const waiting = recipesIn(left);
  const notes: ReactNode[] = failures.map((failure) => (
    <p key={failure.text} role="alert" className="notice notice-error">
      {failure.text}
      {failure.importId !== null && (
        <>
          {' '}
          <Link to={`/imports/${encodeURIComponent(failure.importId)}`}>
            Open the import being read
          </Link>
        </>
      )}
    </p>
  ));
  if (skipped > 0) {
    notes.push(
      <p key="skipped" className="muted">
        {plural(skipped, 'recipe was', 'recipes were')} tagged or deleted meanwhile, and not sent.
      </p>,
    );
  }
  if (asking === null && waiting === 0 && notes.length === 0) return null;
  return (
    <div className="model-reading">
      <p role="status" className="live-status" ref={status} tabIndex={-1}>
        {asking !== null &&
          `Asking about ${plural(asking.recipe_ids.length, 'recipe')}… this can take ${
            local ? 'several minutes' : 'a minute'
          }.${
            waiting === 0
              ? ''
              : ` ${waiting} more ${stopping ? 'will not be asked about' : 'to go'}.`
          }`}
      </p>
      {asking !== null && (
        <p>
          <Elapsed key={asking.recipe_ids[0]} />
        </p>
      )}
      {notes}
      {asking !== null
        ? waiting > 0 && (
            <button className="button" type="button" disabled={stopping} onClick={onStop}>
              Stop after these
            </button>
          )
        : waiting > 0 && (
            <>
              <p>
                {plural(waiting, 'recipe')} left to ask about.{leftCost(left)}
              </p>
              <button className="button" type="button" onClick={onAsk}>
                Ask about the {waiting} left
              </button>{' '}
              {onAnother !== null && (
                <button className="button quiet" type="button" onClick={onAnother}>
                  Use another model
                </button>
              )}
            </>
          )}
    </div>
  );
}

function SuggestionRow({
  row,
  choices,
  busy,
  onChange,
  onRemove,
  onSkip,
}: {
  row: Row;
  choices: readonly TagChoice[];
  busy: boolean;
  onChange: (to: (row: Row) => Row) => void;
  onRemove: (tagId: string) => void;
  onSkip: () => void;
}) {
  const chosen = row.tagIds.flatMap((id) => choices.filter(({ tag }) => tag.id === id));
  return (
    <li aria-label={row.title} data-recipe={row.recipeId}>
      <div className="suggest-title">
        {/* In a tab of its own: leaving this page drops the suggestions. */}
        <a href={`/recipes/${row.recipeId}`} dir="auto" target="_blank" rel="noreferrer">
          {row.title}
        </a>
      </div>
      {row.problem !== null && <p className="notice notice-error">{row.problem}</p>}
      {row.problem === null && row.lost && (
        <p className="notice notice-error">
          A tag for it is not among your type tags now: it may have been deleted or merged.
        </p>
      )}
      {chosen.length > 0 ? (
        <ul className="chips" aria-label={`Tags for ${row.title}`}>
          {chosen.map(({ tag, place }) => (
            <li key={tag.id}>
              <span>
                <bdi>{tag.name}</bdi>
                {place.startsWith('under ') && <span className="muted"> {place}</span>}
              </span>
              <button
                type="button"
                className="chip-remove"
                aria-label={`Remove ${tag.name}`}
                disabled={busy || row.closed}
                onClick={() => onRemove(tag.id)}
              >
                ✕
              </button>
            </li>
          ))}
        </ul>
      ) : row.closed ? null : (
        <p className="muted">
          {row.lost
            ? 'No tag is left: choose another.'
            : row.edited
              ? 'No tag chosen.'
              : 'The model suggested no tag for it.'}
        </p>
      )}
      <div className="suggest-row-actions">
        {!row.closed && (
          <>
            <label className="suggest-tick">
              <input
                type="checkbox"
                checked={row.ticked}
                disabled={busy || !canTick(row)}
                onChange={(event) => {
                  const ticked = event.target.checked;
                  onChange((r) => ({ ...r, ticked }));
                }}
              />
              Add to this recipe
            </label>
            <select
              aria-label={`Another type tag for ${row.title}`}
              value=""
              disabled={busy || row.tagIds.length >= MAX_TAGS}
              onChange={(event) => {
                const tagId = event.target.value;
                onChange((r) => withTag(r, tagId));
              }}
            >
              <option value="">Choose another tag…</option>
              {choices
                .filter(({ tag }) => !row.tagIds.includes(tag.id))
                .map(({ tag, place }) => (
                  <option key={tag.id} value={tag.id}>
                    {place.startsWith('under ') ? `${tag.name} (${place})` : tag.name}
                  </option>
                ))}
            </select>
          </>
        )}
        <button type="button" className="button suggest-skip" disabled={busy} onClick={onSkip}>
          {row.closed ? 'Dismiss' : 'Skip'}
        </button>
      </div>
    </li>
  );
}
