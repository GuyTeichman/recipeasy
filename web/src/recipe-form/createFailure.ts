/** Why creating an ingredient failed, for the cook: the server's reason when the name is taken. */
export function createFailure(error: unknown): string {
  const { status, info } = (error ?? {}) as { status?: number; info?: { detail?: unknown } };
  if (status === 409 && typeof info?.detail === 'string')
    return `Could not create it: ${info.detail}`;
  return 'Could not create the ingredient. Try again.';
}
