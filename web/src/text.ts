/** Small pieces of wording several pages share. */

/** "1 recipe", "2 recipes"; `nouns` for a plural that is not the noun with an s. */
export const plural = (count: number, noun: string, nouns = `${noun}s`): string =>
  `${count} ${count === 1 ? noun : nouns}`;

/** "a", "a and b", "a, b and c". */
export const listed = (items: string[]): string =>
  items.length < 2 ? items.join('') : `${items.slice(0, -1).join(', ')} and ${items.at(-1)}`;

/** Why the server refused a request, in its own words (a 422's first message); null if it gave none. */
export function serverMessage(error: unknown): string | null {
  const { info } = (error ?? {}) as { info?: { detail?: unknown } };
  const detail = info?.detail;
  const message =
    typeof detail === 'string'
      ? detail
      : Array.isArray(detail) && typeof detail[0]?.msg === 'string'
        ? (detail[0].msg as string)
        : null;
  return message !== null && message.trim() !== '' ? message : null;
}
