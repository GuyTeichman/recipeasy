import { useQueryClient } from '@tanstack/react-query';
import { type ReactNode, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router';
import {
  acceptTypeTags,
  getEstimateTagSuggestionsQueryKey,
  getGetModelUsageQueryKey,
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
  withoutTag,
  withTag,
} from '../tag-suggestions/suggestions';
import { plural, serverMessage } from '../text';

const NO_TAGS: TagNodeOut[] = [];
const MAX_ADDED_AT_ONCE = 1000; // the server's limit (api/tag_suggestions.py)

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

  const [rows, setRows] = useState<Row[]>([]);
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
  useUnsavedChangesWarning(asking !== null || rows.some((row) => !row.closed));

  const ask = async (batches: readonly TagBatchOut[]) => {
    const failed: TagBatchOut[] = [];
    let queue = [...batches];
    stop.current = false;
    setStopping(false);
    setFailures([]);
    setNotice('');
    while (queue.length > 0 && !stop.current) {
      const [batch, ...rest] = queue as [TagBatchOut, ...TagBatchOut[]];
      setAsking(batch);
      setLeft([...failed, ...rest]);
      try {
        const out = await suggestTypeTags({ recipe_ids: batch.recipe_ids });
        if (!here.current) return; // the cook left: no further call is made
        setRows((current) => [...current, ...rowsFrom(out, tags)]);
        setSkipped((count) => count + out.skipped.length);
        queue = rest;
      } catch (error) {
        if (!here.current) return;
        const { message, goOn } = callFailure(error);
        setFailures((current) => (current.includes(message) ? current : [...current, message]));
        if (!goOn) break;
        failed.push(batch);
        queue = rest;
      }
    }
    setLeft([...failed, ...queue]);
    setAsking(null);
    void queryClient.invalidateQueries({ queryKey: getEstimateTagSuggestionsQueryKey() });
    void queryClient.invalidateQueries({ queryKey: getGetModelUsageQueryKey() });
  };

  const change = (recipeId: string, to: (row: Row) => Row) =>
    setRows((current) => current.map((row) => (row.recipeId === recipeId ? to(row) : row)));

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
    } catch (error) {
      const message = serverMessage(error);
      setAddFailure(
        message !== null
          ? `Nothing was added. ${sentence(message)}`
          : 'Could not add the tags: check that the server is running, then try again.',
      );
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
      <h1>Suggest type tags</h1>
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
          onStop={() => {
            stop.current = true;
            setStopping(true);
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
            <h2 id="review-heading">To review ({rows.length})</h2>
            {untickedReady > 0 && (
              <button
                type="button"
                className="button-link"
                disabled={adding}
                onClick={() =>
                  setRows((current) =>
                    current.map((row) => (canTick(row) ? { ...row, ticked: true } : row)),
                  )
                }
              >
                Tick all {untickedReady} with tags
              </button>
            )}
          </div>
          <ul className="suggest-list">
            {rows.map((row) => (
              <SuggestionRow
                key={row.recipeId}
                row={row}
                choices={choices}
                busy={adding}
                onChange={(to) => change(row.recipeId, to)}
                onSkip={() =>
                  setRows((current) => current.filter((r) => r.recipeId !== row.recipeId))
                }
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
  onStop,
  onAsk,
}: {
  asking: TagBatchOut | null;
  left: readonly TagBatchOut[];
  stopping: boolean;
  failures: readonly string[];
  skipped: number;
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
      <p role="status" className="live-status">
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
                {plural(waiting, 'recipe was', 'recipes were')} not read.{leftCost(left)}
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
  onSkip,
}: {
  row: Row;
  choices: readonly TagChoice[];
  busy: boolean;
  onChange: (to: (row: Row) => Row) => void;
  onSkip: () => void;
}) {
  const chosen = row.tagIds.flatMap((id) => choices.filter(({ tag }) => tag.id === id));
  return (
    <li aria-label={row.title}>
      <div className="suggest-title">
        {/* In a tab of its own: leaving this page drops the suggestions. */}
        <a href={`/recipes/${row.recipeId}`} target="_blank" rel="noreferrer">
          {row.title}
        </a>
      </div>
      {row.problem !== null && <p className="inline-error">{row.problem}</p>}
      {chosen.length > 0 ? (
        <ul className="chips" aria-label={`Tags for ${row.title}`}>
          {chosen.map(({ tag, place }) => (
            <li key={tag.id}>
              <span>
                {tag.name}
                {place.startsWith('under ') && <span className="muted"> {place}</span>}
              </span>
              <button
                type="button"
                className="chip-remove"
                aria-label={`Remove ${tag.name}`}
                disabled={busy || row.closed}
                onClick={() => onChange((r) => withoutTag(r, tag.id))}
              >
                ✕
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">
          {row.edited ? 'No tag chosen.' : 'The model suggested no tag for it.'}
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
        <button type="button" className="button-link" disabled={busy} onClick={onSkip}>
          {row.closed ? 'Dismiss' : 'Skip'}
        </button>
      </div>
    </li>
  );
}
