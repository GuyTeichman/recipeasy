import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useEffectEvent, useState } from 'react';
import { Link } from 'react-router';
import {
  extractImport,
  getGetImportQueryKey,
  getGetImportQueryOptions,
  getGetImportReadingQueryKey,
  retryExtraction,
  useEstimateExtraction,
  useGetImportReading,
} from '../api/generated/recipeasy';
import { apiError } from '../api/errors';
import type { ImportJobOut, ReadingOut } from '../api/generated/recipeasy.schemas';
import { busyImport, busyOf } from '../readers/busy';
import { Elapsed } from '../readers/Elapsed';
import { sentence } from '../recipe-form/draft';
import {
  ANOTHER_MAY_DO,
  forWork,
  insteadText,
  type Reader,
  useReaders,
  workOf,
} from '../readers/readers';
import {
  afterReading,
  costText,
  extractFailure,
  extractLabel,
  goingOn,
  readingText,
  replaceQuestion,
  REPLACE_TYPED_QUESTION,
  retryText,
  whereText,
} from './extract';

/** How often to look at a reading that goes on (#360): it runs on the server, the page only follows it. */
export const POLL_MS = 2000;

/**
 * Have a model read the original (#45, #442): each there is, where it goes, what it may cost. The
 * reading runs on the server (#360): asked for, it is followed until it ends, here or after a reload,
 * and a failed one says why and can be tried again.
 */
