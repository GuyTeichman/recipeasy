import { afterEach, describe, expect, it } from 'vitest';
import { getSession, resetSession, setSession, SIGNED_OUT } from '../auth/session';
import { fakeApi } from '../test/fakeApi';
import { ApiError } from './errors';
import { apiFetch, CSRF_HEADER } from './fetcher';
import { createRecipe, listRecipes, signIn } from './generated/recipeasy';

const OWNER = { id: 'u-dana', username: 'Dana', role: 'owner' as const };

function signedIn(token = 'token-1') {
  setSession({ auth_required: true, user: OWNER, csrf_token: token });
}

/** The CSRF header each recorded request carried. */
function sentTokens(fetchMock: typeof fetch): (string | null)[] {
  return (fetchMock as unknown as { mock: { calls: [string, RequestInit][] } }).mock.calls.map(
    ([, init]) => new Headers(init?.headers).get(CSRF_HEADER),
  );
}

afterEach(() => resetSession());

describe('the CSRF token', () => {
  it('goes on every write, never on a read', async () => {
    signedIn();
    fakeApi({
      'GET /api/recipes': () => [200, []],
      'POST /api/recipes': () => [201, { id: 'r1' }],
    });
    await listRecipes();
    await createRecipe({ title: 'Quince tart' });
    expect(sentTokens(fetch)).toEqual([null, 'token-1']);
  });

  it('is not sent while there are no accounts', async () => {
    fakeApi({ 'POST /api/recipes': () => [201, { id: 'r1' }] });
    await createRecipe({ title: 'Quince tart' });
    expect(sentTokens(fetch)).toEqual([null]);
  });

  it('is fetched afresh and the write retried once when the server refuses it', async () => {
    signedIn('stale');
    let tries = 0;
    const calls = fakeApi({
      'POST /api/recipes': () =>
        ++tries === 1 ? [403, { detail: 'Refused', code: 'csrf' }] : [201, { id: 'r1' }],
      'GET /api/session': () => [200, { auth_required: true, user: OWNER, csrf_token: 'fresh' }],
    });
    await expect(createRecipe({ title: 'Quince tart' })).resolves.toEqual({ id: 'r1' });
    expect(calls.map((c) => `${c.method} ${c.path}`)).toEqual([
      'POST /api/recipes',
      'GET /api/session',
      'POST /api/recipes',
    ]);
    expect(sentTokens(fetch)).toEqual(['stale', null, 'fresh']);
    expect(getSession().csrfToken).toBe('fresh');
  });

  it('is retried only once', async () => {
    signedIn('stale');
    const calls = fakeApi({
      'POST /api/recipes': () => [403, { detail: 'Refused', code: 'csrf' }],
      'GET /api/session': () => [200, { auth_required: true, user: OWNER, csrf_token: 'fresh' }],
    });
    await expect(createRecipe({ title: 'Quince tart' })).rejects.toMatchObject({ status: 403 });
    expect(calls).toHaveLength(3);
  });

  it('is not retried when the session is now another account (signed in elsewhere)', async () => {
    signedIn('stale');
    const calls = fakeApi({
      'POST /api/recipes': () => [403, { detail: 'Refused', code: 'csrf' }],
      'GET /api/session': () => [
        200,
        {
          auth_required: true,
          user: { id: 'u-noa', username: 'Noa', role: 'owner' },
          csrf_token: 'noas',
        },
      ],
    });
    await expect(createRecipe({ title: 'Quince tart' })).rejects.toMatchObject({ status: 403 });
    expect(calls.map((c) => `${c.method} ${c.path}`)).toEqual([
      'POST /api/recipes',
      'GET /api/session',
    ]);
  });

  it('is not retried for a refusal of the role', async () => {
    signedIn();
    const calls = fakeApi({
      'POST /api/recipes': () => [403, { detail: 'Only an owner can do this.', code: 'role' }],
    });
    await expect(createRecipe({ title: 'Quince tart' })).rejects.toMatchObject({
      status: 403,
      info: { code: 'role' },
    });
    expect(calls).toHaveLength(1);
  });
});

