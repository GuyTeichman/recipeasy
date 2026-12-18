import { Link, NavLink, Outlet } from 'react-router';
import { BackupBanner } from './backup/BackupBanner';
import { useDrafts } from './drafts/start';
import { OfflineBanner } from './offline/OfflineParts';

/**
 * The frame around every page: the app name, the main sections (and the drafts on this device, if
 * any) and the settings link, a warning while backups are not working, then the page.
 */
export function Layout() {
  const drafts = useDrafts();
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
          {/* Only while the device keeps some: they wait there to be uploaded (#106). */}
          {drafts !== undefined && drafts.length > 0 && (
            <NavLink to="/drafts">Drafts ({drafts.length})</NavLink>
          )}
        </nav>
        <Link to="/settings" className="app-settings">
          Settings
        </Link>
      </header>
      <OfflineBanner />
      <main className="page">
        <BackupBanner />
        <Outlet />
      </main>
    </>
  );
}
