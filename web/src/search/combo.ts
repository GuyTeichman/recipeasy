import { searchKey } from '../recipe-form/useCatalogue';

/** Something a combo box offers: its id, the name shown, and other names it is found by. */
export interface ComboOption {
  id: string;
  label: string;
  /** Other names that find it (an ingredient's aliases); not shown. */
  names?: string[];
}

/**
 * The options to offer for what is typed: none already chosen; with nothing typed, all of them in
 * the order given; else those with a name starting with the text, then those containing it.
 * Case, accents and spacing are ignored, as everywhere the app matches names.
 */
export function matchOptions(
  options: readonly ComboOption[],
  query: string,
  chosen: readonly string[],
): ComboOption[] {
  const open = options.filter((option) => !chosen.includes(option.id));
  const key = searchKey(query);
  if (key === '') return open;
  const starts: ComboOption[] = [];
  const contains: ComboOption[] = [];
  for (const option of open) {
    const keys = [option.label, ...(option.names ?? [])].map(searchKey);
    if (keys.some((name) => name.startsWith(key))) starts.push(option);
    else if (keys.some((name) => name.includes(key))) contains.push(option);
  }
  return [...starts, ...contains];
}
