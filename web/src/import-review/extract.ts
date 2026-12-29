/**
 * What the import review says about having a model read the original (#45): which model, where the
 * original goes, and what it is likely to cost. Money is shown in cents, rounded up, so the app
 * never shows less than it spends.
 */
import type { QueryClient } from '@tanstack/react-query';
import { apiError } from '../api/errors';
import {
  getEstimateExtractionQueryKey,
  getGetModelUsageQueryKey,
  getListImportsQueryKey,
} from '../api/generated/recipeasy';
import type {
  ExtractionEstimate,
  ImportJobOut,
  ModelUsageOut,
  ReadingOut,
} from '../api/generated/recipeasy.schemas';
import { busyOf, busyText } from '../readers/busy';
import { modelNames, type Reader, readerName } from '../readers/readers';
import { sentence } from '../recipe-form/draft';

export const REPLACE_QUESTION =
  'Read the original again? The draft here, and any changes you made to it, will be replaced. Other recipes found in the same original that are still in review are discarded, with any progress and photos saved on them.';

/** What reading again asks first: a file's step photos go with the draft, a page's stay (#310). */
export function replaceQuestion(job: ImportJobOut): string {
  const chosen = (job.step_photos ?? []).filter((photo) => photo.accepted).length;
  if (chosen === 0) return REPLACE_QUESTION;
  const [which, is] =
    chosen === 1
      ? ['step photo you chose to use', 'is']
      : [`${chosen} step photos you chose to use`, 'are'];
  const file = job.media_type === 'application/pdf' || job.media_type.startsWith('image/');
  return `${REPLACE_QUESTION} The ${which} ${is} ${
    file
      ? 'deleted too.'
      : 'kept, but may end up on no step, for you to place: when the steps were changed since the import, or the new draft has more or fewer.'
  }`;
}

export const REPLACE_TYPED_QUESTION =
  'Read the original? What you typed here will be replaced by what the model reads.';

/** The refusals the server names, in the cook's words (the server's own name an import by its id). */
const REFUSALS: Record<string, string> = {
  has_draft: 'This import already has a draft: press Read again to replace it.',
  changed:
    'The import was changed while the model read it, so the reading was not kept. Try again.',
  extraction_running: 'Another reading is running. Try again when it is done.',
  import_reading: 'The model is reading this import. It can be changed once the reading ends.',
  not_failed: 'There is no failed reading to try again: the page was behind. Look at it again.',
  is_sibling: 'This recipe was found in another import: read that one again.',
};

const UNREACHABLE = 'Could not read it: check that the server is running, then try again.';

/** The button: "Read with Claude", or "Read again with …" when there is a draft to replace. */
export function extractLabel(reader: Pick<Reader, 'local'>, again: boolean): string {
  return `Read ${again ? 'again ' : ''}with ${readerName(reader)}`;
}

/** Where the original goes when the button is pressed. */
export function whereText(reader: Reader): string {
  return reader.local
    ? `Runs on this PC (${modelNames(reader)}): the original never leaves it, and it costs nothing. ` +
        'It takes minutes and misreads more, so check every amount.'
    : `Sends the original to Anthropic for ${reader.model} to read.`;
}

/** Dollars, rounded up to the cent. */
export function dollars(usd: number): string {
  const cents = Math.ceil(Math.round(usd * 1_000_000) / 10_000);
  return `$${(cents / 100).toFixed(2)}`;
}

/** The likely cost and the month so far; empty for a local model, or while it is not known. */
export function costText(estimate: ExtractionEstimate | undefined): string {
  if (!estimate || estimate.likely_usd === null) return '';
  const likely =
    estimate.likely_usd < 0.01 ? 'Under $0.01' : `About ${dollars(estimate.likely_usd)}`;
  const month =
    estimate.month_spent_usd === null || estimate.monthly_cap_usd === null
      ? ''
      : ` This month: ${dollars(estimate.month_spent_usd)} of ${dollars(estimate.monthly_cap_usd)}.`;
  return `${likely}.${month}`;
}

/** The Settings line: the cloud's spend this month; empty while it is not known, or with no model. */
export function monthText(usage: ModelUsageOut): string {
  return usage.month_spent_usd === null || usage.monthly_cap_usd === null
    ? ''
    : `this month: ${dollars(usage.month_spent_usd)} of ${dollars(usage.monthly_cap_usd)}.`;
}

/** Whether a reading goes on (#360): asked for, or running on the server. */
export function goingOn(reading: Pick<ReadingOut, 'state'> | undefined): boolean {
  return reading?.state === 'queued' || reading?.state === 'running';
}

/** What the review says while the model reads the import. */
export function readingText(local: boolean): string {
  return local
    ? 'Reading on this PC… this can take several minutes.'
    : 'Reading with the model… this can take a minute or two.';
}

/**
 * Beside "Try again" (#360), as the server says what it sends now (`retry_sends`): free only when
 * every reply it needs had arrived, for the same reader, models and translating setting; with only
 * the step-inputs question left, that is asked; else the original is sent again, at its likely cost.
 */
export function retryText(
  reading: Pick<ReadingOut, 'retry_sends'>,
  reader: Pick<Reader, 'local'> | null,
  cost: string,
): string {
  const local = reader === null || reader.local;
  if (reading.retry_sends === 'nothing')
    return "Reads the model's reply again, which had arrived: nothing is sent, and it costs nothing more.";
  if (reading.retry_sends === 'steps')
    return local
      ? "Reads the model's reply again, which had arrived, and asks it what each step uses."
      : "Reads the model's reply again, which had arrived, and asks Anthropic one short question about the steps, at a small cost.";
  if (local) return 'Reads it again on this PC.';
  return `Sends the original to Anthropic again.${cost ? ` ${cost}` : ''}`;
}

/**
 * Why the reading failed, in the server's words when it gave any; what holds the model when it says
 * (#583). `here` is the import of the page it is shown on.
 */
export function extractFailure(error: unknown, here?: string): string {
  const busy = busyOf(error);
  if (busy !== null) return busyText(busy, here);
  const { code, detail } = apiError(error);
  const refusal = code !== null ? REFUSALS[code] : undefined;
  if (refusal !== undefined) return refusal;
  return detail !== null ? sentence(detail) : UNREACHABLE;
}

/**
 * What a reading that ended changes beyond its import: the imports in review (it may have found
 * variants), the likely cost of another, and what was spent this month.
 */
export function afterReading(queryClient: QueryClient, importId: string) {
  return Promise.all([
    queryClient.invalidateQueries({ queryKey: getListImportsQueryKey() }),
    queryClient.invalidateQueries({ queryKey: getEstimateExtractionQueryKey(importId) }),
    queryClient.invalidateQueries({ queryKey: getGetModelUsageQueryKey() }),
  ]);
}
