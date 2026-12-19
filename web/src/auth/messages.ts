/** Why a sign-in failed, in words for the person at the form. */
export function signInErrorText(error: unknown): string {
  const { status, info } = (error ?? {}) as { status?: number; info?: { detail?: unknown } };
  if (status === undefined)
    return 'Could not reach the server. Check the connection, then try again.';
  if (status === 401) return 'Wrong username or password.';
  if (typeof info?.detail === 'string' && (status === 429 || status === 403)) return info.detail;
  return 'Could not sign in. Try again.';
}

/** Why an account change on the Users page failed: the server's own words where it gives them. */
export function accountErrorText(error: unknown): string {
  const { status, info } = (error ?? {}) as { status?: number; info?: { detail?: unknown } };
  if (status === undefined)
    return 'Could not reach the server. Check the connection, then try again.';
  const detail = info?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    const first = detail[0] as { msg?: unknown } | undefined;
    if (typeof first?.msg === 'string') return first.msg.replace(/^Value error, /, '');
  }
  return 'Could not save that. Try again.';
}
