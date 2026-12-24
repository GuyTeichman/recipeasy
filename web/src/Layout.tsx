import { useRef } from 'react';
import { Link, NavLink, Outlet } from 'react-router';
import { useCanWrite } from './auth/session';
import { BackupBanner } from './backup/BackupBanner';
import { useDrafts } from './drafts/start';
import { LateNoticeLine } from './LateNoticeLine';
import { OfflineBanner } from './offline/OfflineParts';
import { usePageHeading } from './usePageHeading';

/**
 * The frame around every page: the app name, the main sections (and the drafts on this device, if
 * any) and the settings link, a warning while backups are not working, then the page, which also
 * names the browser tab and takes the keyboard focus when it opens.
 */
export function Layout() {
  const drafts = useDrafts();
  // A reader (#47) changes nothing: no importing, no drafts, no backups to worry about.
  const owner = useCanWrite();
  const main = useRef<HTMLElement>(null);
  usePageHeading(main);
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
          {owner && <NavLink to="/imports">Import</NavLink>}
          <NavLink to="/shopping-list">Shopping</NavLink>
          {/* Only while the device keeps some: they wait there to be uploaded (#106). */}
          {owner && drafts != null && drafts.length > 0 && (
            <NavLink to="/drafts">Drafts ({drafts.length})</NavLink>
          )}
        </nav>
        <Link to="/settings" className="app-settings">
          Settings
        </Link>
      </header>
      <OfflineBanner />
      <main className="page" ref={main}>
        {owner && <BackupBanner />}
        <LateNoticeLine />
        <Outlet />
      </main>
    </>
  );
}
