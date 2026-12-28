import { Link } from 'react-router';

/** Shown for any path no route matches: the way on to the recipes, or to look for one (#391). */
export function NotFoundPage() {
  return (
    <>
      <h1>Page not found</h1>
      <p>
        <Link to="/">All recipes</Link> · <Link to="/search">Search</Link>
      </p>
    </>
  );
}
