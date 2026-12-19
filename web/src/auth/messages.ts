/** Why a sign-in failed, in words for the person at the form. */
export function signInErrorText(error: unknown): string {
  const { status, info } = (error ?? {}) as { status?: number; info?: { detail?: unknown } };
  if (status === undefined)
    return 'Could not reach the server. Check the connection, then try again.';
  if (status === 401) return 'Wrong username or password.';
  if (typeof info?.detail === 'string' && (status === 429 || status === 403)) return info.detail;
  return 'Could not sign in. Try again.';
}