export function ModelReading({
  job,
  dirty,
  reading,
  setReading,
  setReplaceable,
  onRead,
}: {
  job: ImportJobOut;
  dirty: boolean;
  /** Asked for on this page and not seen to end yet. */
  reading: boolean;
  setReading: (reading: boolean) => void;
  /** Whether a reading may replace what is typed now: the cook agreed to it, until it fails. */
  setReplaceable: (replaceable: boolean) => void;
  onRead: (importId: string, readAt: string | null) => void;
}) {
  const queryClient = useQueryClient();
  const { extraction } = job;
  const sibling = job.extracted_from !== null;
  const found = useReaders(extraction.state !== 'off' && !sibling);
  // Refused before it started (a draft, another reading), in the server's words.
  const [refusal, setRefusal] = useState<{
    message: string;
    reader: Reader;
    code: string | null;
    /** The other import the model is reading (#583), to go to. */
    busyWith?: string | null;
  } | null>(null);
  // A request on its way, before the server has said it started.
  const [asking, setAsking] = useState(false);
  // Its answer lost on the way: said only if the server shows no reading started all the same, which
  // it tells by the reading it shows: none, or the one there was before the request (its start).
  const [lost, setLost] = useState<{
    message: string;
    reader: Reader;
    before: string | null;
  } | null>(null);
  const going = goingOn(job.reading);
  // Followed while it goes on, here or in another window, a few columns at a time.
  const following = going || (reading && !asking);
  const polled = useGetImportReading(job.id, {
    query: { enabled: following, refetchInterval: POLL_MS, staleTime: 0 },
  });
  /** The import as the reading left it, read again from the server. */
  const reread = useEffectEvent(() =>
    queryClient.fetchQuery({ ...getGetImportQueryOptions(job.id), staleTime: 0 }),
  );
  const settle = useEffectEvent((now: ReadingOut, out: ImportJobOut) => {
    queryClient.setQueryData(getGetImportQueryKey(job.id), out);
    if (reading) {
      setReading(false);
      if (now.state === 'done') onRead(job.id, out.model_read_at);
      else setReplaceable(false);
      if (lost !== null && (now.state === null || now.started_at === lost.before))
        setRefusal({ message: lost.message, reader: lost.reader, code: null });
      setLost(null);
    }
    void afterReading(queryClient, job.id);
  });
  const now = polled.data;
  useEffect(() => {
    // Seen to end: the import is read again, its draft (or why it failed) with it.
    if (now === undefined || goingOn(now) || !following) return;
    let here = true;
    const end = async () => {
      const out = await reread();
      if (here) settle(now, out);
    };
    end().catch(() => undefined); // the next poll, or the page's own reload, looks again
    return () => {
      here = false;
    };
  }, [now, following]);
  if (extraction.state === 'off') return null;
  if (sibling) {
    return (
      <p className="model-reading">
        This recipe was found in another import&rsquo;s original. To read it again, read{' '}
        <Link to={`/imports/${job.extracted_from}`}>the import it was found in</Link>.
      </p>
    );
  }
  const work = workOf(job.media_type);
  const readers = found.data?.readers.length
    ? found.data.readers.map((reader) => forWork(reader, work))
    : defaultOnly(job);
  const again = job.draft !== null || job.draft_raw !== null;
  // The server's model is busy with this import some other way: wait, as for a reading.
  const elsewhere = extraction.state === 'running' && !going && !reading;
  const busy = asking || reading || going || elsewhere;
  const readWith = readers.find((reader) => reader.provider === job.reading.provider) ?? null;
  const start = async (reader: Reader | null, ask: () => Promise<ReadingOut>) => {
    setAsking(true);
    setReading(true);
    setReplaceable(true);
    setRefusal(null);
    setLost(null);
    const importKey = getGetImportQueryKey(job.id);
    const readingKey = getGetImportReadingQueryKey(job.id);
    try {
      const started = await ask();
      // The page follows it now, from this: a reading seen before is not taken for its end.
      await queryClient.cancelQueries({ queryKey: importKey });
      queryClient.setQueryData(readingKey, started);
      queryClient.setQueryData<ImportJobOut>(importKey, (was) =>
        was === undefined ? was : { ...was, reading: started },
      );
      void queryClient.invalidateQueries({ queryKey: importKey });
    } catch (error) {
      const { code, status } = apiError(error);
      if (status === undefined) {
        // No answer: it may have started all the same. Whether it did, the server says next.
        queryClient.removeQueries({ queryKey: readingKey });
        const before = job.reading.started_at;
        if (reader !== null) setLost({ message: extractFailure(error, job.id), reader, before });
        return;
      }
      setReading(false);
      setReplaceable(false);
      if (reader !== null) {
        const busyWith = busyImport(busyOf(error), job.id);
        setRefusal({ message: extractFailure(error, job.id), reader, code, busyWith });
      }
      // The server may know better than this page (a draft, another reading): look again.
      void queryClient.invalidateQueries({ queryKey: importKey });
    } finally {
      setAsking(false);
    }
  };
  const read = (reader: Reader) => {
    const question = again ? replaceQuestion(job) : dirty ? REPLACE_TYPED_QUESTION : null;
    if (question !== null && !window.confirm(question)) return;
    void start(reader, () =>
      extractImport(job.id, { reader: reader.provider, ...(again ? { replace: true } : {}) }),
    );
  };
  const tryAgain = () => {
    if (job.reading.retry_sends === 'original' && dirty && !window.confirm(REPLACE_TYPED_QUESTION))
      return;
    void start(readWith, () => retryExtraction(job.id));
  };
  const failed = !busy && job.reading.state === 'failed' ? job.reading : null;
  const shownFailure =
    refusal ??
    (failed !== null && readWith !== null
      ? { message: failedText(failed), reader: readWith, code: failed.error_code }
      : failed !== null
        ? { message: failedText(failed), reader: null, code: failed.error_code }
        : null);
  const instead =
    shownFailure !== null &&
    shownFailure.reader !== null &&
    shownFailure.code !== null &&
    ANOTHER_MAY_DO.has(shownFailure.code)
      ? insteadText(shownFailure.reader, readers)
      : null;
  const local = (readWith ?? readers[0])?.local ?? false;
  return (
    <div className="model-reading">
      {extraction.translate && job.draft !== null && job.model_outcome === null && (
        // A page's recipe data or typed text, read by our own rules (#294): only a model translates.
        <p className="muted">
          Drafted without the model, so it is not translated into English. Reading it with the model
          translates it.
        </p>
      )}
      {readers.map((reader) => (
        <ReaderRow
          key={reader.provider}
          jobId={job.id}
          reader={reader}
          again={again}
          disabled={busy}
          onRead={() => read(reader)}
        />
      ))}
      <p role="status">{reading || going || elsewhere ? readingText(local) : ''}</p>
      {(reading || going) && (
        <p>
          <Elapsed since={job.reading.started_at} />{' '}
          <span className="muted">
            You can leave this page meanwhile: the draft will be here when it is done. Until then
            this import can&rsquo;t be changed.
          </span>
        </p>
      )}
      {shownFailure && (
        <div role="alert" className="notice notice-error">
          <p>{shownFailure.message}</p>
          {refusal?.busyWith && (
            <p>
              <Link to={`/imports/${encodeURIComponent(refusal.busyWith)}`}>
                Open the import being read
              </Link>
            </p>
          )}
          {instead !== null && <p>{instead}</p>}
          {failed !== null && refusal === null && (
            <RetryRow jobId={job.id} reading={failed} reader={readWith} onRetry={tryAgain} />
          )}
        </div>
      )}
    </div>
  );
}

