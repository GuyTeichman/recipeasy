import type {
  DerivedTagGuideOut,
  DerivedTagsOut,
  UnrecordedFlagsOut,
} from '../api/generated/recipeasy.schemas';
import { type DerivedBadge, derivedBadges } from '../search/results';

/**
 * What a recipe's page says of its diet and allergen tags in a few lines, worked out from the derived
 * tags alone (CLAUDE.md rule 7): what a recorded fact says it contains, what it can be with suitable
 * products, and what is not known. Pure: no component, no network.
 */

/** Each allergen's "free" tag, and the word for what a recipe that fails it contains. */
const ALLERGENS: Record<string, string> = {
  gluten_free: 'gluten',
  dairy_free: 'dairy',
  egg_free: 'egg',
  tree_nut_free: 'tree nuts',
  peanut_free: 'peanuts',
  soy_free: 'soy',
  sesame_free: 'sesame',
  fish_free: 'fish',
  shellfish_free: 'shellfish',
};
/** The order the tags that read yes are named in: diets, then what people most often ask about. */
const ORDER = ['vegan', 'vegetarian', 'pescatarian', ...Object.keys(ALLERGENS), 'alcohol_free'];

export interface DietSummary {
  /** What it contains by a recorded fact: "gluten", or "optional tree nuts" when only optional lines do. */
  contains: string[];
  /** The allergens nothing can be said about yet. */
  unknown: string[];
  /** The tags that read yes, each only with suitable products; of a chain, the strictest alone. */
  canBe: string[];
  /** Those that also assume suitably sourced ingredients (kosher, halal). */
  sourced: string[];
}

/** The few lines, or null when every tag is unknown: there is then nothing to say but that. */
export function dietSummary(
  derived: DerivedTagsOut,
  guide: DerivedTagGuideOut,
): DietSummary | null {
  const badges = derivedBadges(derived, guide) ?? [];
  if (badges.every((badge) => badge.value === 'unknown')) return null;
  const byKey = new Map(badges.map((badge) => [badge.key, badge]));
  const allergens = Object.entries(ALLERGENS).flatMap(([key, word]) => {
    const badge = byKey.get(key);
    return badge === undefined ? [] : [{ badge, word }];
  });
  const yes = badges.filter((badge) => badge.value === 'yes');
  return {
    contains: allergens
      .filter(({ badge }) => badge.value === 'no')
      .map(({ badge, word }) => (badge.optionalOnly ? `optional ${word}` : word)),
    unknown: allergens.filter(({ badge }) => badge.value === 'unknown').map(({ word }) => word),
    canBe: withNutsTogether(yes.filter((badge) => !badge.assumesSourcing)),
    sourced: yes.filter((badge) => badge.assumesSourcing).map((badge) => badge.label),
  };
}

/** Labels in `ORDER`, tree-nut free and peanut free as one "Nut free" where both hold. */
function withNutsTogether(badges: DerivedBadge[]): string[] {
  const place = (badge: DerivedBadge) => (ORDER.indexOf(badge.key) + ORDER.length) % ORDER.length;
  const sorted = [...badges].sort((a, b) => place(a) - place(b));
  const both = ['tree_nut_free', 'peanut_free'].every((key) => sorted.some((b) => b.key === key));
  if (!both) return sorted.map((badge) => badge.label);
  return sorted
    .filter((badge) => badge.key !== 'peanut_free')
    .map((badge) => (badge.key === 'tree_nut_free' ? 'Nut free' : badge.label));
}

/** "a, b, c and 4 more": at most `most` items by name, the rest counted. */
export function fewOf(items: string[], most: number, separator = ', '): string {
  if (items.length <= most + 1) return items.join(separator);
  return `${items.slice(0, most).join(separator)} and ${items.length - most} more`;
}

export interface Gap {
  ingredientId: string;
  name: string;
  /** What is not recorded of it, in words; null for nothing at all recorded. */
  missing: string[] | null;
}

/** The ingredients that leave a tag unknown, each with the facts an unknown tag reads and it lacks. */
export function unrecordedFacts(
  derived: DerivedTagsOut,
  guide: DerivedTagGuideOut,
  unrecorded: readonly UnrecordedFlagsOut[],
): Gap[] {
  const unknown = new Set(
    derived.tags.filter((tag) => tag.value === 'unknown').map((tag) => tag.key),
  );
  const read = new Set(guide.tags.filter((tag) => unknown.has(tag.key)).flatMap((t) => t.reads));
  return unrecorded.flatMap((found) => {
    const missing = guide.flags.filter((f) => read.has(f.key) && found.flags.includes(f.key));
    if (missing.length === 0) return [];
    const nothing = guide.flags.every((flag) => found.flags.includes(flag.key));
    return [
      {
        ingredientId: found.ingredient_id,
        name: found.name,
        missing: nothing ? null : missing.map((flag) => flag.label.toLowerCase()),
      },
    ];
  });
}

/**
 * How a variant's diet differs from its base's: the tags that read yes for it and no for the base,
 * the strictest of a chain alone. A base's unknown is no difference, only not known.
 */
export function dietGained(
  variant: DerivedTagsOut | null | undefined,
  base: DerivedTagsOut | null | undefined,
  guide: DerivedTagGuideOut,
): string[] {
  if (!variant || !base) return [];
  const failed = new Set(base.tags.filter((tag) => tag.value === 'no').map((tag) => tag.key));
  return withNutsTogether(
    (derivedBadges(variant, guide) ?? []).filter(
      (badge) => badge.value === 'yes' && failed.has(badge.key) && !badge.assumesSourcing,
    ),
  );
}
