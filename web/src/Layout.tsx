import { Link, NavLink, Outlet } from 'react-router';

/** The frame around every page: the app name and the main sections, then the page. */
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
          <NavLink to="/ingredients">Ingredients</NavLink>
        </nav>
      </header>
      <main className="page">
        <Outlet />
      </main>
    </>
  );
}
