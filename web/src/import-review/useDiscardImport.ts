import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { useNavigate } from 'react-router';
import { discardImport, getListImportsQueryKey } from '../api/generated/recipeasy';
import { sentence } from '../recipe-form/draft';
import { forgetChoices } from './choices';

export const DISCARD_IMPORT_QUESTION =
  'Discard this import? Its draft and its original will be deleted, and nothing is saved.';

/** Discarding the import, once the cook confirms it; `allowLeaving` lets the page go unasked. */
export function useDiscardImport(jobId: string, allowLeaving: () => void) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [discarding, setDiscarding] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const discard = async () => {
    if (!window.confirm(DISCARD_IMPORT_QUESTION)) return;
    setDiscarding(true);
    setError(null);
    try {
      await discardImport(jobId);
    } catch (failure) {
      // Already gone is what was asked for; anything else leaves the import as it was.
      if ((failure as { status?: number }).status !== 404) {
        const detail = (failure as { info?: { detail?: unknown } }).info?.detail;
        setError(
          typeof detail === 'string'
            ? `Could not discard it: ${sentence(detail)}`
            : 'Could not discard the import. Check that the server is running, then try again.',
        );
        setDiscarding(false);
        return;
      }
    }
    forgetChoices([jobId]);
    await queryClient.invalidateQueries({ queryKey: getListImportsQueryKey() });
    allowLeaving();
    navigate('/imports');
  };

  return { discarding, error, discard };
}
