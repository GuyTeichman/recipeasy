import type { ItemSize, UnitOut } from '../api/generated/recipeasy.schemas';
import type { LineDraft } from './draft';
import { findUnit, isMultiple } from './units';

const escape = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

export const SIZE_LABELS: Record<ItemSize, string> = {
  each: 'each',
  s: 'small',
  m: 'medium',
  l: 'large',
  xl: 'extra large',
};

/** A line in a few words, to pick it by in a step's "Uses" list: "200 g Flour", or "Line 3". */
export function lineLabel(line: LineDraft, index: number, units: readonly UnitOut[]): string {
  const amount = line.quantityText.trim();
  const known = line.unit === null ? null : findUnit(units, line.unit);
  const name = line.item?.name ?? '';
  // The unit is left out when the typed text already names it ("1 1/2 cups") or the item's name
  // does ("2-3" egg of Egg), so labels read "2-3 Egg", not "2-3 egg Egg".
  const named = (word: string) =>
    new RegExp(`(^|\\P{L})${escape(word)}(\\P{L}|$)`, 'iu').test(name);
  const unit =
    line.unit === null || /\p{L}/u.test(amount) || isMultiple(line.unit)
      ? null
      : known !== null && [known.name, ...known.aliases].some(named)
        ? null
        : (known?.label ?? line.unit);
  const multiple = line.unit !== null && isMultiple(line.unit) && amount ? '×' : null;
  const words = [amount, multiple, unit, name].filter(Boolean);
  return words.length > 0 ? words.join(' ') : `Line ${index + 1}`;
}
