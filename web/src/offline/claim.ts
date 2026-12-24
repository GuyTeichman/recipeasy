/**
 * A page the service worker missed. The worker claims the open pages once, as it takes over; a page
 * opened just then (or by a forced reload) is not among them and would have no worker, so nothing
 * offline, until its next load. Such a page asks to be claimed. Shared with the worker (src/sw.ts).
 */

/** The message a page sends to be claimed; a worker from before it existed ignores it. */
export const CLAIM_PAGES = 'recipeasy-claim-pages';

/** Once there is an active worker, ask it to claim this page, if none controls it by then. */
export async function askToBeClaimed(
  workers: Pick<ServiceWorkerContainer, 'controller' | 'ready'>,
): Promise<void> {
  const { active } = await workers.ready;
  if (workers.controller === null) active?.postMessage(CLAIM_PAGES);
}
