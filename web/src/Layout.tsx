import { Link, NavLink, Outlet } from 'react-router';

/** The frame around every page: the app name, the main sections and the settings link, then the page. */
export function Layout() {
  return (
    <>
      <header className="app-header">
        <Link to="/" className="app-name">
          Recipeasy
        </Link>
        <nav aria-label="Main" className="app-nav">
          {/* "end": the recipe list is at /, which every other path starts with. */}
          <NavLink to="/" end>
            Recipes
          </NavLink>
          <NavLink to="/search">Search</NavLink>
          <NavLink to="/ingredients">Ingredients</NavLink>
          <NavLink to="/imports">Import</NavLink>
          <NavLink to="/shopping-list">Shopping</NavLink>
        </nav>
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
