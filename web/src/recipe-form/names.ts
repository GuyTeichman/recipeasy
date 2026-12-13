/**
 * The backend's name key (domain/names.py): NFKC, invisible format characters dropped, case folded,
 * spaces collapsed. Accents are kept, as the backend keeps them. Used only to tell whether the typed
 * name is already taken; the server has the last word (a 409).
 */
export function nameKey(name: string): string {
  return name
    .normalize('NFKC')
    .replace(/\p{Cf}/gu, '')
    .toLowerCase()
    .replace(/ß/g, 'ss')
    .split(/\s+/u)
    .filter(Boolean)
    .join(' ');
}
