import { type UseQueryResult, useQueries, useQueryClient } from '@tanstack/react-query';
import { type RefObject, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link } from 'react-router';
import { apiError } from '../api/errors';
import { LoadError } from '../api/LoadError';
import {
  acceptTypeTags,
  clearTagSuggestions,
  getEstimateTagSuggestionsQueryKey,
  getEstimateTagSuggestionsQueryOptions,
  getGetModelUsageQueryKey,
  getGetTagRunQueryKey,
  getListTagSuggestionsQueryKey,
  skipTagSuggestion,
  startTagRun,
  stopTagRun,
  useEstimateTagSuggestions,
  useGetTagRun,
  useListTags,
  useListTagSuggestions,
} from '../api/generated/recipeasy';
import type {
  PendingSuggestionsOut,
  TagBatchOut,
  TagNodeOut,
  TagRunOut,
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
  callFailure,
  canTick,
  endText,
  going,
  MAX_TAGS,
  progressText,
  recipesIn,
  type Row,
  rowsFrom,
  sentText,
  stopLabel,
  toAdd,
  withKnownTags,
  withoutTag,
  withTag,
} from '../tag-suggestions/suggestions';
import { plural } from '../text';

const NO_TAGS: TagNodeOut[] = [];
/** How often a run going on is read again, as the import review reads a reading. */
export const POLL_MS = 2000;

/** Something that failed, as said; with the import the model is reading instead, to go to (#583). */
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

/** What the server's answer to a skip, a clear or a stop says went wrong, in the cook's words. */
const failedText = (error: unknown, what: string) => {
  const { reason } = apiError(error);
  return reason !== null
    ? `${what} ${sentence(reason)}`
    : `${what} No answer from the server: check that it is running, then try again.`;
};

/**
 * /suggest-tags: have the model suggest type tags for the recipes on the Untagged shelf (#288).
 * The page says what would be sent and its likely cost, and asks only when the button is pressed.
 * The run goes on on the server, one batch after another (#584): leaving or reloading the page
 * finds it where it is, and its suggestions wait there. The cook then ticks, edits or skips each
 * recipe; the ticks and edits live on this page only, and nothing is added before "Add tags".
 */
