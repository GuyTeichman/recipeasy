import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useEffectEvent, useState } from 'react';
import { Link } from 'react-router';
import {
  extractImport,
  getEstimateExtractionQueryKey,
  getGetImportQueryKey,
  getGetImportQueryOptions,
  getGetModelUsageQueryKey,
  getListImportsQueryKey,
  useEstimateExtraction,
} from '../api/generated/recipeasy';
import { apiError } from '../api/errors';
import type { ImportJobOut } from '../api/generated/recipeasy.schemas';
import { Elapsed } from '../readers/Elapsed';
import {
  ANOTHER_MAY_DO,
  forWork,
  insteadText,
  type Reader,
  useReaders,
  workOf,
} from '../readers/readers';
import {
  CONNECTION_LOST,
  costText,
  extractFailure,
  extractLabel,
  FAILED_UNSEEN,
  replaceQuestion,
  REPLACE_TYPED_QUESTION,
  whereText,
} from './extract';

/** How long to wait before looking again for a reading whose connection was lost. */
const LOOK_AGAIN_MS = 5000;

/** Have a model read the original (#45, #442): each there is, where it goes, what it may cost. */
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
  // The one reading now, on this page.
  const [readingWith, setReadingWith] = useState<Reader | null>(null);
  const [failure, setFailure] = useState<{
    message: string;
    reader: Reader;
    code: string | null;
  } | null>(null);
  /** The connection dropped in this reading, and what became of it is not known yet. */
  const [lost, setLost] = useState<{ reader: Reader; readAt: string | null } | null>(null);
  // Looked for until it is seen to have ended: the server goes on with a reading of many minutes.
  const look = useEffectEvent(async (sent: { reader: Reader; readAt: string | null }) => {
    const found = await queryClient.fetchQuery({
      ...getGetImportQueryOptions(job.id),
      staleTime: 0,
      retry: false,
    });
    if (found.model_read_at !== sent.readAt) return 'read';
    return found.extraction.state === 'running' ? 'running' : 'nothing';
  });
  const settle = useEffectEvent((sent: { reader: Reader }, message: string | null) => {
    setLost(null);
    if (message === null) return; // read: the page starts afresh from its draft
    setReplaceable(false);
    setFailure({ message, reader: sent.reader, code: null });
  });
  useEffect(() => {
    if (lost === null) return;
    let here = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let seen = false; // reading, after the connection was lost
    const later = () => {
      timer = setTimeout(() => void again(), LOOK_AGAIN_MS);
    };
    const again = async () => {
      try {
        const now = await look(lost);
        if (!here) return;
        if (now === 'running') {
          seen = true;
          later();
        } else settle(lost, now === 'read' ? null : seen ? FAILED_UNSEEN : extractFailure(null));
      } catch (error) {
        const { status } = apiError(error);
        if (here && status !== undefined && status < 500) settle(lost, extractFailure(null));
        else if (here) later();
      }
    };
    void again();
    return () => {
      here = false;
      clearTimeout(timer);
    };
  }, [lost]);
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
  const elsewhere = extraction.state === 'running' && !reading;
  const read = async (reader: Reader) => {
    const question = again ? replaceQuestion(job) : dirty ? REPLACE_TYPED_QUESTION : null;
    if (question !== null && !window.confirm(question)) return;
    setReading(true);
    setReplaceable(true);
    setReadingWith(reader);
    setFailure(null);
    setLost(null);
    const importKey = getGetImportQueryKey(job.id);
    try {
      const out = await extractImport(job.id, {
        reader: reader.provider,
        ...(again ? { replace: true } : {}),
      });
      // A reload of the import already on its way must not put the old draft back.
      await queryClient.cancelQueries({ queryKey: importKey });
      queryClient.setQueryData(importKey, out);
      onRead(job.id, out.model_read_at);
      void Promise.all([
        queryClient.invalidateQueries({ queryKey: getListImportsQueryKey() }),
        queryClient.invalidateQueries({ queryKey: getEstimateExtractionQueryKey(job.id) }),
        queryClient.invalidateQueries({ queryKey: getGetModelUsageQueryKey() }),
      ]);
    } catch (error) {
      const { code, status } = apiError(error);
      setReading(false);
      if (status === undefined) {
        setLost({ reader, readAt: job.model_read_at });
        return;
      }
      setReplaceable(false);
      setFailure({ message: extractFailure(error), reader, code });
      // The server may know better than this page (a draft, a reading elsewhere): look again.
      void queryClient.invalidateQueries({ queryKey: importKey });
    }
  };
  const instead =
    failure !== null && failure.code !== null && ANOTHER_MAY_DO.has(failure.code)
      ? insteadText(failure.reader, readers)
      : null;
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
          disabled={reading || elsewhere || lost !== null}
          onRead={() => void read(reader)}
        />
      ))}
      <p role="status">
        {reading
          ? readingWith?.local
            ? 'Reading on this PC… this can take several minutes.'
            : 'Reading… this can take a minute or two.'
          : elsewhere
            ? 'Being read in another window or a batch run…'
            : lost !== null
              ? CONNECTION_LOST
              : ''}
      </p>
      {reading && (
        <p>
          <Elapsed />{' '}
          {readingWith?.local && (
            <span className="muted">
              You can leave this page meanwhile: the draft will be here when it is done.
            </span>
          )}
        </p>
      )}
      {failure && (
        <div role="alert" className="inline-error">
          <p>{failure.message}</p>
          {instead !== null && <p>{instead}</p>}
        </div>
      )}
    </div>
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
          <button type="button" disabled={disabled} onClick={onRead}>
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
