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

/** What a line calls the recipe it uses: its title, with the variant of it, if any, in brackets. */
export function recipeWithVariant(
  title: string,
  variantId: string | null | undefined,
  variantNames: ReadonlyMap<string, string>,
): string {
  // Still loading, or gone: never the recipe alone, which would be another choice.
  return variantId ? `${title} (${variantNames.get(variantId) ?? 'one of its variants'})` : title;
}

/** What a line says of its amount ("200 g", "2 ×") and of what it uses ("Flour"); each may be blank. */
export function lineParts(
  line: LineDraft,
  units: readonly UnitOut[],
): { amount: string; name: string } {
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
  return { amount: [amount, multiple, unit].filter(Boolean).join(' '), name };
}

/**
 * A line in a few words, to pick it by in a step's "Uses" list: "200 g Flour". With no ingredient
 * picked, it is named as `written` (an import's line as the original says it, #484); with
 * nothing at all, as the list names it: "Ingredient 3".
 */
export function lineLabel(
  line: LineDraft,
  index: number,
  units: readonly UnitOut[],
  written?: string | null,
): string {
  const { amount, name } = lineParts(line, units);
  return [amount, name || written].filter(Boolean).join(' ') || `Ingredient ${index + 1}`;
}

/** Whether a line says nothing yet: no amount, no ingredient, and no words of an import's. */
export function blankLine(line: LineDraft, written?: string | null): boolean {
  return line.quantityText.trim() === '' && line.item === null && !written;
}
