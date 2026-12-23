import { waitFor } from '@testing-library/react';

/**
 * What `look` finds at the moment the page first shows something, before React's effects that wait for a
 * paint (`useEffect`) have run: where focus is then is where a key typed then goes. A click made in `look`
 * comes before those effects too, as on a busy machine. Called right after what leads to it.
 */
export async function justAfter<T>(shown: () => boolean, look: () => T): Promise<T> {
  let found: { value: T } | null = null;
  const observer = new MutationObserver(() => {
    if (found === null && shown()) found = { value: look() };
  });
  observer.observe(document.body, { childList: true, subtree: true, attributes: true });
  try {
    return await waitFor(() => {
      if (found === null) throw new Error('What was waited for never showed');
      return found.value;
    });
  } finally {
    observer.disconnect();
  }
}
