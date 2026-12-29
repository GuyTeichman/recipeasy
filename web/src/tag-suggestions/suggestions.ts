/**
 * Reviewing the type tags a model suggests for untagged recipes (#288): the rows the cook accepts,
 * edits or skips, what the page says is sent and costs, and what it says of a run (#584). Pure, so
 * it is tested without rendering. The suggestions wait on the server; the cook's ticks and edits
 * live only on the page.
 */
import { apiError } from '../api/errors';
import type {
  AcceptedTagsOut,
  BusyOut,
  PendingSuggestionOut,
  TagBatchOut,
  TagRunOut,
  TagSuggestionEstimate,
} from '../api/generated/recipeasy.schemas';
import { busyOf, busyText, waitingText } from '../readers/busy';
import { sentence } from '../recipe-form/draft';
import { plural } from '../text';

/** The most tags one recipe is given at once (api/tag_suggestions.py). */
export const MAX_TAGS = 10;

/** One recipe under review. */
export interface Row {
  recipeId: string;
  title: string;
  /** The recipe as the model read it: tags are added only while it is still this one. */
  revision: number;
  tagIds: readonly string[];
  /** Whether the cook ticked it, to have its tags added. */
  ticked: boolean;
  /** Whether the cook changed what the model suggested. */
  edited: boolean;
  /** Why its tags were not added, when they were not. */
  problem: string | null;
  /** A tag it had is no longer a type tag (deleted, or merged into another), so it was dropped. */
  lost: boolean;
  /** The recipe changed or is gone: there is nothing left to do with this row but dismiss it. */
  closed: boolean;
  /** The recipe was saved since it was read: it can only be asked about again, or skipped. */
  changed: boolean;
}

const fresh = (found: PendingSuggestionOut): Row => ({
  recipeId: found.recipe_id,
  title: found.title,
  revision: found.revision,
  tagIds: found.tag_ids,
  ticked: false,
  edited: false,
  problem: null,
  lost: found.lost,
  closed: false,
  changed: found.changed,
});

/**
 * The suggestions waiting, as the server lists them, with what the cook did to each on this page
 * (`local`, by recipe): none ticked unless the cook ticked it. An edit holds while the suggestion is
 * the one it was made on; one the server no longer has stays only while it says why nothing was
 * added (its recipe deleted), until it is dismissed.
 */
export function rowsFrom(
  waiting: readonly PendingSuggestionOut[],
  local: Readonly<Record<string, Row>>,
): Row[] {
  const listed = new Set(waiting.map((found) => found.recipe_id));
  const rows = waiting.map((found) => {
    const was = local[found.recipe_id];
    return !found.changed && was !== undefined && !was.changed && was.revision === found.revision
      ? was
      : fresh(found);
  });
  const said = Object.values(local).filter(
    (row) => !listed.has(row.recipeId) && row.closed && row.problem !== null,
  );
  return [...rows, ...said];
}

/**
 * The row with only the tags that are type tags now (`known`, their ids). One deleted or merged in
 * another tab has no chip to remove, and would have the server refuse the recipe every time.
 */
export function withKnownTags(row: Row, known: ReadonlySet<string>): Row {
  const tagIds = row.tagIds.filter((id) => known.has(id));
  if (tagIds.length === row.tagIds.length) return row;
  return { ...row, tagIds, ticked: row.ticked && tagIds.length > 0, lost: true };
}

/** The row with a tag the cook chose, ticked: choosing one is saying it should be added. */
export function withTag(row: Row, tagId: string): Row {
  if (row.tagIds.includes(tagId) || row.tagIds.length >= MAX_TAGS) return row;
  return {
    ...row,
    tagIds: [...row.tagIds, tagId],
    ticked: true,
    edited: true,
    problem: null,
    lost: false,
  };
}

/** The row without a tag; with none left there is nothing to add, so it is not ticked. */
export function withoutTag(row: Row, tagId: string): Row {
  const tagIds = row.tagIds.filter((id) => id !== tagId);
  return { ...row, tagIds, ticked: row.ticked && tagIds.length > 0, edited: true };
}

export const canTick = (row: Row): boolean => !row.closed && !row.changed && row.tagIds.length > 0;
export const toAdd = (rows: readonly Row[]): Row[] =>
  rows.filter((row) => row.ticked && canTick(row));

