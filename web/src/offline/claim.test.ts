import { describe, expect, it, vi } from 'vitest';
import { askToBeClaimed, CLAIM_PAGES } from './claim';

/** A page's view of its service workers: `controlled` by one or not, and one that becomes active later. */
function workers(controlled: boolean) {
  const active = { postMessage: vi.fn<(message: unknown) => void>() };
  let activate = () => {};
  const ready = new Promise<{ active: typeof active }>((resolve) => {
    activate = () => resolve({ active });
  });
  const container = { controller: controlled ? active : null, ready };
  return { active, activate, container, ask: () => askToBeClaimed(container as never) };
}

describe('askToBeClaimed', () => {
  it('asks the worker once it is active, when none controls the page', async () => {
    const { active, activate, ask } = workers(false);
    const asked = ask();
    await Promise.resolve();
    expect(active.postMessage).not.toHaveBeenCalled();
    activate();
    await asked;
    expect(active.postMessage.mock.calls).toEqual([[CLAIM_PAGES]]);
  });

  it('asks nothing of a worker that controls the page, or that came to while waiting', async () => {
    const already = workers(true);
    already.activate();
    await already.ask();
    expect(already.active.postMessage).not.toHaveBeenCalled();

    const meanwhile = workers(false);
    const asked = meanwhile.ask();
    meanwhile.container.controller = meanwhile.active;
    meanwhile.activate();
    await asked;
    expect(meanwhile.active.postMessage).not.toHaveBeenCalled();
  });
});
