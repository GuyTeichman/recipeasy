import type {
  CategoryOut,
  DerivedTagGuideOut,
  DerivedTagsOut,
  DerivedTagsOutKosherLabel,
  SearchHitOut,
  VariantListEntryOut,
} from '../api/generated/recipeasy.schemas';

export type BadgeValue = 'yes' | 'no' | 'unknown';

/** One derived tag as a result shows it. */
export interface DerivedBadge {
  key: string;
  label: string;
  value: BadgeValue;
  /** No only because of optional lines ("contains optional tree nuts"). */
  optionalOnly: boolean;
  /** Kosher, Passover, Halal: shown with the sourcing note. */
  assumesSourcing: boolean;
}

const VALUES = new Set<string>(['yes', 'no', 'unknown']);

/**
 * A result's derived tags as badges, or null when they are hidden. Each says exactly what the API
 * says (CLAUDE.md rule 7): a value this app does not recognise reads unknown, never yes. A tag the
 * API says a stricter one implies (vegetarian, beside vegan) is left out, unless
 * `every` tag is asked for.
 */
export function derivedBadges(
  derived: DerivedTagsOut | null,
  guide: DerivedTagGuideOut,
  every = false,
): DerivedBadge[] | null {
  if (derived === null) return null;
  const definitions = new Map(guide.tags.map((tag) => [tag.key, tag]));
  const listed = derived.tags.filter((tag) => every || !tag.implied);
  return listed.map((tag) => {
    const definition = definitions.get(tag.key);
    // A tag the guide doesn't describe (a stale guide) can't show its sourcing caveat, so it
    // claims nothing: unknown, as an unrecognised value is.
    const value: BadgeValue =
      definition !== undefined && VALUES.has(tag.value) ? tag.value : 'unknown';
    return {
      key: tag.key,
      label: definition?.label ?? tag.key,
      value,
      optionalOnly: value === 'no' && tag.optional_only,
      assumesSourcing: definition?.assumes_sourcing ?? false,
    };
  });
}

/** The kosher label in words; unknown says so rather than guessing parve. */
export const KOSHER_LABELS: Record<DerivedTagsOutKosherLabel, string> = {
  meat: 'meat',
  dairy: 'dairy',
  parve: 'parve',
  meat_and_dairy: 'meat and dairy',
  unknown: 'unknown',
};

/** A base recipe and those of its variants that a search found. */
export interface HitGroup {
  recipeId: string;
  title: string;
  /** The base's own hit; null when only its variants matched. */
  base: SearchHitOut | null;
  variants: SearchHitOut[];
}

/** Hits grouped under their base recipe, each group placed where its best hit ranked. */
export function groupHits(hits: SearchHitOut[]): HitGroup[] {
  const groups = new Map<string, HitGroup>();
  for (const hit of hits) {
    let group = groups.get(hit.recipe_id);
    if (group === undefined) {
      group = { recipeId: hit.recipe_id, title: hit.title, base: null, variants: [] };
      groups.set(hit.recipe_id, group);
    }
    if (hit.variant_id === null) group.base = hit;
    else group.variants.push(hit);
  }
  return [...groups.values()];
}

/** The group's recipe's variants that the search did not find, in the order `variants` has them. */
export function otherVariants(
  group: HitGroup,
  variants: VariantListEntryOut[],
): VariantListEntryOut[] {
  const found = new Set(group.variants.map((hit) => hit.variant_id));
  return variants.filter(
    (variant) => variant.recipe_id === group.recipeId && !found.has(variant.id),
  );
}

/**
 * What the control that shows the others says while they are hidden. A variant that could not be
 * read was searched by its name only, so it is counted apart, never said not to match (rule 7).
 */
export function moreVariantsLabel(unmatched: number, unread: number): string {
  const variants = (count: number) => (count === 1 ? '1 more variant' : `${count} more variants`);
  if (unread === 0)
    return `${variants(unmatched)} that ${unmatched === 1 ? 'doesn’t' : 'don’t'} match`;
  if (unmatched === 0) return `${variants(unread)} that couldn’t be read`;
  const match = unmatched === 1 ? 'doesn’t match' : 'don’t match';
  return `${variants(unmatched + unread)}: ${unmatched} ${match}, ${unread} couldn’t be read`;
}

/** Something a filter offers: its id and the name to show. */
export interface Choice {
  id: string;
  label: string;
}

/** "Nuts / Tree nuts": each category after the ones above it, so nested names read clearly. */
export function categoryPaths(categories: CategoryOut[]): Choice[] {
  const byId = new Map(categories.map((category) => [category.id, category]));
  function path(category: CategoryOut, seen: Set<string>): string {
    const parent = category.parent_id === null ? undefined : byId.get(category.parent_id);
    // A cycle can't be stored, but a label is no place to loop forever if one ever were.
    if (parent === undefined || seen.has(parent.id)) return category.name;
    return `${path(parent, new Set([...seen, parent.id]))} / ${category.name}`;
  }
  return categories
    .map((category) => ({ id: category.id, label: path(category, new Set([category.id])) }))
    .sort((a, b) => a.label.localeCompare(b.label));
}

/** A badge's value in words, as a screen reader hears it: "no, optional ingredients only" too. */
export function valueWords(badge: DerivedBadge): string {
  return badge.optionalOnly ? 'no, optional ingredients only' : badge.value;
}
