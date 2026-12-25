import { act, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  isOffline,
  observeFetch,
  PROBE_INTERVAL_MS,
  reportReachable,
  resetConnection,
  useOffline,
  watchReachability,
} from './connection';
import { OFFLINE_HEADER } from './swFetch';

afterEach(() => {
  resetConnection();
  vi.restoreAllMocks();
});

function observed(answer: () => Promise<Response>) {
  const onChange = vi.fn<() => void>();
  const target = { fetch: vi.fn<typeof fetch>(answer) };
  observeFetch(target, { onChange });
  return { fetch: target.fetch, onChange };
}

describe('connection state', () => {
  it('is offline when the browser says so, even if the server answered last', () => {
    vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false);
    expect(isOffline()).toBe(true);
  });

  it('follows what requests report, and re-renders on a change', () => {
    const { result } = renderHook(() => useOffline());
    expect(result.current).toBe(false);
    act(() => reportReachable(false));
    expect(result.current).toBe(true);
    act(() => reportReachable(true));
    expect(result.current).toBe(false);
  });
});

describe('observeFetch', () => {
  it('marks the app offline on a network error and online on a server answer', async () => {
    const failing = observed(async () => {
      throw new TypeError('Failed to fetch');
    });
    await expect(failing.fetch('/api/recipes')).rejects.toThrow(TypeError);
    expect(isOffline()).toBe(true);
    const working = observed(async () => new Response('[]', { status: 404 }));
    await working.fetch('/api/recipes');
    expect(isOffline()).toBe(false);
  });

  it('marks the app offline on an answer from the offline copy', async () => {
    const { fetch } = observed(
      async () => new Response('[]', { headers: { [OFFLINE_HEADER]: '1' } }),
    );
    await fetch('/api/recipes');
    expect(isOffline()).toBe(true);
  });

  it.each([502, 503, 504])(
    'marks the app offline on a %i from a proxy, whose server did not answer',
    async (status) => {
      const { fetch, onChange } = observed(async () => new Response('Bad Gateway', { status }));
      await fetch('/api/recipes', { method: 'POST', body: '{}' });
      expect(isOffline()).toBe(true);
      expect(onChange).not.toHaveBeenCalled();
    },
  );

  it('stays online on the server’s own 503 (the model is busy)', async () => {
    const { fetch } = observed(async () =>
      Response.json({ detail: 'busy', code: 'model_busy' }, { status: 503 }),
    );
    await fetch('/api/imports/j1/extract', { method: 'POST' });
    expect(isOffline()).toBe(false);
  });

  it('reports a saved change, but not a read or a failed save', async () => {
    const ok = observed(async () => new Response('{}'));
    await ok.fetch('/api/recipes');
    await ok.fetch('/api/recipes', { method: 'POST', body: '{}' });
    await ok.fetch(new Request(new URL('/api/recipes/r1', location.href), { method: 'DELETE' }));
    expect(ok.onChange).toHaveBeenCalledTimes(2);
    const refused = observed(async () => new Response('{}', { status: 422 }));
    await refused.fetch('/api/recipes', { method: 'POST', body: '{}' });
    expect(refused.onChange).not.toHaveBeenCalled();
  });

  it('leaves requests outside the API alone', async () => {
    const { fetch } = observed(async () => {
      throw new TypeError('Failed to fetch');
    });
    await expect(fetch('/assets/app.js')).rejects.toThrow(TypeError);
    expect(isOffline()).toBe(false);
  });

  it('does not take an aborted request for a lost connection', async () => {
    const { fetch } = observed(async () => {
      throw new DOMException('Aborted', 'AbortError');
    });
    await expect(fetch('/api/recipes')).rejects.toThrow('Aborted');
    expect(isOffline()).toBe(false);
  });
});

