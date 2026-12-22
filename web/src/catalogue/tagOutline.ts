import type { TagNodeOut } from '../api/generated/recipeasy.schemas';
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
  const place = (tag: TagNodeOut, above?: { id: string; path: string }): TagPlace => {
    const path = above ? `${above.path}/${tag.id}` : tag.id;
    const others = (parents.get(tag.id) ?? []).filter((id) => id !== above?.id);
    return {
      tag,
      path,
      alsoUnder: tagNames(others, tags),
      children: tagsUnder(tag.id, tags).map((child) => place(child, { id: tag.id, path })),
    };
  };
  return shelfOrder(tags, { order: [] }).flatMap((id) => {
    const top = tags.find((tag) => tag.id === id); // none for the Untagged shelf
    return top ? [place(top)] : [];
  });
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
  const above = tagNames(tagParents(tags).get(tag.id) ?? [], tags);
  return above.length > 0
    ? movesUnder(children, 'up under', above)
    : leftWithout(tag, children, tags);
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
  const moving = children.filter((child) => kept.kind === 'type' && !aboveKept.has(child.id));
  const gained = (parents.get(tag.id) ?? []).filter(
    (id) =>
      kept.kind === 'type' &&
      !parents.get(kept.id)?.includes(id) &&
      !withAncestors(id, parents).has(kept.id),
  );
  return [
    moving.length > 0 && movesUnder(moving, 'under', [kept.name]),
    leftWithout(
      tag,
      children.filter(
        (child) => !moving.includes(child) && (child.id !== kept.id || gained.length === 0),
      ),
      tags,
    ),
    gained.length > 0 && ` ${kept.name} is then also under ${listed(tagNames(gained, tags))}.`,
  ]
    .filter(Boolean)
    .join('');
}
