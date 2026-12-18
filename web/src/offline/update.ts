/**
 * When a new version of the app may reload the page. A new service worker takes over at once, and
 * the page reloads into the new version; but never under an open editor, whose unsaved text the
 * reload would lose. Then it waits until the last editor closes (after a save, or on leaving it).
 */

let openEditors = 0;
let pending: (() => void) | null = null;

/** An editor opened; call the returned function when it closes. */
export function editorOpened(): () => void {
  openEditors += 1;
  let closed = false;
  return () => {
    if (closed) return;
    closed = true;
    openEditors -= 1;
    if (openEditors === 0 && pending !== null) {
      const reload = pending;
      pending = null;
      reload();
    }
  };
}

/** Reload now if no editor is open, else as soon as the last one closes. */
export function reloadWhenSafe(reload: () => void) {
  if (openEditors === 0) reload();
  else pending = reload;
}