/** Why a reading failed, in the server's words as a sentence (#360). */
function failedText(reading: ReadingOut): string {
  return reading.error !== null ? sentence(reading.error) : extractFailure(null);
}

/** "Try again" for a failed reading (#360): what it sends, and what that may cost. */
function RetryRow({
  jobId,
  reading,
  reader,
  onRetry,
}: {
  jobId: string;
  reading: ReadingOut;
  reader: Reader | null;
  onRetry: () => void;
}) {
  const sends =
    reading.retry_sends === 'original' &&
    reader !== null &&
    reader.problem === null &&
    !reader.local;
  const estimate = useEstimateExtraction(
    jobId,
    { reader: reader?.provider ?? 'anthropic' },
    { query: { enabled: sends } },
  );
  return (
    <p>
      <button
        className="button"
        type="button"
        disabled={reader === null || reader.problem !== null}
        onClick={onRetry}
      >
        Try again
      </button>{' '}
      <span className="muted">
        {retryText(reading, reader, sends ? costText(estimate.data) : '')}
      </span>
    </p>
  );
}

/** The reader the import names, alone: what there is to show until the list of them is here. */
function defaultOnly({ extraction }: ImportJobOut): Reader[] {
  const { provider, model, local } = extraction;
  if (provider === null || model === null || local === null) return [];
  return [
    { provider, model, local, text_model: null, problem: null, picture_problem: null, note: null },
  ];
}

/** One reader: where the original goes, the likely cost, and its button, or why it cannot be used. */
function ReaderRow({
  jobId,
  reader,
  again,
  disabled,
  onRead,
}: {
  jobId: string;
  reader: Reader;
  again: boolean;
  disabled: boolean;
  onRead: () => void;
}) {
  const usable = reader.problem === null;
  // Worked out on the server from the original: nothing is sent to the model for it.
  const estimate = useEstimateExtraction(
    jobId,
    { reader: reader.provider },
    { query: { enabled: usable && !reader.local } },
  );
  const cost = costText(estimate.data);
  return (
    <div className="reader-row">
      {usable ? (
        <>
          <p>
            <span>{whereText(reader)}</span>
            {cost && (
              <>
                {' '}
                <span>{cost}</span>
              </>
            )}
          </p>
          {reader.note !== null && <p className="muted">{reader.note}.</p>}
          <button className="button" type="button" disabled={disabled} onClick={onRead}>
            {extractLabel(reader, again)}
          </button>
        </>
      ) : (
        <p className="muted">
          {reader.local ? 'The model on this PC' : 'Claude'} cannot be used now: {reader.problem}.
        </p>
      )}
    </div>
  );
}
