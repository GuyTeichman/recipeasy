import type { UnitOut } from '../api/generated/recipeasy.schemas';

/** A sub-recipe line's unit: a multiple of that recipe's yield. */
export const MULTIPLE = 'x';
// Spellings of the multiple a stored or imported line may carry ('x' is what the form sends).
const MULTIPLE_KEYS = new Set([MULTIPLE, '\u00d7', 'recipe', 'recipes', 'batch', 'batches']);

/** The backend's lookup key for a unit name (domain/units.py): case, accents, dots, underscores and spacing ignored,
 * Hebrew and typographic quotes as ASCII. */
export function unitKey(name: string): string {
  return name
    .toLowerCase()
    .normalize('NFD')
    .replace(/\p{M}/gu, '')
    .replace(/[\u05f3\u2019]/g, "'")
    .replace(/[\u05f4\u201c\u201d]/g, '"')
    .replace(/[._]/g, ' ')
    .split(/\s+/)
    .filter(Boolean)
    .join(' ');
}

/** Whether a unit is a multiple of a sub-recipe ("× the recipe"), which only a sub-recipe line has. */
export function isMultiple(unit: string): boolean {
  return MULTIPLE_KEYS.has(unitKey(unit));
}

/** The canonical unit a stored name or alias stands for ("cup" is the US cup); null for free text. */
export function findUnit(units: readonly UnitOut[], name: string): UnitOut | null {
  const key = unitKey(name);
  return units.find((unit) => [unit.name, ...unit.aliases].some((n) => unitKey(n) === key)) ?? null;
}

interface Group {
  label: string;
  units: UnitOut[];
}

/** Units grouped for the menu, with the US, UK and Israeli measures apart so none is picked by mistake. */
export function groupUnits(units: readonly UnitOut[]): Group[] {
  const groups: Group[] = [
    { label: 'Weight', units: units.filter((u) => u.dimension === 'mass') },
    {
      label: 'Metric volume',
      units: units.filter((u) => u.dimension === 'volume' && u.system === 'metric'),
    },
    { label: 'US measures', units: units.filter((u) => u.system === 'us') },
    { label: 'UK (imperial) measures', units: units.filter((u) => u.system === 'uk') },
    // The Israeli cup (240 ml) and spoons: what a Hebrew recipe's כוס, כף and כפית mean.
    { label: 'Israeli cup, 15 and 5 ml spoons', units: units.filter((u) => u.system === 'il') },
    { label: 'Count', units: units.filter((u) => u.dimension === 'count') },
  ];
  const shown = new Set(groups.flatMap((g) => g.units));
  const rest = units.filter((u) => !shown.has(u));
  if (rest.length > 0) groups.push({ label: 'Other units', units: rest });
  return groups.filter((g) => g.units.length > 0);
}