describe('an answer to a request sent before one that failed', () => {
  /** Three requests under way, sent in order; and what a question asked of the server gets. */
  function threeUnderWay(health: () => Promise<Response>) {
    const answers = new Map<string, (response: Response) => void>();
    const fetchMock = vi.fn<typeof fetch>((input) =>
      input === '/api/health'
        ? health()
        : new Promise((resolve) => answers.set(String(input), resolve)),
    );
    const target = { fetch: fetchMock as typeof fetch };
    observeFetch(target, { onChange: () => undefined });
    const send = (path: string) => {
      const answered = target.fetch(path);
      return async (response: Response) => {
        answers.get(path)!(response);
        await answered;
      };
    };
    const first = send('/api/recipes');
    const second = send('/api/tags');
    const third = send('/api/ingredients');
    const asked = () => fetchMock.mock.calls.filter(([input]) => input === '/api/health').length;
    return { first, second, third, send, asked };
  }
  const down = () => new Response('Bad Gateway', { status: 502 });

  it('does not say that the server is back, but has it asked', async () => {
    const states: boolean[] = [];
    const { first, second, asked } = threeUnderWay(async () => down());
    await second(down());
    const { unmount } = renderHook(() => states.push(useOffline()));
    await act(() => first(new Response('[]')));
    expect(asked()).toBe(1);
    expect(isOffline()).toBe(true);
    expect(states).toEqual([true]); // not back for a moment either
    unmount();
  });

  it('is followed at once by the server’s own word that it is back', async () => {
    const { first, second } = threeUnderWay(async () => new Response('{}'));
    await second(down());
    await first(new Response('[]'));
    await vi.waitFor(() => expect(isOffline()).toBe(false));
  });

  it('shares one question with the other late answers, until that is answered (#467)', async () => {
    const answers: ((response: Response) => void)[] = [];
    const { first, second, third, asked } = threeUnderWay(
      () => new Promise((resolve) => answers.push(resolve)),
    );
    await third(down());
    await first(new Response('[]'));
    await second(new Response('[]'));
    expect(asked()).toBe(1);
    answers[0]!(new Response('{}'));
    await vi.waitFor(() => expect(isOffline()).toBe(false));
  });

  it('has the server asked again when a request failed since the question was sent', async () => {
    const answers: ((response: Response) => void)[] = [];
    const { first, second, third, send, asked } = threeUnderWay(
      () => new Promise((resolve) => answers.push(resolve)),
    );
    await third(down());
    await first(new Response('[]'));
    await send('/api/units')(down());
    await second(new Response('[]'));
    expect(asked()).toBe(2);
    // The first question was sent before that failure, so only the second can say the server is back.
    answers[1]!(new Response('{}'));
    await vi.waitFor(() => expect(isOffline()).toBe(false));
  });

  it('does not hold for one sent after it', async () => {
    const { first, second, asked } = threeUnderWay(async () => down());
    await first(down());
    await second(new Response('[]'));
    expect(isOffline()).toBe(false);
    expect(asked()).toBe(0);
  });
});

describe('watchReachability', () => {
  it('asks the server every so often while offline, and stops once it answers', async () => {
    vi.useFakeTimers();
    const probe = vi.fn<() => Promise<unknown>>(async () => undefined);
    const stop = watchReachability(probe);
    await vi.advanceTimersByTimeAsync(PROBE_INTERVAL_MS);
    expect(probe).not.toHaveBeenCalled();
    reportReachable(false);
    await vi.advanceTimersByTimeAsync(PROBE_INTERVAL_MS);
    expect(probe).toHaveBeenCalledTimes(1);
    reportReachable(true);
    await vi.advanceTimersByTimeAsync(3 * PROBE_INTERVAL_MS);
    expect(probe).toHaveBeenCalledTimes(1);
    stop();
    vi.useRealTimers();
  });

  it('asks at once when the browser comes back online', () => {
    const probe = vi.fn<() => Promise<unknown>>(async () => undefined);
    const stop = watchReachability(probe);
    window.dispatchEvent(new Event('online'));
    expect(probe).toHaveBeenCalledTimes(1);
    stop();
  });
});
