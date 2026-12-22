import { TagInKind, type TagNodeOut } from '../api/generated/recipeasy.schemas';
import { tagParents, withAncestors } from '../matrix/matrix';
import { shelfOrder, topTags } from '../shelves/shelves';
import { nameKey, recipeNameKey } from './names';

// What the recipe form's tag box suggests (#316). Pure, so order and matching are tested without rendering.

export const TAG_KIND_LABELS: Record<TagInKind, string> = {
  type: 'Type',
  cuisine: 'Cuisine',
  occasion: 'Occasion',
  other: 'Other',
};

/** An existing tag, and where it sits: "under Frostings, Meringues" (its top tags), or its kind. */
export interface TagChoice {
  tag: TagNodeOut;
  place: string;
}

/**
 * Every tag, in the order an empty box lists them: type tags down the hierarchy, top tags in the
 * shelves' default order (a tag under several is listed once, at the first), then the others by kind.
 */
export function tagChoices(tags: readonly TagNodeOut[]): TagChoice[] {
  const parents = tagParents(tags);
  const byId = new Map(tags.map((tag) => [tag.id, tag]));
  const listed = new Set<TagNodeOut>();
  const list = (tag: TagNodeOut) => {
    if (listed.has(tag)) return;
    listed.add(tag);
    for (const child of tags) if (parents.get(child.id)?.includes(tag.id)) list(child);
  };
  for (const id of shelfOrder(tags, { order: [] })) {
    const top = byId.get(id);
    if (top) list(top);
  }
  for (const kind of Object.values(TagInKind)) {
    for (const tag of tags) if (tag.kind === kind) list(tag);
  }

  const tops = topTags(tags);
  return [...listed].map((tag) => {
    const above = withAncestors(tag.id, parents);
    const under = tops.filter((top) => top !== tag && above.has(top.id)).map((top) => top.name);
    return {
      tag,
      place: under.length > 0 ? `under ${under.join(', ')}` : TAG_KIND_LABELS[tag.kind],
    };
  });
}

/**
 * The choices matching what is typed, whatever its case, accents and punctuation: those with a word
 * starting with it, those holding it inside a word, then those it starts with, so "Ganache" stays
 * in sight when "Ganaches" is typed. All of them for an empty box.
 */
export function matchTags(choices: readonly TagChoice[], query: string): TagChoice[] {
  const typed = recipeNameKey(query);
  if (typed === '') return [...choices];
  const tiers: [TagChoice[], TagChoice[], TagChoice[]] = [[], [], []];
  for (const choice of choices) {
    const name = recipeNameKey(choice.tag.name);
    if (` ${name}`.includes(` ${typed}`)) tiers[0].push(choice);
    else if (name.includes(typed)) tiers[1].push(choice);
    else if (name !== '' && typed.startsWith(name)) tiers[2].push(choice);
  }
  return tiers.flat();
}

/** The tag the server would take this name for (names compared by name key), if there is one. */
export function findTag(tags: readonly TagNodeOut[], name: string): TagNodeOut | undefined {
  const key = nameKey(name);
  return tags.find((tag) => nameKey(tag.name) === key);
}
