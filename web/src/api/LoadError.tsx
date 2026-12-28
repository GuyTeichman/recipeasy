import { checkServer } from './errors';

/**
 * Said in place of what could not be loaded: "Could not load the tags. Check that …, then reload."
 * `inline` where only part of a page is missing.
 */
export function LoadError({ what, inline = false }: { what: string; inline?: boolean }) {
  return (
    <p role="alert" className={inline ? 'notice notice-error' : 'error'}>
      {checkServer(`Could not load ${what}`, 'reload')}
    </p>
  );
}
