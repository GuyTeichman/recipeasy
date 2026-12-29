import type {
  DerivedTagGuideOut,
  DerivedTagsOut,
  UnrecordedFlagsOut,
} from '../api/generated/recipeasy.schemas';
import { type DerivedBadge, derivedBadges, KOSHER_LABELS } from '../search/results';

/**
 * What a recipe's page and a search result say of its diet and allergen tags in a few lines, worked out from the derived
 * tags alone (AGENTS.md rule 7): what a recorded fact says it contains, what it can be with suitable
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
/** What a recipe is said to contain: the allergens, and alcohol. */
const CONTENTS: Record<string, string> = { ...ALLERGENS, alcohol_free: 'alcohol' };
/** The order the tags that read yes are named in: diets, then what people most often ask about. */
const ORDER = ['vegan', 'vegetarian', 'pescatarian', ...Object.keys(ALLERGENS), 'alcohol_free'];

export interface DietSummary {
  /** What it contains by a recorded fact: "gluten", or "optional tree nuts" when only optional lines do. */
  contains: string[];
  /** The diets a recorded fact rules out: "Not vegetarian". */
  not: string[];
  /** All that nothing can be said about yet: "gluten", "whether vegan". */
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
  // Every tag: what a stricter one implies still decides what is said of its diet.
  const every = derivedBadges(derived, guide, true) ?? [];
  if (every.every((badge) => badge.value === 'unknown')) return null;
  const having = (value: DerivedBadge['value']) =>
    new Map(every.filter((badge) => badge.value === value).map((badge) => [badge.key, badge]));
  const [no, unknown] = [having('no'), having('unknown')];
  const yes = (derivedBadges(derived, guide) ?? []).filter((badge) => badge.value === 'yes');
  // Said by "Vegetarian" among what it can be, so not again as "Not vegan".
  const ruledOut = new Map(no);
  if (every.some((badge) => badge.key === 'vegetarian' && badge.value === 'yes')) {
    ruledOut.delete('vegan');
  }
  return {
    contains: contained(no),
    not: dietsRuledOut(ruledOut).map((words) => `N${words.slice(1)}`),
    unknown: [
      ...Object.entries(ALLERGENS).flatMap(([key, word]) => (unknown.has(key) ? [word] : [])),
      ...unknownDiets(unknown),
      ...(unknown.has('alcohol_free') ? ['whether alcohol free'] : []),
    ],
    canBe: withNutsTogether(yes.filter((badge) => !badge.assumesSourcing)),
    sourced: yes.filter((badge) => badge.assumesSourcing).map((badge) => badge.label),
  };
}

type Badges = ReadonlyMap<string, DerivedBadge>;

/** What a recipe failing these tags contains, allergens first: "dairy", "optional alcohol". */
function contained(no: Badges): string[] {
  return Object.entries(CONTENTS).flatMap(([key, word]) => {
    const badge = no.get(key);
    return badge === undefined ? [] : [badge.optionalOnly ? `optional ${word}` : word];
  });
}

const NOTHING_KNOWN = 'Contains: not known';

/**
 * A search result's one line: "Contains: gluten, egg · Not known: soy". Null when it is known to
 * contain none of them: a plain "contains nothing" would read as a promise. What is not known is said,
 * so that an allergen it leaves out is never taken for absent. Hidden tags (null: a patch needs review,
 * or it could not be worked out) are all not known, which claims nothing and so needs no guide; what
 * tags do say needs the guide, whose caveat goes with it.
 */
export function containsLine(
  derived: DerivedTagsOut | null,
  guide: DerivedTagGuideOut | undefined,
): string | null {
  if (derived === null) return NOTHING_KNOWN;
  if (guide === undefined) return null;
  const badges = new Map(
    (derivedBadges(derived, guide, true) ?? []).map((badge) => [badge.key, badge]),
  );
  const contains = contained(new Map([...badges].filter(([, badge]) => badge.value === 'no')));
  const unknown = Object.entries(CONTENTS).flatMap(([key, word]) =>
    (badges.get(key)?.value ?? 'unknown') === 'unknown' ? [word] : [],
  );
  if (unknown.length === Object.keys(CONTENTS).length) return NOTHING_KNOWN;
  const parts = [
    contains.length > 0 ? `Contains: ${contains.join(', ')}` : null,
    unknown.length > 0 ? `Not known: ${fewOf(unknown, 2)}` : null,
  ].filter((part) => part !== null);
  return parts.length > 0 ? parts.join(' · ') : null;
}

/**
 * The diets these failed tags rule out, in the fewest words: what is not vegetarian is not vegan
 * either. Both are said when it fails to be vegan in any case, but vegetarian only by optional lines.
 */
function dietsRuledOut(no: Badges): string[] {
  const words = (key: string, name: string) => {
    const badge = no.get(key);
    if (badge === undefined) return [];
    return [`not ${name}${badge.optionalOnly ? ' with its optional ingredients' : ''}`];
  };
  const [vegan, vegetarian] = [no.get('vegan'), no.get('vegetarian')];
  if (vegetarian === undefined) {
    return vegan ? words('vegan', 'vegan') : words('pescatarian', 'pescatarian');
  }
  const veganAnyway = vegan !== undefined && !vegan.optionalOnly && vegetarian.optionalOnly;
  return [...(veganAnyway ? words('vegan', 'vegan') : []), ...words('vegetarian', 'vegetarian')];
}

/**
 * The one diet to name of those not known. They are nested, so the unknown ones follow one another:
 * "whether vegetarian" speaks for all three, and the others are named only where that is known.
 */
