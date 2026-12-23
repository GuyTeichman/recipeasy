import { useQueryClient } from '@tanstack/react-query';
import { type ReactNode, type RefObject, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router';
import {
  acceptTypeTags,
  getEstimateTagSuggestionsQueryKey,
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
import { type TagChoice, tagChoices } from '../recipe-form/tagChoices';
import { useUnsavedChangesWarning } from '../recipe-form/useUnsavedChangesWarning';
import {
  afterAdding,
  callFailure,
  canTick,
  leftCost,
  MAX_TAGS,
  modelName,
  recipesIn,
  type Row,
  rowsFrom,
  sentText,
  toAdd,
  withKnownTags,
  withoutTag,
  withTag,
} from '../tag-suggestions/suggestions';
import { plural, serverMessage } from '../text';

const NO_TAGS: TagNodeOut[] = [];
/** A reply that cannot be used is paid for: after this many in a row the run stops. */
const MAX_UNUSABLE = 2;
const STOPPED = 'Stopped, as two answers in a row could not be used.';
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
  // Never from the cache: a cost and a list of recipes from an earlier visit would mislead.
  const estimate = useEstimateTagSuggestions({ query: { gcTime: 0 } });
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
  const [failures, setFailures] = useState<string[]>([]);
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
  useEffect(() => {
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

  const ask = async (batches: readonly TagBatchOut[]) => {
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
        const out = await suggestTypeTags({ recipe_ids: batch.recipe_ids });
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
        const { message, goOn } = callFailure(error);
        setFailures((current) => (current.includes(message) ? current : [...current, message]));
        if (!goOn) break;
        failed.push(batch);
        queue = rest;
        unusable += 1;
        if (unusable === MAX_UNUSABLE && queue.length > 0) {
          setFailures((current) => [...current, STOPPED]);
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
      const message = serverMessage(error);
      setAddFailure(
        message !== null
          ? `Nothing was added. ${sentence(message)}`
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
        For the recipes with no type tag, on the Untagged shelf. A model suggests tags you already
        have; you accept, change or skip each one. Nothing is saved until you add it. A variant
        takes its recipe&rsquo;s tags.
      </p>

      {left === null ? (
        <Start
          estimate={estimate.data}
          failed={estimate.isError || tagList.isError}
          ready={tagList.isSuccess}
          onStart={(batches) => void ask(batches)}
        />
      ) : (
        <Progress
          asking={asking}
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
          onAsk={() => void ask(left)}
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
                className="button-link"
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
              <p role="alert" className="inline-error">
                {addFailure}
              </p>
            )}
            <button
              ref={addButton}
              type="button"
              className="button-link primary"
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

/** Before a run: what it would send, to whom, and its likely cost; or why there is nothing to ask. */
function Start({
  estimate,
  failed,
  ready,
  onStart,
}: {
  estimate: TagSuggestionEstimate | undefined;
  failed: boolean;
  ready: boolean;
  onStart: (batches: readonly TagBatchOut[]) => void;
}) {
  if (failed) {
    return (
      <p role="alert" className="error">
        Could not load what is untagged. Check that the server is running, then reload.
      </p>
    );
  }
  if (estimate === undefined || !ready) return <p role="status">Loading…</p>;
  const recipes = recipesIn(estimate.batches);
  if (recipes === 0) return <p>Every recipe has a type tag: there is nothing to suggest.</p>;
  const untagged = `${plural(recipes, 'recipe has', 'recipes have')} no type tag.`;
  if (estimate.type_tags === 0) {
    return (
      <p>
        {untagged} There are no type tags to suggest from: add one to a recipe in its form first.
      </p>
    );
  }
  if (estimate.provider === null) {
    return (
      <p>
        {untagged} No model is set up to suggest any: set RECIPEASY_EXTRACT_PROVIDER, or tag them
        yourself in each recipe&rsquo;s form.
      </p>
    );
  }
  const cost = costText(estimate);
  return (
    <div className="model-reading">
      <p>
        {untagged} {sentText(estimate)}
      </p>
      {cost !== '' && <p>{cost}</p>}
      {estimate.over_cap && (
        <p className="inline-error">
          This month&rsquo;s cap has no room for it: a call is only made if the most it could cost
          fits. Raise RECIPEASY_MODEL_MONTHLY_CAP_USD, or wait for next month.
        </p>
      )}
      <button type="button" disabled={estimate.over_cap} onClick={() => onStart(estimate.batches)}>
        Suggest tags with {modelName(estimate)}
      </button>
    </div>
  );
}

/** During and after a run: what is being asked, what went wrong, and what is still to ask. */
function Progress({
  asking,
  left,
  stopping,
  failures,
  skipped,
  status,
  onStop,
  onAsk,
}: {
  asking: TagBatchOut | null;
  left: readonly TagBatchOut[];
  stopping: boolean;
  failures: readonly string[];
  skipped: number;
  /** The line that says what is being asked, for the focus of a button that goes. */
  status: RefObject<HTMLParagraphElement | null>;
  onStop: () => void;
  onAsk: () => void;
}) {
  const waiting = recipesIn(left);
  const notes: ReactNode[] = failures.map((failure) => (
    <p key={failure} role="alert" className="inline-error">
      {failure}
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
          `Asking about ${plural(asking.recipe_ids.length, 'recipe')}… this can take a minute.${
            waiting === 0
              ? ''
              : ` ${waiting} more ${stopping ? 'will not be asked about' : 'to go'}.`
          }`}
      </p>
      {notes}
      {asking !== null
        ? waiting > 0 && (
            <button type="button" disabled={stopping} onClick={onStop}>
              Stop after these
            </button>
          )
        : waiting > 0 && (
            <>
              <p>
                {plural(waiting, 'recipe')} left to ask about.{leftCost(left)}
              </p>
              <button type="button" onClick={onAsk}>
                Ask about the {waiting} left
              </button>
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
      {row.problem !== null && <p className="inline-error">{row.problem}</p>}
      {row.problem === null && row.lost && (
        <p className="inline-error">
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
        <button type="button" className="button-link suggest-skip" disabled={busy} onClick={onSkip}>
          {row.closed ? 'Dismiss' : 'Skip'}
        </button>
      </div>
    </li>
  );
}
