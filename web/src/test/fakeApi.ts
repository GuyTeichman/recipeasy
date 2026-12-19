import { vi } from 'vitest';

export type Call = { method: string; path: string; body: unknown };

export type Answer = [number, unknown];
export type Routes = Record<
  string,
  (body: unknown, query: URLSearchParams) => Answer | Promise<Answer>
>;

/**
 * A fake API: answers by method and path, and records every call with its JSON body. A route may
 * answer later (a promise), to hold a request open while the test moves on.
 */
export function fakeApi(routes: Routes) {
  const calls: Call[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn<typeof fetch>(async (input, init) => {
      const method = init?.method ?? 'GET';
      const url = new URL(String(input), 'http://app.test');
      const path = url.pathname;
      // A photo upload sends multipart form data; everything else sends JSON.
      const body =
        init?.body instanceof FormData
          ? init.body
          : init?.body
            ? JSON.parse(String(init.body))
            : undefined;
      calls.push({ method, path, body });
      const route = routes[`${method} ${path}`];
      const [status, answer] = route
        ? await route(body, url.searchParams)
        : [404, { detail: 'not found' }];
      // A string answer is sent as plain text, the way the server refuses an oversize body.
      const text =
        status === 204 ? null : typeof answer === 'string' ? answer : JSON.stringify(answer);
      return new Response(text, { status });
    }),
  );
  return calls;
}
