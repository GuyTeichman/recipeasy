import { type RefObject, useEffect, useLayoutEffect, useRef } from 'react';
import { useLocation, useNavigationType } from 'react-router';

const APP = 'Recipeasy';
const TYPED_IN = 'input, textarea, select, [contenteditable]';

/** Call `seen` now and after every change inside `main`, until the returned function is called. */
function watch(main: HTMLElement, seen: () => void): () => void {
  const observer = new MutationObserver(seen);
  observer.observe(main, { childList: true, subtree: true, characterData: true });
  seen();
  return () => observer.disconnect();
}

/**
 * Tells the cook which page this is (#391), from the page's own `h1`, so no page can forget to: the
 * browser tab reads "Lemon curd · Recipeasy", and keyboard focus moves to the heading when the
 * address changes to another page, for the next Tab and for a screen reader to start there. Many
 * headings only come with their data, hence the watching.
 *
 * Focus is left alone on the first page opened, while only the query string changes, when the
 * address names a place on the page (#...), in anything typed in, and wherever the page or the cook
 * put it in the meantime.
 */
export function usePageHeading(main: RefObject<HTMLElement | null>) {
  const { pathname, hash } = useLocation();
  const type = useNavigationType();

  useEffect(() => {
    if (main.current === null) return;
    const page = main.current;
    const stop = watch(page, () => {
      const heading = page.querySelector('h1')?.textContent?.trim();
      const title = heading ? `${heading} · ${APP}` : APP;
      if (document.title !== title) document.title = title;
    });
    return () => {
      stop();
      document.title = APP;
    };
  }, [main]);

  // Before the new page's own effects, which may focus something in it, and after which is seen
  // here by the difference: a layout effect's cleanup runs before any of the new page's effects.
  // The rest is as of the last render, not something to start over for.
  const before = useRef<Element | null>(null);
  const latest = useRef({ hash, type });
  useLayoutEffect(
    () => () => {
      before.current = document.activeElement;
    },
    [pathname],
  );
  useLayoutEffect(() => {
    latest.current = { hash, type };
  }, [hash, type]);

  const shown = useRef(pathname);
  useEffect(() => {
    if (shown.current === pathname) return;
    shown.current = pathname;
    if (main.current === null || latest.current.hash !== '') return;
    const page = main.current;
    // Back and forward put the page where it was scrolled to: leave it there.
    const preventScroll = latest.current.type === 'POP';
    let stop = () => {};
    let done = false;
    const finish = () => {
      done = true;
      stop();
    };
    stop = watch(page, () => {
      if (done) return;
      const at = document.activeElement;
      const moved = at !== before.current && at !== document.body && at !== null;
      if (moved || at?.matches(TYPED_IN)) return finish();
      const heading = page.querySelector('h1');
      if (heading === null) return;
      finish();
      if (!heading.hasAttribute('tabindex')) heading.tabIndex = -1;
      heading.focus({ preventScroll });
    });
    if (done) stop();
    return finish;
  }, [main, pathname]);
}
