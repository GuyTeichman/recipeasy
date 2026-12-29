/**
 * What holds the model when a model action is refused with 409 `extraction_running` (#583): an
 * import's reading, tag suggestions, or another program on this PC, and since when. The server
 * says it in `busy`; an older one does not, and the page then says what it always said.
 */
import { apiError } from '../api/errors';
import { type BusyOut, BusyOutKind } from '../api/generated/recipeasy.schemas';

const KINDS: readonly string[] = Object.values(BusyOutKind);

const textOrNull = (value: unknown): value is string | null =>
  value === null || typeof value === 'string';

function isBusy(value: unknown): value is BusyOut {
  if (typeof value !== 'object' || value === null) return false;
  const { kind, import_id, title, elapsed_s } = value as Record<string, unknown>;
  return (
    typeof kind === 'string' &&
    KINDS.includes(kind) &&
    textOrNull(import_id) &&
    textOrNull(title) &&
    (elapsed_s === null || (typeof elapsed_s === 'number' && Number.isFinite(elapsed_s)))
  );
}

/** What holds the model, as the refusal says; null for another failure, or one that does not say. */
export function busyOf(error: unknown): BusyOut | null {
  const { code, info } = apiError(error);
  if (code !== 'extraction_running' || typeof info !== 'object' || info === null) return null;
  const { busy } = info as { busy?: unknown };
  return isBusy(busy) ? busy : null;
}

/** "started 4 minutes ago": whole minutes, whole hours from the first. */
export function startedAgo(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  if (minutes < 1) return 'started just now';
  if (minutes < 60) return `started ${minutes} minute${minutes === 1 ? '' : 's'} ago`;
  const hours = Math.floor(minutes / 60);
  return `started ${hours} hour${hours === 1 ? '' : 's'} ago`;
}

const since = (busy: BusyOut) => (busy.elapsed_s === null ? '' : `, ${startedAgo(busy.elapsed_s)}`);

const titled = (busy: BusyOut, here?: string) =>
  busy.import_id !== null && busy.import_id === here
    ? 'this import'
    : busy.title !== null && busy.title.trim() !== ''
      ? `“${busy.title}”`
      : 'another import';

/** A tag run in the background names its batch (#584); an older server, or a call, does not. */
const tagWork = (busy: BusyOut) =>
  typeof busy.batch === 'number' && typeof busy.batches === 'number'
    ? busy.batches > 1
      ? `suggesting type tags, batch ${busy.batch} of ${busy.batches}`
      : 'suggesting type tags'
    : 'suggesting tags';

/**
 * The refusal in the cook's words: "The model is suggesting tags, started 4 minutes ago. Try again
 * when it is done." `here` is the import of the page it is shown on. A title is plain text, shown as
 * text: nothing in it is read as markup.
 */
export function busyText(busy: BusyOut, here?: string): string {
  const what = {
    import_reading: () => `The model is reading ${titled(busy, here)}`,
    tag_suggestions: () => `The model is ${tagWork(busy)}`,
    batch_import: () => 'A batch import on this PC is using the model',
    other_process: () => 'Another program on this PC is using the model',
  }[busy.kind]();
  return `${what}${since(busy)}. Try again when it is done.`;
}

/**
 * What a tag run waits for between two batches (#584): "Waiting for the model before batch 3 of 5:
 * it is reading “Invented sponge”, started 2 minutes ago." `before` names the batch, when there is
 * one to name. Nothing to try again: the run goes on by itself.
 */
export function waitingText(busy: BusyOut, before = ''): string {
  const what = {
    import_reading: () => `it is reading ${titled(busy)}`,
    tag_suggestions: () => `it is ${tagWork(busy)}`,
    batch_import: () => 'a batch import on this PC is using it',
    other_process: () => 'another program on this PC is using it',
  }[busy.kind]();
  return `Waiting for the model${before}: ${what}${since(busy)}.`;
}

/** The import to go to from the refusal: another one being read, never the page's own. */
export function busyImport(busy: BusyOut | null, here?: string): string | null {
  if (busy?.kind !== 'import_reading' || busy.import_id === null) return null;
  return busy.import_id === here ? null : busy.import_id;
}
