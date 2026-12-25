/**
 * The models that can read an import or suggest tags (#442): Claude, and the ones on this PC. The
 * cook picks one each time; the app never goes from one to the other by itself.
 */
import { useListReaders } from '../api/generated/recipeasy';
import type { ReaderOut } from '../api/generated/recipeasy.schemas';

/** What a page needs to know of a reader, also while the list of them is not there. */
export type Reader = Pick<
  ReaderOut,
  'provider' | 'model' | 'text_model' | 'local' | 'problem' | 'picture_problem' | 'note'
>;

/** The readers, the default first. The server keeps what it found for a while, and so does this. */
export const useReaders = (enabled = true) =>
  useListReaders(undefined, { query: { enabled, staleTime: 60_000 } });

export const readerName = (reader: Pick<Reader, 'local'>): string =>
  reader.local ? 'the local model' : 'Claude';

/** "qwen2.5vl:7b for pictures and gemma3:12b for text", or the one model that does both. */
export function modelNames(reader: Pick<Reader, 'model' | 'text_model'>): string {
  return reader.text_model === null || reader.text_model === reader.model
    ? reader.model
    : `${reader.model} for pictures and ${reader.text_model} for text`;
}

/** What a reader is asked to read. A PDF may be scans or text, which only opening it tells. */
export type Work = 'picture' | 'pdf' | 'text';

/**
 * A reader as it is for this work (#442): on a PC without the model for pictures, the one for text
 * still reads text and suggests tags.
 */
export function forWork(reader: Reader, work: Work): Reader {
  const { text_model, picture_problem, problem, note } = reader;
  if (text_model === null || problem !== null) return reader;
  // With a note, the picture model does the text model's work: both are named.
  if (work === 'text')
    return note === null ? { ...reader, model: text_model, picture_problem: null } : reader;
  if (picture_problem === null) return reader;
  return work === 'picture'
    ? { ...reader, problem: picture_problem }
    : {
        ...reader,
        model: text_model,
        note: `Only a PDF with text in it, no scan. ${picture_problem}`,
      };
}

/** What reading an original of this type takes. */
export const workOf = (mediaType: string): Work =>
  mediaType.startsWith('image/') ? 'picture' : mediaType === 'application/pdf' ? 'pdf' : 'text';

/** What to say after Claude could not read something, when the models on this PC can: never done unasked. */
export function insteadText(
  failedWith: Pick<Reader, 'local'>,
  readers: readonly Reader[],
): string | null {
  const local = readers.find((reader) => reader.local && reader.problem === null);
  return failedWith.local || local === undefined
    ? null
    : 'The model on this PC can do it instead, for free. It is slower and makes more mistakes.';
}

/** Failures another reader may not have: Claude's credits, sign-in, caps, or a refusal of its own. */
export const ANOTHER_MAY_DO: ReadonlySet<string> = new Set([
  'model_auth',
  'model_unreachable',
  'model_failed',
  'model_busy',
  'over_budget',
  'over_import_cap',
]);

/** "2:05", for a reading that may take many minutes. */
export function elapsed(seconds: number): string {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
}
