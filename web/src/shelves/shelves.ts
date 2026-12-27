import type {
  RecipeSummaryOut,
  ShelfLayoutSetting,
  TagNodeOut,
  TagOut,
  VariantListEntryOut,
} from '../api/generated/recipeasy.schemas';
import { filterByTags, type TagParents, tagParents, withAncestors } from '../matrix/matrix';
import { nameKey } from '../recipe-form/names';

// The Recipes page's shelves (#285): one shelf per top type tag, each a row of the recipes and
// variants under it through the type tag hierarchy, newest first, each variant after its original
// (#385). Pure, so the shelving, ordering,
// hiding and lucky draw are tested without rendering.

/** The shelf of recipes with no type tag; the layout names it by this id. */
export const UNTAGGED = 'untagged';
/** The no-type-tag shelf's name on screen (#388): plain words, where the code says untagged. */
export const UNTAGGED_NAME = 'Not sorted yet';

/**
 * The front page's default order, by tag name: the things a baker makes, then the components that
 * go into them. A top tag not named here follows, by name; Untagged comes last.
 */
export const DEFAULT_ORDER = [
  'Cakes',
  'Pastries',
  'Cookies',
  'Breads',
  'Pies & tarts',
  'Brownies & bars',
  'Meringues',
  'Frostings',
  'Fillings',
  'Glazes & syrups',
  'Sauces',
];

/** A card on a shelf: a recipe, or a variant as the resolved recipe it is (#283). */
export interface ShelfEntry {
  /** Unique across recipes and variants: the page it opens. */
  key: string;
  href: string;
  name: string;
  /** The recipe it is, or the base a variant varies. */
  recipeId: string;
  /** A variant's 'Variant of …' line. */
  variantOf: string | null;
  photoUrl: string | null;
  tags: readonly TagOut[];
  /** When it was last added or edited, which orders a shelf. */
  updatedAt: string;
  work_time_s: number | null;
  total_time_s: number | null;
}

/**
 * The variant list as this version reads it: an offline copy saved before #285 has no `tags` or
 * `updated_at` on its entries, and is read as untagged and as old as it was created.
 */
export function readVariants(data: unknown): VariantListEntryOut[] {
  if (!Array.isArray(data)) return [];
  return (data as Partial<VariantListEntryOut>[]).map((variant) => ({
    ...(variant as VariantListEntryOut),
    tags: Array.isArray(variant.tags) ? variant.tags : [],
    updated_at: variant.updated_at ?? variant.created_at ?? '',
    created_at: variant.created_at ?? '',
  }));
}

/** Every recipe and variant as a card. */
export function shelfEntries(
  recipes: readonly RecipeSummaryOut[],
  variants: readonly VariantListEntryOut[],
): ShelfEntry[] {
  return [
    ...recipes.map((recipe) => ({
      key: `/recipes/${recipe.id}`,
      href: `/recipes/${recipe.id}`,
      name: recipe.title,
      recipeId: recipe.id,
      variantOf: null,
      photoUrl: recipe.photo_url,
      tags: recipe.tags,
      updatedAt: recipe.updated_at,
      work_time_s: recipe.work_time_s,
      total_time_s: recipe.total_time_s,
    })),
    ...variants.map((variant) => {
      const href = `/recipes/${variant.recipe_id}/variants/${variant.id}`;
      return {
        key: href,
        href,
        name: variant.name,
        recipeId: variant.recipe_id,
        variantOf: variant.base_title,
        photoUrl: variant.photo_url,
        tags: variant.tags,
        updatedAt: variant.updated_at,
        work_time_s: variant.work_time_s,
        total_time_s: variant.total_time_s,
      };
    }),
  ];
}

/** The entries under every chosen tag (or all of them, with none chosen): the page's filter. */
export function filterEntries(
  entries: readonly ShelfEntry[],
  tagIds: readonly string[],
  tags: readonly TagNodeOut[],
): ShelfEntry[] {
  return filterByTags(entries, tagIds, tagParents(tags));
}

/** A shelf: a tag (or Untagged) and its entries, newest first, each variant after its original. */
export interface Shelf {
  id: string;
  name: string;
  /** The tag whose page the shelf's title opens; null for Untagged. */
  tagId: string | null;
  entries: ShelfEntry[];
}

/** The type tags at the top of the hierarchy: one shelf each. */
export function topTags(tags: readonly TagNodeOut[]): TagNodeOut[] {
  const parents = tagParents(tags);
  return tags.filter((tag) => tag.kind === 'type' && parents.get(tag.id)?.length === 0);
}

const DEFAULT_RANK = new Map(DEFAULT_ORDER.map((name, index) => [nameKey(name), index]));

/** Code-point order of name keys, as the server sorts names. */
function compareKeys(a: string, b: string) {
  return a < b ? -1 : a > b ? 1 : 0;
}

