import type { UnitOut } from '../api/generated/recipeasy.schemas';

/** A sub-recipe line's unit: a multiple of that recipe's yield. */
export const MULTIPLE = 'x';

/** The backend's lookup key for a unit name: case, dots, underscores and spacing ignored. */
export function unitKey(name: string): string {
  return name.toLowerCase().replace(/[._]/g, ' ').split(/\s+/).filter(Boolean).join(' ');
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

/** Units grouped for the menu, with the US and UK measures apart so neither is picked by mistake. */
export function groupUnits(units: readonly UnitOut[]): Group[] {
  const groups: Group[] = [
    { label: 'Weight', units: units.filter((u) => u.dimension === 'mass') },
    {
      label: 'Metric volume',
      units: units.filter((u) => u.dimension === 'volume' && u.system === 'metric'),
    },
    { label: 'US measures', units: units.filter((u) => u.system === 'us') },
    { label: 'UK (imperial) measures', units: units.filter((u) => u.system === 'uk') },
    { label: 'Count', units: units.filter((u) => u.dimension === 'count') },
  ];
  const shown = new Set(groups.flatMap((g) => g.units));
  const rest = units.filter((u) => !shown.has(u));
  if (rest.length > 0) groups.push({ label: 'Other units', units: rest });
  return groups.filter((g) => g.units.length > 0);
}
