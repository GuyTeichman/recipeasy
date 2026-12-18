import { act, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  isOffline,
  observeFetch,
  reportReachable,
  resetConnection,
  useOffline,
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