describe('a 401', () => {
  it('ends the session on this device', async () => {
    signedIn();
    fakeApi({ 'GET /api/recipes': () => [401, { detail: 'Sign in', code: 'signed_out' }] });
    await expect(listRecipes()).rejects.toMatchObject({ status: 401 });
    expect(getSession()).toEqual(SIGNED_OUT);
  });

  it('from a wrong password ends nothing', async () => {
    fakeApi({ 'POST /api/session': () => [401, { detail: 'Wrong username or password.' }] });
    await expect(signIn({ username: 'Dana', password: 'nope' })).rejects.toMatchObject({
      status: 401,
      info: { detail: 'Wrong username or password.' },
    });
    expect(getSession().authRequired).toBe(false);
  });
});

describe('reading answers', () => {
  it('reads JSON, an answer with no body and a refusal', async () => {
    fakeApi({
      'GET /a': () => [200, { ok: 1 }],
      'DELETE /b': () => [204, null],
      'GET /c': () => [409, { detail: 'Name taken' }],
      'GET /d': () => [413, 'Request body too large'],
    });
    await expect(apiFetch('/a', { method: 'GET' })).resolves.toEqual({ ok: 1 });
    await expect(apiFetch('/b', { method: 'DELETE' })).resolves.toBeUndefined();
    await expect(apiFetch('/c', { method: 'GET' })).rejects.toMatchObject({
      status: 409,
      info: { detail: 'Name taken' },
    });
    await expect(apiFetch('/d', { method: 'GET' })).rejects.toMatchObject({
      status: 413,
      info: 'Request body too large',
    });
  });

  it('reads a file as a blob and text as text', async () => {
    fakeApi({});
    globalThis.fetch = (async (input: string) =>
      input === '/photo'
        ? new Response(new Uint8Array([1, 2]), { headers: { 'content-type': 'image/jpeg' } })
        : new Response('plain', { headers: { 'content-type': 'text/plain' } })) as typeof fetch;
    expect(await apiFetch<Blob>('/photo', { method: 'GET' })).toBeInstanceOf(Blob);
    expect(await apiFetch<string>('/text', { method: 'GET' })).toBe('plain');
  });

  it('reads text as the text itself, even when empty or shaped like JSON (#241)', async () => {
    const bodies: Record<string, string> = { '/empty': '', '/braces': '{"a": 1}', '/number': '42' };
    globalThis.fetch = (async (input: string) =>
      new Response(bodies[input], {
        headers: { 'content-type': 'text/plain; charset=utf-8' },
      })) as typeof fetch;
    expect(await apiFetch<string>('/empty', { method: 'GET' })).toBe('');
    expect(await apiFetch<string>('/braces', { method: 'GET' })).toBe('{"a": 1}');
    expect(await apiFetch<string>('/number', { method: 'GET' })).toBe('42');
  });
});

describe('a success that is not the answer asked for', () => {
  it.each([
    ['nothing at all', '', undefined],
    ['nothing, though called JSON', '', 'application/json'],
    ['JSON cut short', '{"id": "r', 'application/json'],
    ['text of no type', 'It works!', undefined],
    ['a web page', '<!doctype html><title>Sign in</title>', 'text/html; charset=utf-8'],
  ])('is an error with no status for %s, as a lost connection', async (_what, body, type) => {
    globalThis.fetch = (async () => {
      const res = new Response(body);
      res.headers.delete('content-type');
      if (type !== undefined) res.headers.set('content-type', type);
      return res;
    }) as typeof fetch;
    const error = await listRecipes().catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBeUndefined();
    expect((error as ApiError).message).toContain('HTTP 200');
  });
});

describe('an answer from a proxy, not the server', () => {
  it.each([502, 503, 504])(
    '%i is an error with no status, as a lost connection',
    async (status) => {
      fakeApi({ 'GET /api/recipes': () => [status, 'Bad Gateway'] });
      const error = await listRecipes().catch((e: unknown) => e);
      expect(error).toBeInstanceOf(Error);
      expect((error as { status?: number }).status).toBeUndefined();
      expect((error as Error).message).toContain(String(status));
    },
  );

  it('keeps the server’s own 503, with its reason', async () => {
    const info = { detail: 'The model is busy', code: 'model_busy' };
    fakeApi({ 'GET /api/recipes': () => [503, info] });
    await expect(listRecipes()).rejects.toMatchObject({ status: 503, info });
  });
});
