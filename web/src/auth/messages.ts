import { apiError } from '../api/errors';

const UNREACHABLE = 'Could not reach the server. Check the connection, then try again.';

/** Why a sign-in failed, in words for the person at the form. */
export function signInErrorText(error: unknown): string {
  const { status, detail } = apiError(error);
  if (status === undefined) return UNREACHABLE;
  if (status === 401) return 'Wrong username or password.';
  if (detail !== null && (status === 429 || status === 403)) return detail;
  return 'Could not sign in. Try again.';
}

/** Why an account change on the Users page failed: the server's own words where it gives them. */
export function accountErrorText(error: unknown): string {
  const { status, reason } = apiError(error);
  if (status === undefined) return UNREACHABLE;
  return reason?.replace(/^Value error, /, '') ?? 'Could not save that. Try again.';
}
