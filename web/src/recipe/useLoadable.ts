import { useState } from 'react';

/**
 * The URL to show, or null when there is none or it failed to load. Remembering which URL failed,
 * not just that one did, lets a new upload (a new `?v=`) try again.
 */
export function useLoadable(url: string | null): [string | null, () => void] {
  const [failed, setFailed] = useState<string | null>(null);
  return [url !== null && url !== failed ? url : null, () => setFailed(url)];
}
