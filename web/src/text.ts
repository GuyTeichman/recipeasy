/** Small pieces of wording several pages share. */

/** "1 recipe", "2 recipes"; `nouns` for a plural that is not the noun with an s. */
export const plural = (count: number, noun: string, nouns = `${noun}s`): string =>
  `${count} ${count === 1 ? noun : nouns}`;

/** "a", "a and b", "a, b and c". */
export const listed = (items: string[]): string =>
  items.length < 2 ? items.join('') : `${items.slice(0, -1).join(', ')} and ${items.at(-1)}`;

/**
 * A name put inside an English sentence, kept apart when it reads right to left: without that, the
 * words and numbers next to a Hebrew name change places with it. The marks (U+2068, U+2069) are
 * invisible; in markup, `<bdi>` or `dir="auto"` does the same.
 */
export const isolated = (name: string): string =>
  /[\p{Script=Hebrew}\p{Script=Arabic}]/u.test(name) ? `\u2068${name}\u2069` : name;

/** A message, trimmed and ending in one full stop, its words as they are. */
export const stopped = (message: string): string => {
  const trimmed = message.trim();
  return /[.!?]$/.test(trimmed) ? trimmed : `${trimmed}.`;
};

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
