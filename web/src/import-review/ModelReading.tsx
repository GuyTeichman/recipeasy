import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Link } from 'react-router';
import {
  extractImport,
  getEstimateExtractionQueryKey,
  getGetImportQueryKey,
  getGetModelUsageQueryKey,
  getListImportsQueryKey,
  useEstimateExtraction,
} from '../api/generated/recipeasy';
import type { ImportJobOut } from '../api/generated/recipeasy.schemas';
import {
  costText,
  extractFailure,
  extractLabel,
  replaceQuestion,
  REPLACE_TYPED_QUESTION,
  whereText,
} from './extract';

/** Have the configured model read the original (#45): which model, where it goes, what it may cost. */
export function ModelReading({
  job,
  dirty,
  reading,
  setReading,
  onRead,
}: {
  job: ImportJobOut;
  dirty: boolean;
  reading: boolean;
  setReading: (reading: boolean) => void;
  onRead: (importId: string) => void;
}) {
  const queryClient = useQueryClient();
  const { extraction } = job;
  const sibling = job.extracted_from !== null;
  const paid = extraction.state !== 'off' && extraction.local === false;
  // Worked out on the server from the original: nothing is sent to the model for it.
  const estimate = useEstimateExtraction(job.id, { query: { enabled: paid && !sibling } });
  const [failure, setFailure] = useState<string | null>(null);
  if (extraction.state === 'off') return null;
  if (sibling) {
    return (
      <p className="model-reading">
        This recipe was found in another import&rsquo;s original. To read it again, read{' '}
        <Link to={`/imports/${job.extracted_from}`}>the import it was found in</Link>.
      </p>
    );
  }
  if (extraction.local && job.media_type === 'application/pdf') {
    // The server would refuse it unsent (providers/ollama.py): say so rather than offer a button that fails.
    return (
      <p className="model-reading">
        The local model reads photos and text, not PDFs. Read a PDF with Claude, or import a photo
        of each page.
      </p>
    );
  }
  const again = job.draft !== null || job.draft_raw !== null;
  const elsewhere = extraction.state === 'running' && !reading;
  const read = async () => {
    const question = again ? replaceQuestion(job) : dirty ? REPLACE_TYPED_QUESTION : null;
    if (question !== null && !window.confirm(question)) return;
    setReading(true);
    setFailure(null);
    const importKey = getGetImportQueryKey(job.id);
    try {
      const out = await extractImport(job.id, again ? { replace: true } : undefined);
      // A reload of the import already on its way must not put the old draft back.
      await queryClient.cancelQueries({ queryKey: importKey });
      queryClient.setQueryData(importKey, out);
      onRead(job.id);
      void Promise.all([
        queryClient.invalidateQueries({ queryKey: getListImportsQueryKey() }),
        queryClient.invalidateQueries({ queryKey: getEstimateExtractionQueryKey(job.id) }),
        queryClient.invalidateQueries({ queryKey: getGetModelUsageQueryKey() }),
      ]);
    } catch (error) {
      setFailure(extractFailure(error));
      setReading(false);
      // The server may know better than this page (a draft, a reading elsewhere): look again.
      void queryClient.invalidateQueries({ queryKey: importKey });
    }
  };
  const cost = costText(estimate.data);
  return (
    <div className="model-reading">
      <p>
        <span>{whereText(extraction)}</span>
        {cost && (
          <>
            {' '}
            <span>{cost}</span>
          </>
        )}
      </p>
      {extraction.translate && job.draft !== null && job.model_outcome === null && (
        // A page's recipe data or typed text, read by our own rules (#294): only a model translates.
        <p className="muted">
          Drafted without the model, so it is not translated into English. Reading it with the model
          translates it.
        </p>
      )}
      <button type="button" disabled={reading || elsewhere} onClick={() => void read()}>
        {extractLabel(extraction, again)}
      </button>
      <p role="status">
        {reading
          ? 'Reading… this can take a minute or two.'
          : elsewhere
            ? 'Being read in another window or a batch run…'
            : ''}
      </p>
      {failure && (
        <p role="alert" className="inline-error">
          {failure}
        </p>
      )}
    </div>
  );
}