export function SuggestTagsPage() {
  const queryClient = useQueryClient();
  const readers = useReaders();
  const offered = (readers.data?.readers ?? []).map((each) => forWork(each, 'text'));
  // Each reader with a button of its own, as on the import review (#577), and its own estimate.
  // Never from the cache: a cost and a list of recipes from an earlier visit would mislead.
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
  const tagList = useListTags();
  const tags = Array.isArray(tagList.data) ? tagList.data : NO_TAGS;

  // The run started last, read again every 2 s only while it is queued or running.
  const runQuery = useGetTagRun({
    query: {
      staleTime: 0,
      refetchInterval: (query) => (going(query.state.data) ? POLL_MS : false),
    },
  });
  const run = runQuery.data ?? null;
  const waitingList = useListTagSuggestions({ query: { staleTime: 0 } });
  const waiting = waitingList.data?.suggestions;

  /** What the cook did to each suggestion on this page, by recipe: ticks, edits, why one was not added. */
  const [local, setLocal] = useState<Record<string, Row>>({});
  const known = typeTagIds(tags);
  const rows = rowsFrom(waiting ?? [], local).map((row) => withKnownTags(row, known));
  const [starting, setStarting] = useState(false);
  const [startFailure, setStartFailure] = useState<Failure | null>(null);
  const [adding, setAdding] = useState(false);
  const [notice, setNotice] = useState('');
  const [failure, setFailure] = useState('');
  const [addFailure, setAddFailure] = useState('');
  /** A run this page saw going on: how it ended is said, though it ended well. */
  const [watched, setWatched] = useState<string | null>(null);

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
  const focusProgress = () => setFocus({ on: () => [progress.current] });
  const inRow = (recipeId: string | undefined, selector: string) => [
    ...(list.current?.querySelectorAll<HTMLElement>(
      `li[data-recipe="${CSS.escape(recipeId ?? '')}"] ${selector}`,
    ) ?? []),
  ];

  // Leaving loses only what the cook ticked or changed here: the run and its suggestions stay.
  useUnsavedChangesWarning(rows.some((row) => !row.closed && (row.ticked || row.edited)));

  // Each batch done brings its suggestions; the end of the run, a new estimate and spend.
  const runId = run?.id;
  const done = run?.batches_done;
  const isGoing = going(run);
  // Not on opening: the list is read then anyway.
  const progressSeen = useRef<string | null>(null);
  useEffect(() => {
    if (runId === undefined) return;
    const now = `${runId} ${done} ${isGoing}`;
    const before = progressSeen.current;
    progressSeen.current = now;
    if (before === null || before === now) return;
    void queryClient.invalidateQueries({ queryKey: getListTagSuggestionsQueryKey() });
  }, [queryClient, runId, done, isGoing]);
  // A run seen going on: how it ends is said, and why an earlier start was refused is not.
  if (isGoing && runId !== undefined && watched !== runId) {
    setWatched(runId);
    setStartFailure(null);
  }
  const wasGoing = useRef<string | null>(null);
  useEffect(() => {
    if (isGoing && runId !== undefined) {
      wasGoing.current = runId;
      return;
    }
    if (wasGoing.current === null) return;
    wasGoing.current = null;
    void queryClient.invalidateQueries({ queryKey: getEstimateTagSuggestionsQueryKey() });
    void queryClient.invalidateQueries({ queryKey: getGetModelUsageQueryKey() });
    // At the end of a run, without scrolling: the cook may be reading an earlier batch's rows.
    setFocus({ on: () => [reviewHeading.current, progress.current], still: true });
  }, [queryClient, isGoing, runId]);

  // A tag made since the tags were read: its name is needed before it is shown.
  const lastLooked = useRef<unknown>(null);
  useEffect(() => {
    if (waiting === undefined || !tagList.isSuccess || lastLooked.current === waiting) return;
    lastLooked.current = waiting;
    const listed = typeTagIds(tagList.data);
    if (waiting.some((found) => found.tag_ids.some((id) => !listed.has(id)))) {
      void tagList.refetch();
    }
  }, [waiting, tagList]);

  /** The run as a start or a stop answered it: a poll under way was read before, and is dropped. */
  const setRun = async (to: TagRunOut) => {
    await queryClient.cancelQueries({ queryKey: getGetTagRunQueryKey() });
    queryClient.setQueryData(getGetTagRunQueryKey(), to);
  };
  const setWaiting = (to: (was: PendingSuggestionsOut) => PendingSuggestionsOut) =>
    queryClient.setQueryData<PendingSuggestionsOut>(getListTagSuggestionsQueryKey(), (was) =>
      was === undefined ? was : to(was),
    );
  const forget = async (ids: readonly string[]) => {
    const gone = new Set(ids);
    // A read under way would answer with them still there.
    await queryClient.cancelQueries({ queryKey: getListTagSuggestionsQueryKey() });
    setWaiting((was) => ({
      suggestions: was.suggestions.filter((found) => !gone.has(found.recipe_id)),
    }));
    setLocal((was) =>
      Object.fromEntries(Object.entries(was).filter(([recipeId]) => !gone.has(recipeId))),
    );
  };

  /** Start a run over `batches` with `who`: never whatever the default is by then. */
  const begin = async (batches: readonly (readonly string[])[], who: Reader['provider']) => {
    setStarting(true);
    setStartFailure(null);
    setNotice('');
    setFailure('');
    try {
      await setRun(await startTagRun({ reader: who, batches: batches.map((batch) => [...batch]) }));
      // What it priced is being asked about: a price shown later is read again.
      void queryClient.invalidateQueries({ queryKey: getEstimateTagSuggestionsQueryKey() });
      focusProgress();
    } catch (error) {
      const { message, code, busy } = callFailure(error);
      const asked = offered.find((each) => each.provider === who);
      const instead =
        asked !== undefined && code !== null && ANOTHER_MAY_DO.has(code)
          ? insteadText(asked, offered)
          : null;
      setStartFailure({
        text: instead === null ? message : `${message} ${instead}`,
        importId: busyImport(busy),
      });
      // Another tab or device may have started one: it is shown.
      if (code === 'run_going_on') void runQuery.refetch();
      setFocus({ on: () => [offers.current?.querySelector<HTMLElement>('[role="alert"]')] });
    }
    setStarting(false);
  };

  const stop = async () => {
    setFailure('');
    try {
      await setRun(await stopTagRun());
    } catch (error) {
      setFailure(failedText(error, 'The run was not stopped.'));
    }
    focusProgress();
  };

  const change = (recipeId: string, to: (row: Row) => Row) => {
    const row = rows.find((each) => each.recipeId === recipeId);
    if (row !== undefined) setLocal((was) => ({ ...was, [recipeId]: to(row) }));
  };

  /** The recipes whose suggestion is being let go: a second press sends nothing more. */
  const leaving = useRef(new Set<string>());
  const [letGo, setLetGo] = useState<ReadonlySet<string>>(new Set());
  /**
   * Let one suggestion go, on the server too, adding nothing. Its recipe is back in the estimate:
   * asked about again only through a priced offer, never from here.
   */
  const skip = async (row: Row, at: number) => {
    if (leaving.current.has(row.recipeId)) return;
    leaving.current.add(row.recipeId);
    setLetGo(new Set(leaving.current));
    const next = (rows[at + 1] ?? rows[at - 1])?.recipeId;
    setFailure('');
    try {
      await skipTagSuggestion(row.recipeId);
      await forget([row.recipeId]);
      setFocus({ on: () => inRow(next, '.suggest-skip') });
      void queryClient.invalidateQueries({ queryKey: getEstimateTagSuggestionsQueryKey() });
    } catch (error) {
      setFailure(failedText(error, 'It was not let go.'));
    } finally {
      leaving.current.delete(row.recipeId);
      setLetGo(new Set(leaving.current));
    }
  };

  const clearAll = async () => {
    // Those the server keeps: a row only saying why nothing was added is gone there already.
    const held = waiting?.length ?? 0;
    if (!window.confirm(`Let go of all ${plural(held, 'suggestion')}? No tag is added.`)) return;
    setFailure('');
    try {
      await clearTagSuggestions();
    } catch (error) {
      setFailure(failedText(error, 'Nothing was cleared.'));
      return;
    }
    queryClient.setQueryData<PendingSuggestionsOut>(getListTagSuggestionsQueryKey(), {
      suggestions: [],
    });
    setLocal({});
    setFocus({ on: () => [] });
    void queryClient.invalidateQueries({ queryKey: getEstimateTagSuggestionsQueryKey() });
  };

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
      const after = afterAdding(rows, results);
      setLocal(Object.fromEntries(after.map((row) => [row.recipeId, row])));
      // The server let the added ones go: they leave the list now, not at its next reading.
      await forget(results.filter((result) => result.status === 'added').map((r) => r.recipe_id));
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
  // An ended run is said when this page saw it go on, or when it did not end well.
  const shownRun =
    run !== null &&
    (isGoing ||
      watched === run.id ||
      run.state !== 'done' ||
      run.failures.length > 0 ||
      run.skipped > 0)
      ? run
      : null;
  const rest = shownRun !== null && !isGoing && shownRun.state !== 'done';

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

      {shownRun !== null && (
        <RunStatus run={shownRun} readers={offered} status={progress} onStop={() => void stop()} />
      )}

      {!isGoing && (
        <Start
          readers={offered}
          estimates={estimates}
          bare={bare.data}
          waiting={rows.length}
          rest={rest}
          disabled={adding || starting}
          failure={startFailure}
          failed={
            tagList.isError
              ? 'the recipes with no type tag'
              : readers.isError
                ? 'the models that suggest tags'
                : bare.isError
                  ? 'the recipes with no type tag'
                  : runQuery.isError || waitingList.isError
                    ? 'the tags suggested so far'
                    : null
          }
          ready={
            tagList.isSuccess && readers.isSuccess && runQuery.isSuccess && waitingList.isSuccess
          }
          offers={offers}
          onStart={(batches, who) =>
            void begin(
              batches.map((batch) => batch.recipe_ids),
              who,
            )
          }
        />
      )}

      <p role="status" className="live-status">
        {notice}
      </p>
      {failure !== '' && (
        <p role="alert" className="notice notice-error">
          {failure}
        </p>
      )}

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
                  setLocal((was) => ({
                    ...was,
                    ...Object.fromEntries(
                      rows
                        .filter((row) => canTick(row) && !row.ticked)
                        .map((row) => [row.recipeId, { ...row, ticked: true }]),
                    ),
                  }));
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
                busy={adding || letGo.has(row.recipeId)}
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
                onSkip={() => void skip(row, at)}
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
            </button>{' '}
            {/* While a run goes on, a later batch would still store its own: one at a time. */}
            <button
              type="button"
              className="button quiet"
              disabled={adding || isGoing}
              title={isGoing ? 'Once the run has ended' : undefined}
              onClick={() => void clearAll()}
            >
              Clear all
            </button>
          </div>
        </section>
      )}
      {/* Once a run has ended well, or the last of them were added, here. */}
      {!isGoing &&
        rows.length === 0 &&
        waiting !== undefined &&
        (shownRun?.state === 'done' || notice !== '') && (
          <p>
            Nothing left to review. <Link to="/">See the shelves</Link>
          </p>
        )}
    </>
  );
}

