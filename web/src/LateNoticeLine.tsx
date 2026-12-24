import { useEffect } from 'react';
import { useLocation } from 'react-router';
import { sayLate, useLateNotice } from './lateNotice';

/** The line for it, in the frame around every page; an alert, so it is read out as it appears. */
export function LateNoticeLine() {
  const message = useLateNotice();
  const { pathname } = useLocation();
  useEffect(() => () => sayLate(null), [pathname]);
  if (message === null) return null;
  return (
    <p role="alert" className="save-notice">
      {message}
    </p>
  );
}
