/**
 * The generated API client's fetch (orval's mutator, see orval.config.ts). It sends the session's
 * CSRF token on every write, fetches a fresh one and retries once when the server says the token
 * was refused, and ends the session on this device when the server answers 401 (#47). Answers are
 * read by their type: JSON, text (as a string, even an empty one) or a file, and an error carrying
 * `status` and `info` (the parsed body) for anything but 2xx. A proxy's word that the server is down
 * is an error without either, as a lost connection is: the server never answered.
 */
import { getSession, sessionEnded, setSession } from '../auth/session';
import { isGatewayError } from '../offline/swFetch';
import type { SessionOut } from './generated/recipeasy.schemas';

export const CSRF_HEADER = 'X-CSRF-Token';
const SESSION_URL = '/api/session';
const SAFE = new Set(['GET', 'HEAD', 'OPTIONS']);

export type ApiError = Error & { status?: number; info?: unknown };
/** How the generated hooks type an error (orval reads this name from the mutator's file). */
export type ErrorType<E> = Error & { status?: number; info?: E };

function withToken(options: RequestInit, method: string): RequestInit {
  const token = getSession().csrfToken;
  if (SAFE.has(method) || token === null) return options;
  const headers = new Headers(options.headers);
  headers.set(CSRF_HEADER, token);
  return { ...options, headers };
}

async function readBody(res: Response): Promise<string | null> {
  return [204, 205, 304].includes(res.status) ? null : res.text();
}

function parsed(body: string | null): { info: unknown; cause?: unknown } {
  if (!body) return { info: {} };
  try {
    return { info: JSON.parse(body) as unknown };
  } catch (cause) {
    // A plain-text refusal, such as an oversize body cut off by the server.
    return { info: body, cause };
  }
}

async function errorOf(res: Response): Promise<ApiError> {
  const { info, cause } = parsed(await readBody(res));
  const error: ApiError = new globalThis.Error();
  error.status = res.status;
  error.info = info;
  if (cause !== undefined) {
    Object.defineProperty(error, 'cause', { value: cause, configurable: true, writable: true });
  }
  return error;
}

async function dataOf<T>(res: Response): Promise<T> {
  const type = (res.headers.get('content-type') ?? '').toLowerCase();
  // Text (an import's text) is the text itself, even empty or shaped like JSON: an empty page read
  // as `{}` broke the review (#241).
  if (type.startsWith('text/')) return ((await readBody(res)) ?? '') as T;
  // A photo or an export zip.
  if (type !== '' && !type.includes('json')) return (await res.blob()) as T;
  const body = await readBody(res);
  if (!body) return {} as T;
  try {
    return JSON.parse(body) as T;
  } catch {
    return body as T;
  }
}

async function refusedForToken(res: Response): Promise<boolean> {
  if (res.status !== 403) return false;
  try {
    return ((await res.clone().json()) as { code?: unknown }).code === 'csrf';
  } catch {
    return false;
  }
}

async function refreshSession(): Promise<void> {
  const res = await fetch(SESSION_URL, { method: 'GET' });
  if (res.ok) setSession((await res.json()) as SessionOut);
}

export const apiFetch = async <T>(url: string, options: RequestInit): Promise<T> => {
  const method = (options.method ?? 'GET').toUpperCase();
  let res = await fetch(url, withToken(options, method));
  if (!SAFE.has(method) && (await refusedForToken(res))) {
    // The token this device had is not the session's (signed in again in another tab, or never
    // read): ask for the current one and try once more.
    const before = getSession().user?.id;
    await refreshSession();
    // Only for the same account: a write typed by one account is never sent as another's.
    if (getSession().user?.id === before) res = await fetch(url, withToken(options, method));
  }
  // A wrong password is a 401 too, but it ends nothing: nobody was signed in on that request.
  const signingIn = method === 'POST' && new URL(url, location.href).pathname === SESSION_URL;
  if (res.status === 401 && !signingIn) sessionEnded();
  if (isGatewayError(res)) throw new Error(`No answer from the server (HTTP ${res.status})`);
  if (!res.ok) throw await errorOf(res);
  return dataOf<T>(res);
};