/**
 * Every shelf's id in the order the page shows them: the layout's order first (ids it names that
 * are still shelves), then the rest by the default order, the other top tags by name, Untagged last.
 */
export function shelfOrder(
  tags: readonly TagNodeOut[],
  layout: Pick<ShelfLayoutSetting, 'order'>,
): string[] {
  const top = topTags(tags);
  const rest = [...top].sort((a, b) => {
    const rankA = DEFAULT_RANK.get(nameKey(a.name)) ?? DEFAULT_ORDER.length;
    const rankB = DEFAULT_RANK.get(nameKey(b.name)) ?? DEFAULT_ORDER.length;
    return (
      rankA - rankB || compareKeys(nameKey(a.name), nameKey(b.name)) || compareKeys(a.id, b.id)
    );
  });
  const known = new Set([...top.map((tag) => tag.id), UNTAGGED]);
  const stored = [...new Set(layout.order.filter((id) => known.has(id)))];
  const placed = new Set(stored);
  return [...stored, ...[...rest.map((tag) => tag.id), UNTAGGED].filter((id) => !placed.has(id))];
}

/** The type tags an entry is under: the ones it carries and every one above them. */
function typeTagsUnder(entry: ShelfEntry, parents: TagParents, types: ReadonlySet<string>) {
  return new Set(
    entry.tags
      .filter((tag) => types.has(tag.id))
      .flatMap((tag) => [...withAncestors(tag.id, parents)])
      .filter((id) => types.has(id)),
  );
}

/**
 * `sorted` in its order, but each recipe's variants right after it, by name (#385): a recipe's cards
 * sit together, the original first. A variant whose original is not among them stays where it is.
 */
export function baseFirst<T extends { key: string; name: string }>(
  sorted: readonly T[],
  recipeOf: (item: T) => string,
  isVariant: (item: T) => boolean,
): T[] {
  const originals = new Set(sorted.filter((item) => !isVariant(item)).map(recipeOf));
  const following = new Map<string, T[]>();
  for (const item of sorted) {
    if (isVariant(item) && originals.has(recipeOf(item))) {
      following.set(recipeOf(item), [...(following.get(recipeOf(item)) ?? []), item]);
    }
  }
  for (const variants of following.values()) {
    variants.sort(
      (a, b) => compareKeys(nameKey(a.name), nameKey(b.name)) || compareKeys(a.key, b.key),
    );
  }
  return sorted.flatMap((item) =>
    !isVariant(item)
      ? [item, ...(following.get(recipeOf(item)) ?? [])]
      : originals.has(recipeOf(item))
        ? []
        : [item],
  );
}

/** Newest first by when each was last added or edited, then each variant after its original. */
function newestFirst(entries: ShelfEntry[]): ShelfEntry[] {
  entries.sort(
    (a, b) =>
      compareKeys(b.updatedAt, a.updatedAt) ||
      compareKeys(nameKey(a.name), nameKey(b.name)) ||
      compareKeys(a.key, b.key),
  );
  return baseFirst(
    entries,
    (entry) => entry.recipeId,
    (entry) => entry.variantOf !== null,
  );
}

/**
 * The tag list, plus any type tag the entries carry that it lacks (when it failed to load, or an
 * offline copy predates it), each as a top tag: such an entry is shelved by its own tags, never
 * swept onto Untagged.
 */
function withCarriedTypes(entries: readonly ShelfEntry[], tags: readonly TagNodeOut[]) {
  const known = new Set(tags.map((tag) => tag.id));
  const extra = new Map<string, TagNodeOut>();
  for (const tag of entries.flatMap((entry) => entry.tags)) {
    if (tag.kind === 'type' && !known.has(tag.id)) extra.set(tag.id, { ...tag, parents: [] });
  }
  return extra.size === 0 ? tags : [...tags, ...extra.values()];
}

/**
 * The order to store after moving shelf `id` one place up (-1) or down (1); null when it cannot
 * go further. Untagged is stored only once the cook has placed it (moved it, or moved a shelf past
 * it), so it otherwise stays last, and a top tag added later comes after the stored ones, in the
 * default order, before it.
 */
export function moveShelf(
  tags: readonly TagNodeOut[],
  layout: Pick<ShelfLayoutSetting, 'order'>,
  id: string,
  by: -1 | 1,
): string[] | null {
  const order = shelfOrder(tags, layout);
  const index = order.indexOf(id);
  const other = order[index + by];
  if (index < 0 || other === undefined) return null;
  order[index] = other;
  order[index + by] = id;
  const placeUntagged = layout.order.includes(UNTAGGED) || id === UNTAGGED || other === UNTAGGED;
  return placeUntagged ? order : order.filter((shelf) => shelf !== UNTAGGED);
}

