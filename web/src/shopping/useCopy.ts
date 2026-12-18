import { useState } from 'react';

export type CopyState = 'idle' | 'copied' | 'failed';

/** Copy a list's text to the clipboard, and what became of the last copy. */
export function useCopy(text: () => string): [CopyState, () => Promise<void>] {
  const [copy, setCopy] = useState<CopyState>('idle');
  const copyText = async () => {
    try {
      await navigator.clipboard.writeText(text());
      setCopy('copied');
    } catch {
      setCopy('failed');
    }
  };
  return [copy, copyText];
}
