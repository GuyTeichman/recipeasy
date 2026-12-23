import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { useNavigate } from 'react-router';
import { apiError, describeError } from '../api/errors';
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
      if (apiError(failure).status !== 404) {
        setError(
          describeError(failure, {
            action: 'discard the import',
            refused: 'discard it',
            say: sentence,
          }),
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