/**
 * The front page's shelves, in order, each with its entries newest first, a variant after its
 * original when the original is on the shelf too. An entry sits on every
 * top shelf it reaches through the hierarchy (Ganache under Frostings and under Fillings); one with
 * no type tag sits on Untagged. Hidden shelves are left out unless `withHidden`; so is a shelf with
 * nothing on it.
 */
export function buildShelves(
  entries: readonly ShelfEntry[],
  tags: readonly TagNodeOut[],
  layout: ShelfLayoutSetting,
  { withHidden = false }: { withHidden?: boolean } = {},
): Shelf[] {
  tags = withCarriedTypes(entries, tags);
  const parents = tagParents(tags);
  const types = new Set(tags.filter((tag) => tag.kind === 'type').map((tag) => tag.id));
  const byShelf = new Map<string, ShelfEntry[]>();
  for (const entry of entries) {
    const under = typeTagsUnder(entry, parents, types);
    const tops = [...under].filter((id) => (parents.get(id) ?? []).length === 0);
    for (const id of tops.length > 0 ? tops : [UNTAGGED]) {
      byShelf.set(id, [...(byShelf.get(id) ?? []), entry]);
    }
  }
  const names = new Map(tags.map((tag) => [tag.id, tag.name]));
  const hidden = new Set(withHidden ? [] : layout.hidden);
  return shelfOrder(tags, layout)
    .filter((id) => !hidden.has(id) && byShelf.has(id))
    .map((id) => ({
      id,
      name: id === UNTAGGED ? UNTAGGED_NAME : (names.get(id) ?? ''),
      tagId: id === UNTAGGED ? null : id,
      entries: newestFirst(byShelf.get(id)!),
    }));
}

/**
 * A tag's page: a shelf for each tag directly under it, by name (Cakes → Cheesecakes, Layer
 * cakes, …), then "Other" for what sits under the tag but under none of those (a recipe tagged
 * just Cakes). A tag with nothing under it has the one shelf "All". Empty shelves are left out.
 */
export function childShelves(
  tagId: string,
  entries: readonly ShelfEntry[],
  tags: readonly TagNodeOut[],
): Shelf[] {
  const parents = tagParents(tags);
  const children = tags
    .filter((tag) => parents.get(tag.id)?.includes(tagId))
    .sort((a, b) => compareKeys(nameKey(a.name), nameKey(b.name)) || compareKeys(a.id, b.id));
  const reached = entries.map((entry) => ({
    entry,
    under: new Set(entry.tags.flatMap((tag) => [...withAncestors(tag.id, parents)])),
  }));
  const mine = reached.filter(({ under }) => under.has(tagId));
  const shelves: Shelf[] = children.map((child) => ({
    id: child.id,
    name: child.name,
    tagId: child.id,
    entries: newestFirst(mine.filter(({ under }) => under.has(child.id)).map(({ entry }) => entry)),
  }));
  const rest = mine.filter(({ under }) => !children.some((child) => under.has(child.id)));
  shelves.push({
    id: `${tagId}:rest`,
    name: children.length > 0 ? 'Other' : 'All',
    tagId: null,
    entries: newestFirst(rest.map(({ entry }) => entry)),
  });
  return shelves.filter((shelf) => shelf.entries.length > 0);
}

/** Each entry once, from all the shelves given: what a lucky draw picks from. */
export function luckyPool(shelves: readonly Shelf[]): ShelfEntry[] {
  const byKey = new Map<string, ShelfEntry>();
  for (const shelf of shelves) for (const entry of shelf.entries) byKey.set(entry.key, entry);
  return [...byKey.values()];
}

/** How many recent picks the device remembers. */
export const RECENT_PICKS = 20;

/**
 * A random entry of the pool, avoiding the ones picked most recently: up to half the pool (at most
 * RECENT_PICKS), so a small pool still varies and a pool of one still answers. Null for an empty
 * pool. `recent` is most recent first; `random` returns [0, 1), as Math.random.
 */
export function drawLucky(
  pool: readonly ShelfEntry[],
  recent: readonly string[],
  random: () => number = Math.random,
): ShelfEntry | null {
  if (pool.length === 0) return null;
  const inPool = new Set(pool.map((entry) => entry.key));
  const avoid = new Set(
    recent.filter((key) => inPool.has(key)).slice(0, Math.max(1, Math.floor(pool.length / 2))),
  );
  const candidates = pool.filter((entry) => !avoid.has(entry.key));
  const from = candidates.length > 0 ? candidates : pool;
  return from[Math.min(from.length - 1, Math.floor(random() * from.length))]!;
}

/** The recent picks with `key` the most recent. */
export function rememberPick(recent: readonly string[], key: string): string[] {
  return [key, ...recent.filter((k) => k !== key)].slice(0, RECENT_PICKS);
}
