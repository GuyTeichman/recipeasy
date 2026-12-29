/**
 * Reviewing the type tags a model suggests for untagged recipes (#288): the rows the cook accepts,
 * edits or skips, and what the page says is sent and costs. Pure, so it is tested without rendering.
 * Suggestions live only here until accepted.
 */
import { apiError } from '../api/errors';
import type {
  AcceptedTagsOut,
  BusyOut,
  TagBatchOut,
  TagSuggestionEstimate,
  TagSuggestionsOut,
} from '../api/generated/recipeasy.schemas';
import { dollars } from '../import-review/extract';
import { busyOf, busyText } from '../readers/busy';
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
}

/** One call's suggestions as rows, none ticked: nothing is added unless the cook says so. */
export function rowsFrom(out: TagSuggestionsOut): Row[] {
  return out.suggestions.map((found) => ({
    recipeId: found.recipe_id,
    title: found.title,
    revision: found.revision,
    tagIds: found.tag_ids,
    ticked: false,
    edited: false,
    problem: null,
    lost: false,
    closed: false,
  }));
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

export const canTick = (row: Row): boolean => !row.closed && row.tagIds.length > 0;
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

/** The batches without the recipes already listed for review: another reader is not asked again. */
export function besides(batches: readonly TagBatchOut[], rows: readonly Row[]): TagBatchOut[] {
  const listed = new Set(rows.map((row) => row.recipeId));
  return batches.flatMap((batch) => {
    const recipe_ids = batch.recipe_ids.filter((id) => !listed.has(id));
    return recipe_ids.length === 0 ? [] : [{ ...batch, recipe_ids }];
  });
}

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

/** What the batches still to be read are likely to cost; '' for a local model. */
export function leftCost(batches: readonly TagBatchOut[]): string {
  if (batches.some((batch) => batch.likely_usd === null)) return '';
  const usd = batches.reduce((sum, batch) => sum + (batch.likely_usd ?? 0), 0);
  return usd < 0.01 ? ' Under $0.01.' : ` About ${dollars(usd)}.`;
}

/** Why a call failed, and whether the next batch may still go well (the model answered badly once). */
export function callFailure(error: unknown): {
  message: string;
  goOn: boolean;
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
            : 'No answer from the server, though it may have asked the model. Check that it is running before you ask again.',
    goOn: code === 'unusable_reply',
    code,
    busy,
  };
}
