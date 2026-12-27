import { useEffect, useState } from 'react';
import { elapsed } from './readers';

/**
 * The time since it was first shown, or since `since` (an ISO time: a reading picked up after a
 * reload, #360), so a long reading is seen to go on. Not read out each second.
 */
export function Elapsed({ since }: { since?: string | null } = {}) {
  const [start] = useState(() => {
    const at = since ? Date.parse(since) : NaN;
    return Number.isNaN(at) ? Date.now() : Math.min(at, Date.now());
  });
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setSeconds(Math.floor((Date.now() - start) / 1000)), 1000);
    return () => clearInterval(timer);
  }, [start]);
  return (
    <span className="elapsed" aria-hidden="true">
      <span className="elapsed-dot" /> {elapsed(seconds)}
    </span>
  );
}
