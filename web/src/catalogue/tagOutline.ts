import type { TagNodeOut, TagUsageOut } from '../api/generated/recipeasy.schemas';
import { tagParents, withAncestors } from '../matrix/matrix';
import { shelfOrder } from '../shelves/shelves';
import { listed } from '../text';

// The type tag hierarchy as the Categories and tags page shows it (#317). Pure, so the arranging
// and what a merge or delete does to it are tested without rendering.

/** One place a type tag sits; a tag under several others has a place under each. */
export interface TagPlace {
  tag: TagNodeOut;
  /** The ids from the top tag down to this one: unique, unlike the tag's id. */
  path: string;
  /** The names of the other tags it sits under. */
  alsoUnder: string[];
  /** ", under Frostings, Buttercreams" for a tag listed more than once, to tell its places apart. */
  where: string;
  children: TagPlace[];
}

/** The tags directly under `id`, in the order given. */
export function tagsUnder(id: string, tags: readonly TagNodeOut[]): TagNodeOut[] {
  const parents = tagParents(tags);
  return tags.filter((tag) => parents.get(tag.id)?.includes(id));
}

/** The names of the tags with these ids. */
export function tagNames(ids: readonly string[], tags: readonly TagNodeOut[]): string[] {
  return tags.filter((tag) => ids.includes(tag.id)).map((tag) => tag.name);
}

/** The type tags nested, top tags in the shelves' default order. The server keeps out cycles. */
export function tagOutline(tags: readonly TagNodeOut[]): TagPlace[] {
  const parents = tagParents(tags);
  const place = (
    tag: TagNodeOut,
    above?: { id: string; path: string; names: string[] },
  ): TagPlace => {
    const path = above ? `${above.path}/${tag.id}` : tag.id;
    const others = (parents.get(tag.id) ?? []).filter((id) => id !== above?.id);
    const names = above?.names ?? [];
    const twice = [...withAncestors(tag.id, parents)].some((id) => parents.get(id)!.length > 1);
    const here = { id: tag.id, path, names: [...names, tag.name] };
    return {
      tag,
      path,
      where: twice ? `, under ${names.join(', ')}` : '',
      alsoUnder: tagNames(others, tags),
      children: tagsUnder(tag.id, tags).map((child) => place(child, here)),
    };
  };
  return shelfOrder(tags, { order: [] }).flatMap((id) => {
    const top = tags.find((tag) => tag.id === id); // none for the Untagged shelf
    return top ? [place(top)] : [];
  });
}

/** The ids of every tag inside `id`, however far down, each once; not `id` itself. */
export function tagsInside(id: string, tags: readonly TagNodeOut[]): Set<string> {
  const parents = tagParents(tags);
  const inside = new Set<string>();
  for (const tag of tags) {
    if (tag.id !== id && withAncestors(tag.id, parents).has(id)) inside.add(tag.id);
  }
  return inside;
}

/** The tags in use (#499): each a recipe or variant uses, and every tag above one of those. */
export function usedTags(tags: readonly TagNodeOut[], usage: readonly TagUsageOut[]): Set<string> {
  const parents = tagParents(tags);
  return new Set(
    usage
      .filter((use) => use.recipes > 0 || use.variants > 0)
      .flatMap((use) => [...withAncestors(use.tag_id, parents)]),
  );
}

/** How many recipes are under each tag: carrying it, or a tag inside it. A tag none is under is left out. */
export function recipesUnder(
  recipes: readonly { tags: readonly { id: string }[] }[],
  tags: readonly TagNodeOut[],
): Map<string, number> {
  const parents = tagParents(tags);
  const counts = new Map<string, number>();
  for (const recipe of recipes) {
    const under = new Set(recipe.tags.flatMap((tag) => [...withAncestors(tag.id, parents)]));
    for (const id of under) counts.set(id, (counts.get(id) ?? 0) + 1);
  }
  return counts;
}

/** Only the places of the tags in `keep`, nested as before: a place under a dropped one goes with it. */
export function keepPlaces(places: readonly TagPlace[], keep: ReadonlySet<string>): TagPlace[] {
  return places
    .filter((place) => keep.has(place.tag.id))
    .map((place) => ({ ...place, children: keepPlaces(place.children, keep) }));
}

/** How many tags long the longest path from a top tag down to this one is: 1 for a top tag. */
export function tagLevel(id: string, tags: readonly TagNodeOut[]): number {
  const parents = tagParents(tags);
  const level = (at: string, seen: ReadonlySet<string>): number => {
    const above = (parents.get(at) ?? []).filter((parent) => !seen.has(parent)); // a cycle is cut
    return 1 + Math.max(0, ...above.map((parent) => level(parent, new Set([...seen, parent]))));
  };
  return level(id, new Set([id]));
}

/** The ids of the tags above a tag where the outline first lists it, top first; none for a flat tag. */
export function firstPath(id: string, tags: readonly TagNodeOut[]): string[] {
  const find = (places: readonly TagPlace[]): TagPlace | undefined => {
    for (const place of places) {
      if (place.tag.id === id) return place;
      const found = find(place.children);
      if (found) return found;
    }
    return undefined;
  };
  return find(tagOutline(tags))?.path.split('/').slice(0, -1) ?? [];
}

