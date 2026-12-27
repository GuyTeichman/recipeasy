/**
 * A failed API request: what the server answered (backend/src/recipeasy/api/errors.py has the
 * shapes), and the sentence that says so. Every page reads and words failures through here.
 */
import { stopped } from '../text';
import type { ValidationError } from './generated/recipeasy.schemas';

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null;

const words = (value: unknown): string | null =>
  typeof value === 'string' && value.trim() !== '' ? value : null;

/**
 * Why a request failed. No `status` means there is no answer of the server's own: a lost connection,
 * a proxy's word that it is down, or a success that cannot be read.
 */
export class ApiError extends Error {
  readonly status?: number;
  /** The answer's body: parsed JSON, or its text when it is not JSON. */
  readonly info?: unknown;

  constructor(
    { status, info }: { status?: number; info?: unknown },
    message = status === undefined ? 'No answer from the server' : `HTTP ${status}`,
    options?: ErrorOptions,
  ) {
    super(message, options);
    this.name = 'ApiError';
    this.status = status;
    this.info = info;
  }

  private get body(): Record<string, unknown> {
    return isRecord(this.info) ? this.info : {};
  }

  /** The name the server gives a refusal the app tells apart (`revision_changed`). */
  get code(): string | null {
    return words(this.body.code);
  }

  /** The server's own message, when it gave one for the whole request. */
  get detail(): string | null {
    return words(this.body.detail);
  }

  /** A 422's messages, each with the place in the request it is about (`loc`); null for any other. */
  get problems(): ValidationError[] | null {
    const { detail } = this.body;
    return Array.isArray(detail) ? (detail as ValidationError[]) : null;
  }

  /** Why, in the server's words: its message, or a 422's first; null if it gave none. */
  get reason(): string | null {
    return this.detail ?? words(this.problems?.[0]?.msg);
  }
}

/** Any caught value as an `ApiError`: a network failure, or a refusal kept as plain data, too. */
export function apiError(error: unknown): ApiError {
  if (error instanceof ApiError) return error;
  const { status, info } = isRecord(error) ? error : {};
  return new ApiError({ status: typeof status === 'number' ? status : undefined, info });
}

/** Whether the server refused what was asked, so that asking otherwise is what helps: not a failure that may pass. */
export const isRefusal = (error: unknown): boolean =>
  [404, 409, 422].includes(apiError(error).status ?? 0);

/**
 * What failed, then the usual advice: "Could not load the tags. Check that the server is running, …".
 * With the device itself offline that advice would mislead, so it says so and what still works
 * (#392). Online but out of reach (a phone away from the home server) is the server's to check.
 */
export function checkServer(failed: string, then: 'try again' | 'reload' = 'try again'): string {
  if (typeof navigator !== 'undefined' && navigator.onLine === false) {
    const next = then === 'reload' ? 'Reload' : 'Try again';
    return `${failed}. You're offline: recipes saved on this device still open, and new recipes and edits are kept as drafts on it. ${next} once you're connected.`;
  }
  return `${failed}. Check that the server is running, then ${then}.`;
}

interface Attempt {
  /** What was tried, after "Could not": "save the recipe". */
  action: string;
  /** The same before the server's reason, where that reads shorter: "save". */
  refused?: string;
  /** How the reason is written; as the server says it, with a full stop, unless given. */
  say?: (reason: string) => string;
}

/** Why something failed, as a sentence for the cook: the server's reason, or to check the server. */
export function describeError(
  error: unknown,
  { action, refused = action, say = stopped }: Attempt,
): string {
  const { reason } = apiError(error);
  return reason === null
    ? checkServer(`Could not ${action}`)
    : `Could not ${refused}: ${say(reason)}`;
}

/**
 * `describeError` for sending a file. Over its body limit the server may refuse one before reading
 * it, with a plain-text 413 and no reason, so what that means is said here.
 */
export function describeUpload(error: unknown, attempt: Attempt): string {
  const { status, reason } = apiError(error);
  if (reason !== null || status === undefined) return describeError(error, attempt);
  return `Could not ${attempt.action}${status === 413 ? ': the file is too large.' : '. Try again.'}`;
}
