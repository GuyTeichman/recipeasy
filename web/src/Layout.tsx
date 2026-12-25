import { type RefObject, useEffect, useRef } from 'react';
import { Link, NavLink, Outlet } from 'react-router';
import { useCanWrite } from './auth/session';
import { BackupBanner } from './backup/BackupBanner';
import { useDrafts } from './drafts/start';
import { LateNoticeLine } from './LateNoticeLine';
import { DraftsIcon, ImportIcon, RecipesIcon, SearchIcon, ShoppingIcon } from './NavIcons';
import { OfflineBanner } from './offline/OfflineParts';
import { currentChosen, useLists } from './shopping/lists';
import { plural } from './text';
import { usePageHeading } from './usePageHeading';

/**
 * On a phone the main sections are a bar fixed at the bottom of the screen (base.css): the room it
 * takes, as tall as it really is (large text makes it taller), for pages and bars to keep clear of.
 */
function useTabBarSpace(nav: RefObject<HTMLElement | null>) {
  useEffect(() => {
    const bar = nav.current;
    if (bar === null || typeof ResizeObserver === 'undefined') return;
    const root = document.documentElement;
    const measure = () => {
      if (getComputedStyle(bar).position === 'fixed') {
        root.style.setProperty('--tab-bar-space', `${bar.offsetHeight}px`);
      } else {
        // In the header: the stylesheet's none.
        root.style.removeProperty('--tab-bar-space');
      }
    };
    // Its size changes with the text size, with its labels, and as it moves in or out of the header.
    const observer = new ResizeObserver(measure);
    observer.observe(bar);
    measure();
    return () => {
      observer.disconnect();
      root.style.removeProperty('--tab-bar-space');
    };
  }, [nav]);
}

/**
 * The frame around every page: the app name, the main sections (how many recipes are on the shopping
 * list, and the drafts on this device, if any) and the settings link, a warning while backups are
 * not working, then the page, which also names the browser tab and takes the keyboard focus when it
 * opens. On a phone the main sections are a tab bar at the bottom of the screen, each with its icon
 * (#382; base.css).
 */
export function Layout() {
  const drafts = useDrafts();
  const onList = currentChosen(useLists()).length;
  // A reader (#47) changes nothing: no importing, no drafts, no backups to worry about.
  const owner = useCanWrite();
  const main = useRef<HTMLElement>(null);
  const nav = useRef<HTMLElement>(null);
  usePageHeading(main);
  useTabBarSpace(nav);
  return (
    <>
      <header className="app-header">
        <Link to="/" className="app-name">
          Recipeasy
        </Link>
        <nav aria-label="Main" className="app-nav" ref={nav}>
          {/* "end": the recipe list is at /, which every other path starts with. */}
          <NavLink to="/" end>
            <RecipesIcon />
            Recipes
          </NavLink>
          <NavLink to="/search">
            <SearchIcon />
            Search
          </NavLink>
          {owner && (
            <NavLink to="/imports">
              <ImportIcon />
              Import
            </NavLink>
          )}
          <NavLink
            to="/shopping-list"
            aria-label={
              onList === 0 ? undefined : `Shopping, ${plural(onList, 'recipe')} on the list`
            }
          >
            <ShoppingIcon />
            Shopping
            {onList > 0 && <span className="nav-count">{onList}</span>}
          </NavLink>
          {/* Only while the device keeps some: they wait there to be uploaded (#106). */}
          {owner && drafts != null && drafts.length > 0 && (
            <NavLink to="/drafts">
              <DraftsIcon />
              Drafts ({drafts.length})
            </NavLink>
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