/** A run going on, or how it ended: its batch, what it waits for, what went wrong, and its Stop. */
function RunStatus({
  run,
  readers,
  status,
  onStop,
}: {
  run: TagRunOut;
  readers: readonly Reader[];
  /** The line that says what is being asked, for the focus of a button that goes. */
  status: RefObject<HTMLParagraphElement | null>;
  onStop: () => void;
}) {
  const on = going(run);
  const asked = readers.find((each) => each.provider === run.provider) ?? { local: run.local };
  const instead =
    run.error_code !== null && ANOTHER_MAY_DO.has(run.error_code)
      ? insteadText(asked, readers)
      : null;
  const waitingFor = on && run.waiting !== null ? run.waiting : null;
  const importId = busyImport(waitingFor);
  return (
    <div className="model-reading">
      <p role="status" className="live-status" ref={status} tabIndex={-1}>
        {on ? progressText(run) : endText(run)}
      </p>
      {on && run.state === 'running' && waitingFor === null && (
        <p>
          <Elapsed key={`${run.id}-${run.asking}`} />
        </p>
      )}
      {importId !== null && (
        <p>
          <Link to={`/imports/${encodeURIComponent(importId)}`}>Open the import being read</Link>
        </p>
      )}
      {run.error !== null && (
        <p role="alert" className="notice notice-error">
          {sentence(run.error)}
          {instead !== null && ` ${instead}`}
        </p>
      )}
      {run.failures.map((text) => (
        <p key={text} className="notice notice-error">
          {sentence(text)}
        </p>
      ))}
      {run.skipped > 0 && (
        <p className="muted">
          {plural(run.skipped, 'recipe was', 'recipes were')} tagged, deleted or suggested for
          meanwhile, and not sent.
        </p>
      )}
      {on && (
        <button className="button" type="button" disabled={run.stop_requested} onClick={onStop}>
          {stopLabel(run)}
        </button>
      )}
    </div>
  );
}

