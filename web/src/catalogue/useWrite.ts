import { useQueryClient } from '@tanstack/react-query';
import { describeError } from '../api/errors';
import { sentence } from '../recipe-form/draft';

/** A reason as the rest of a sentence already begun. */
export const lowered = (reason: string) => sentence(reason).replace(/^./, (c) => c.toLowerCase());

/** Run a write, then reload every cached view it may have changed; returns the error text or ''. */
export function useWrite() {
  const queryClient = useQueryClient();
  return async (action: string, write: () => Promise<unknown>): Promise<string> => {
    try {
      await write();
    } catch (error) {
      return describeError(error, { action, say: lowered });
    }
    // Recipes show their tags, search reads both, ingredients their category: all may be stale.
    await queryClient.invalidateQueries();
    return '';
  };
}
