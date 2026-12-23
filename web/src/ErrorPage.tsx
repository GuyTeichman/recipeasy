import { Link } from 'react-router';

/**
 * Shown in place of a page that failed to draw (a bug), by the router, which also logs the error to
 * the console. Going to another page tries again.
 */
export function ErrorPage() {
  return (
    <div role="alert" className="error">
      <h1>Something went wrong on this page</h1>
      <p>Reload to try again. Anything typed here and not saved may be lost.</p>
      <p>
        <button type="button" className="button-link" onClick={() => window.location.reload()}>
          Reload
        </button>{' '}
        <Link to="/">Back to the start</Link>
      </p>
    </div>
  );
}