/** One reader's estimate as the page has it: read, failed, or on its way. */
type Estimated = Pick<UseQueryResult<TagSuggestionEstimate>, 'data' | 'isError' | 'isFetching'>;

/** Before a run: what it would send, and a button for each reader, saying to whom and at what cost; or why there is nothing to ask. */
function Start({
  readers,
  estimates,
  bare,
  waiting,
  rest,
  disabled,
  failure,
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
  /** How many suggestions wait for review: their recipes are not in the estimate, nor asked again. */
  waiting: number;
  /** A run ended before it asked about everything: the buttons ask about the rest. */
  rest: boolean;
  disabled: boolean;
  /** Why the last run asked for was not started. */
  failure: Failure | null;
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
  const loading = usable.some((reader) => estimates[readers.indexOf(reader)]?.isError !== true);
  if (found === undefined && loading) return <p role="status">Loading…</p>;
  let untagged = '';
  if (found !== undefined) {
    // The server leaves out the recipes with a suggestion waiting: they are not asked about again.
    const recipes = recipesIn(found.batches);
    if (recipes === 0 && waiting > 0) return null;
    if (recipes === 0) return <p>Every recipe has a type tag: there is nothing to suggest.</p>;
    untagged =
      waiting > 0
        ? `${plural(recipes, 'more recipe has', 'more recipes have')} no type tag.`
        : `${plural(recipes, 'recipe has', 'recipes have')} no type tag.`;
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
      {failure !== null && (
        <p role="alert" className="notice notice-error" tabIndex={-1}>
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
      )}
      {readers.map((reader, at) => (
        <ReaderOffer
          key={reader.provider}
          reader={reader}
          estimate={estimates[at] ?? { data: undefined, isError: false, isFetching: false }}
          rest={rest}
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
  estimate,
  rest,
  disabled,
  onStart,
}: {
  reader: Reader;
  /** This reader's own, never the default of the moment's: what its button sends is what it says. */
  estimate: Estimated;
  rest: boolean;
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
  const own = estimate.data;
  if (own === undefined) {
    return (
      <div className="reader-row">
        {estimate.isError ? (
          <LoadError inline what={`what ${readerName(reader)} would be sent`} />
        ) : (
          <p role="status">Loading…</p>
        )}
      </div>
    );
  }
  if (recipesIn(own.batches) === 0) return null;
  const cost = costText(own);
  return (
    <div className="reader-row">
      <p>{sentText(own)}</p>
      {cost !== '' && <p>{cost}</p>}
      {reader.note !== null && <p className="muted">{reader.note}.</p>}
      {own.over_cap && (
        <p className="notice notice-error">
          This month&rsquo;s cap has no room for it: a call is only made if the most it could cost
          fits. Raise RECIPEASY_MODEL_MONTHLY_CAP_USD, or wait for next month.
        </p>
      )}
      <button
        className="button"
        type="button"
        // A price being read again may change: never start on the one before.
        disabled={disabled || own.over_cap || estimate.isFetching}
        onClick={() => onStart(own.batches)}
      >
        {rest ? 'Ask about the rest with' : 'Suggest tags with'} {readerName(reader)}
      </button>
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
        {/* In a tab of its own: leaving this page drops what the cook ticked and changed. */}
        <a href={`/recipes/${row.recipeId}`} dir="auto" target="_blank" rel="noreferrer">
          {row.title}
        </a>
      </div>
      {row.problem !== null && <p className="notice notice-error">{row.problem}</p>}
      {row.changed && (
        <p className="notice notice-error">
          Changed since this was suggested: let it go, and ask about it again with the rest.
        </p>
      )}
      {row.problem === null && !row.changed && row.lost && (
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
                disabled={busy || row.closed || row.changed}
                onClick={() => onRemove(tag.id)}
              >
                ✕
              </button>
            </li>
          ))}
        </ul>
      ) : row.closed || row.changed ? null : (
        <p className="muted">
          {row.lost
            ? 'No tag is left: choose another.'
            : row.edited
              ? 'No tag chosen.'
              : 'The model suggested no tag for it.'}
        </p>
      )}
      <div className="suggest-row-actions">
        {!row.closed && !row.changed && (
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
          {row.closed ? 'Dismiss' : row.changed ? 'Let go, to ask again' : 'Skip'}
        </button>
      </div>
    </li>
  );
}