const PROBLEMS: Record<Exclude<AcceptedTagsOut['status'], 'added'>, string> = {
  changed: 'This recipe was changed since the model read it, so nothing was added to it.',
  gone: 'This recipe was deleted, so nothing was added.',
  tag_gone: 'One of its tags was deleted, merged or is no longer a type tag, so nothing was added.',
};

/** The rows after the server answered: the added ones leave, a refused one stays and says why. */
export function afterAdding(rows: readonly Row[], results: readonly AcceptedTagsOut[]): Row[] {
  const status = new Map(results.map((result) => [result.recipe_id, result.status]));
  return rows.flatMap((row) => {
    const was = status.get(row.recipeId);
    if (was === undefined) return [row];
    if (was === 'added') return [];
    return [{ ...row, ticked: false, problem: PROBLEMS[was], closed: was !== 'tag_gone' }];
  });
}

export const recipesIn = (batches: readonly TagBatchOut[]): number =>
  batches.reduce((sum, batch) => sum + batch.recipe_ids.length, 0);

/** What is sent, and to whom, when the button is pressed. */
export function sentText(estimate: TagSuggestionEstimate): string {
  const names =
    recipesIn(estimate.batches) === 1
      ? 'its title and the names of its ingredients and sub-recipes'
      : 'their titles and the names of their ingredients and sub-recipes';
  const what = `${names}, and the names of your ${plural(estimate.type_tags, 'type tag')}`;
  return estimate.local
    ? `Runs on this PC (${estimate.model}): it reads ${what}. Nothing leaves this PC, and it costs nothing.`
    : `Sends ${what}, to Anthropic for ${estimate.model} to read. No notes, methods, sources or photos are sent.`;
}

/** Why a run was not started. */
export function callFailure(error: unknown): {
  message: string;
  code: string | null;
  /** What holds the model, when the server says (#583). */
  busy: BusyOut | null;
} {
  const { code, reason } = apiError(error);
  const busy = busyOf(error);
  return {
    message:
      busy !== null
        ? busyText(busy)
        : code === 'extraction_running'
          ? 'The model is reading something else. Try again when it is done.'
          : reason !== null
            ? sentence(reason)
            : 'No answer from the server, though it may have started the run. Check that it is running, then reload this page.',
    code,
    busy,
  };
}

/** Whether the run is queued or running: the page polls it only then. */
export const going = (run: TagRunOut | null | undefined): boolean =>
  run?.state === 'queued' || run?.state === 'running';

/** What its Stop does: a call on this PC is cut off; Claude's, paid for, is let finish (#584). */
export const stopLabel = (run: TagRunOut): string =>
  run.local ? 'Stop now' : 'Stop after this batch';

const batchOf = (run: TagRunOut) => `batch ${run.asking ?? run.batches_done + 1} of ${run.batches}`;

/**
 * What a run going on is doing: "Asking about batch 2 of 5… this can take a minute.", or what it
 * waits for between two batches.
 */
export function progressText(run: TagRunOut): string {
  if (run.stop_requested) {
    return run.local
      ? 'Stopping…'
      : `Stopping after ${run.batches === 1 ? 'this batch' : batchOf(run)}: it is paid for, so it is let finish and kept.`;
  }
  if (run.waiting !== null) {
    return waitingText(run.waiting, run.batches === 1 ? '' : ` before ${batchOf(run)}`);
  }
  if (run.state === 'queued') return 'Starting…';
  const what = run.batches === 1 ? plural(run.recipes, 'recipe') : batchOf(run);
  return `Asking about ${what}… this can take ${run.local ? 'several minutes' : 'a minute'}.`;
}

/** How a run ended, after how many of its batches: "Interrupted after 3 of 5 batches." */
export function endText(run: TagRunOut): string {
  const after =
    run.batches === 1
      ? ''
      : ` after ${run.batches_done} of ${plural(run.batches, 'batch', 'batches')}`;
  if (run.state === 'done') {
    return run.batches === 1 ? 'Done.' : `Done: all ${run.batches} batches asked about.`;
  }
  if (run.state === 'stopped') return `Stopped${after}.`;
  return run.error_code === 'interrupted' ? `Interrupted${after}.` : `Ended${after}.`;
}
