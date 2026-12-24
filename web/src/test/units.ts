import type { UnitOut } from '../api/generated/recipeasy.schemas';

/** The backend's units as GET /api/units sends them: a subset, enough to tell US from UK. */
export const UNITS: UnitOut[] = [
  { name: 'g', label: 'g', system: 'metric', dimension: 'mass', aliases: ['gram', 'grams'] },
  { name: 'lb', label: 'lb', system: null, dimension: 'mass', aliases: ['pound'] },
  { name: 'ml', label: 'ml', system: 'metric', dimension: 'volume', aliases: [] },
  {
    name: 'us_cup',
    label: 'cup (US)',
    system: 'us',
    dimension: 'volume',
    aliases: ['cup', 'cups', 'c', 'us cup'],
  },
  {
    name: 'us_pint',
    label: 'pint (US)',
    system: 'us',
    dimension: 'volume',
    aliases: ['pint', 'pt'],
  },
  {
    name: 'uk_cup',
    label: 'cup (UK)',
    system: 'uk',
    dimension: 'volume',
    aliases: ['uk cup', 'imperial cup'],
  },
  { name: 'uk_pint', label: 'pint (UK)', system: 'uk', dimension: 'volume', aliases: ['uk pint'] },
  { name: 'egg', label: 'egg', system: null, dimension: 'count', aliases: ['eggs'] },
];