const verb = (tags: readonly TagNodeOut[], one: string, many: string) =>
  tags.length === 1 ? one : many;

/** The tags by name, or how many when there are more than a question can hold. */
const named = (tags: readonly TagNodeOut[]) =>
  tags.length > 3 ? `${tags.length} tags` : listed(tags.map((tag) => tag.name));

/** What becomes of tags that lose the parent `gone` and get no other for it. */
function leftWithout(gone: TagNodeOut, children: TagNodeOut[], tags: readonly TagNodeOut[]) {
  const parents = tagParents(tags);
  const tops = children.filter((child) => parents.get(child.id)?.every((id) => id === gone.id));
  const rest = children.filter((child) => !tops.includes(child));
  return [
    tops.length > 0 &&
      ` ${named(tops)} ${verb(tops, 'becomes a shelf of its own', 'become shelves of their own')}.`,
    rest.length > 0 &&
      ` ${named(rest)} ${verb(rest, 'stays under its', 'stay under their')} other parents.`,
  ]
    .filter(Boolean)
    .join('');
}

function movesUnder(children: TagNodeOut[], how: string, targets: string[]) {
  const which =
    children.length > 3
      ? `The ${named(children)} under it`
      : `The ${verb(children, 'tag', 'tags')} under it, ${named(children)},`;
  return ` ${which} ${verb(children, 'moves', 'move')} ${how} ${listed(targets)}.`;
}

/** What deleting a tag does to the tags under it, as sentences to add to the question; '' for none. */
export function deleteEffect(tag: TagNodeOut, tags: readonly TagNodeOut[]): string {
  const children = tagsUnder(tag.id, tags);
  if (children.length === 0) return '';
  const parents = tagParents(tags);
  const above = parents.get(tag.id) ?? [];
  // By the parents each child gains: it may be under some of them already.
  const moving = new Map<string, TagNodeOut[]>();
  const staying: TagNodeOut[] = [];
  for (const child of children) {
    const gained = above.filter((id) => !parents.get(child.id)?.includes(id));
    if (gained.length === 0) staying.push(child);
    else moving.set(gained.join(), [...(moving.get(gained.join()) ?? []), child]);
  }
  return (
    [...moving]
      .map(([gained, group]) => movesUnder(group, 'up under', tagNames(gained.split(','), tags)))
      .join('') + leftWithout(tag, staying, tags)
  );
}

/**
 * What merging `tag` into `kept` does to the hierarchy, likewise: the server moves the links onto
 * the kept tag, but for any on a tag that is not a type tag or that would put a tag under itself.
 */
export function mergeEffect(
  tag: TagNodeOut,
  kept: TagNodeOut,
  tags: readonly TagNodeOut[],
): string {
  const parents = tagParents(tags);
  const aboveKept = withAncestors(kept.id, parents);
  const children = tagsUnder(tag.id, tags);
  const moving = children.filter(
    (child) =>
      kept.kind === 'type' && !aboveKept.has(child.id) && !parents.get(child.id)?.includes(kept.id),
  );
  const gained = (parents.get(tag.id) ?? []).filter(
    (id) =>
      kept.kind === 'type' &&
      !parents.get(kept.id)?.includes(id) &&
      !withAncestors(id, parents).has(kept.id),
  );
  const keptParents = parents.get(kept.id) ?? [];
  const also = keptParents.some((id) => id !== tag.id) ? 'also ' : '';
  const unshelved = keptParents.length === 0 ? ', no longer a shelf of its own' : '';
  return [
    tag.kind === 'type' &&
      kept.kind !== 'type' &&
      ` ${kept.name} is not a type tag, so those recipes come off the shelves they are on through ${tag.name}.`,
    moving.length > 0 && movesUnder(moving, 'under', [kept.name]),
    leftWithout(
      tag,
      children.filter(
        (child) => !moving.includes(child) && (child.id !== kept.id || gained.length === 0),
      ),
      tags,
    ),
    gained.length > 0 &&
      ` ${kept.name} is then ${also}under ${listed(tagNames(gained, tags))}${unshelved}.`,
  ]
    .filter(Boolean)
    .join('');
}

/**
 * The parents chosen in an open editor, once the stored ones changed under it (a parent deleted or
 * merged): the stored ones now, with what the cook added since `before` and without what they
 * removed. An added tag not in `allowed` any more is dropped.
 */
export function keepParentEdits(
  before: readonly string[],
  chosen: readonly string[],
  now: readonly string[],
  allowed: ReadonlySet<string>,
): string[] {
  if (before.join() === now.join())
    return chosen.filter((id) => now.includes(id) || allowed.has(id));
  return [
    ...now.filter((id) => !before.includes(id) || chosen.includes(id)),
    ...chosen.filter((id) => !before.includes(id) && !now.includes(id) && allowed.has(id)),
  ];
}
