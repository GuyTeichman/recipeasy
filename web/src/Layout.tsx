import { Link, Outlet } from 'react-router';

/** The frame around every page: the app name and the settings link, then the page. */
export function Layout() {
  return (
    <>
      <header className="app-header">
        <Link to="/" className="app-name">
          Recipeasy
        </Link>
        <Link to="/settings" className="app-settings">
          Settings
        </Link>
      </header>
      <main className="page">
        <Outlet />
      </main>
    </>
  );
}
