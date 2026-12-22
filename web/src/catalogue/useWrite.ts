import { useQueryClient } from '@tanstack/react-query';
import { sentence } from '../recipe-form/draft';
import { serverMessage } from '../text';

/** Why a write was refused, in the server's words when it gave any. */
function failure(action: string, error: unknown): string {
  const message = serverMessage(error);
  return message !== null
    ? `Could not ${action}: ${sentence(message).replace(/^./, (c) => c.toLowerCase())}`
    : `Could not ${action}. Check that the server is running, then try again.`;
}

/** Run a write, then reload every cached view it may have changed; returns the error text or ''. */
export function useWrite() {
  const queryClient = useQueryClient();
  return async (action: string, write: () => Promise<unknown>): Promise<string> => {
    try {
      await write();
    } catch (error) {
      return failure(action, error);
    }
    // Recipes show their tags, search reads both, ingredients their category: all may be stale.
    await queryClient.invalidateQueries();
    return '';
  };
}
