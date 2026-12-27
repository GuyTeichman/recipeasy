import type { ReactNode } from 'react';
import { Sheet } from '../Sheet';

/** The original over the page, as a sheet from the bottom of a phone's screen (#376). */
export function OriginalSheet({ onClose, children }: { onClose: () => void; children: ReactNode }) {
  return (
    <Sheet label="Original" onClose={onClose}>
      {children}
    </Sheet>
  );
}