function unknownDiets(unknown: Badges): string[] {
  const named = ['vegetarian', 'vegan', 'pescatarian'].find((key) => unknown.has(key));
  return named === undefined ? [] : [`whether ${named}`];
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
 * How a variant's diet differs from its base's, where both are known: `gained`, the tags that read
 * yes for it and no for the base, the strictest of a chain alone; and `lost`, the other way round, as
 * the facts they are ("contains tree nuts"). An unknown on either side is no difference.
 */
export function dietDifference(
  variant: DerivedTagsOut | null | undefined,
  base: DerivedTagsOut | null | undefined,
  guide: DerivedTagGuideOut,
): { gained: string[]; lost: string[] } {
  if (!variant || !base) return { gained: [], lost: [] };
  const inBase = new Map(base.tags.map((tag) => [tag.key, tag.value]));
  const gained = (derivedBadges(variant, guide) ?? []).filter(
    (badge) => badge.value === 'yes' && inBase.get(badge.key) === 'no' && !badge.assumesSourcing,
  );
  const lost = new Map(
    (derivedBadges(variant, guide, true) ?? [])
      .filter((badge) => badge.value === 'no' && inBase.get(badge.key) === 'yes')
      .map((badge) => [badge.key, badge]),
  );
  const contains = contained(lost);
  return {
    gained: withNutsTogether(gained),
    lost: [
      ...(contains.length > 0 ? [`contains ${contains.join(', ')}`] : []),
      ...dietsRuledOut(lost),
      // Not kosher is not kosher for Passover either.
      ...(lost.has('kosher')
        ? ['not kosher']
        : lost.has('kosher_for_passover')
          ? ['not kosher for Passover']
          : []),
      ...(lost.has('halal') ? ['not halal'] : []),
    ],
  };
}

/** An ingredient a yes tag or the kosher label holds for only with a suitable product (#234). */
export interface LabelCheck {
  ingredientId: string;
  name: string;
  /** Its flags recorded Depends that a yes rests on, in words, in the guide's order. */
  flags: string[];
  /** Used only on optional lines, wherever it is to be checked. */
  optional: boolean;
  /** What rests on it: the yes tags' labels, then the kosher label's word. */
  for: string[];
}

/**
 * Each ingredient to check on the label, once, with every flag a yes rests on: what the recipe
 * page's check line and its details say. Only a tag that reads yes and that the guide describes
 * counts, so nothing is said of a tag the page does not show as yes (rule 7); and the kosher
 * label's checks only for a known label. Empty for a copy kept offline from before.
 */
export function labelChecks(derived: DerivedTagsOut, guide: DerivedTagGuideOut): LabelCheck[] {
  const found = new Map<string, LabelCheck & { keys: Set<string> }>();
  const add = (checks: DerivedTagsOut['kosher_label_check'], what: string) => {
    for (const check of checks ?? []) {
      let entry = found.get(check.ingredient_id);
      if (entry === undefined) {
        entry = {
          ingredientId: check.ingredient_id,
          name: check.name,
          flags: [],
          optional: true,
          for: [],
          keys: new Set(),
        };
        found.set(check.ingredient_id, entry);
      }
      for (const key of check.flags) entry.keys.add(key);
      entry.optional &&= check.optional;
      if (!entry.for.includes(what)) entry.for.push(what);
    }
  };
  const badges = new Map((derivedBadges(derived, guide, true) ?? []).map((b) => [b.key, b]));
  for (const tag of derived.tags) {
    const badge = badges.get(tag.key);
    if (badge?.value === 'yes') add(tag.check, badge.label);
  }
  if (derived.kosher_label !== 'unknown') {
    add(derived.kosher_label_check, KOSHER_LABELS[derived.kosher_label] ?? derived.kosher_label);
  }
  const order = guide.flags.map((flag) => flag.key);
  const place = (key: string) => (order.indexOf(key) + order.length + 1) % (order.length + 1);
  const words = (key: string) =>
    guide.flags.find((flag) => flag.key === key)?.label.toLowerCase() ?? key.replaceAll('_', ' ');
  return [...found.values()].map(({ keys, ...entry }) => ({
    ...entry,
    flags: [...keys].sort((a, b) => place(a) - place(b)).map(words),
  }));
}

/** A search result's check line for one diet filter on: "Dairy free · check: dark chocolate". */
export interface CheckLine {
  key: string;
  label: string;
  /** Each ingredient to check, marked when it is used only on optional lines. */
  items: { ingredientId: string; name: string; optional: boolean }[];
}

/**
 * For each diet filter on, the ingredients its yes rests on (#234). Without a filter there is no
 * line: a result names no tag that reads yes, so it has none to qualify. Hidden tags, or no guide
 * (no caveat to go with them), say nothing.
 */
export function checkLines(
  derived: DerivedTagsOut | null,
  guide: DerivedTagGuideOut | undefined,
  filters: readonly string[],
): CheckLine[] {
  if (derived === null || guide === undefined) return [];
  const badges = new Map((derivedBadges(derived, guide, true) ?? []).map((b) => [b.key, b]));
  return filters.flatMap((key) => {
    const badge = badges.get(key);
    const tag = derived.tags.find((t) => t.key === key);
    const items = (tag?.check ?? []).map((check) => ({
      ingredientId: check.ingredient_id,
      name: check.name,
      optional: check.optional,
    }));
    if (badge?.value !== 'yes' || items.length === 0) return [];
    return [{ key, label: badge.label, items }];
  });
}
