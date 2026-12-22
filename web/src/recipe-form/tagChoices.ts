import { TagInKind, type TagNodeOut } from '../api/generated/recipeasy.schemas';
import { type TagParents, tagParents, withAncestors } from '../matrix/matrix';
import { shelfOrder, topTags } from '../shelves/shelves';
import type { RecipeDraft } from './draft';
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

/** Where a tag sits: "under Frostings, Meringues", the top tags above it; '' for a top or flat tag. */
export function placeUnder(id: string, tops: readonly TagNodeOut[], parents: TagParents): string {
  const above = withAncestors(id, parents);
  const names = tops.filter((top) => top.id !== id && above.has(top.id)).map((top) => top.name);
  return names.length > 0 ? `under ${names.join(', ')}` : '';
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
  return [...listed].map((tag) => ({
    tag,
    place: placeUnder(tag.id, tops, parents) || TAG_KIND_LABELS[tag.kind],
  }));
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

/**
 * What Enter takes from the suggestions: the tag typed in full, else the only one holding the typed
 * text. None that is shorter than it: "Ganaches" is never cut back to "Ganache".
 */
export function completion(choices: readonly TagChoice[], typed: string): TagNodeOut | undefined {
  const exact = choices.find((choice) => nameKey(choice.tag.name) === nameKey(typed));
  if (exact) return exact.tag;
  const key = recipeNameKey(typed);
  const only = choices.length === 1 ? choices[0]?.tag : undefined;
  return only && key !== '' && recipeNameKey(only.name).includes(key) ? only : undefined;
}

/** The tag the server would take this name for (names compared by name key), if there is one. */
export function findTag(tags: readonly TagNodeOut[], name: string): TagNodeOut | undefined {
  const key = nameKey(name);
  return tags.find((tag) => nameKey(tag.name) === key);
}

/**
 * The draft as it is saved: a name an existing tag has goes with that tag's kind, as the form shows
 * it. A name typed before the list loaded, or read by an import, may be drafted with another.
 */
export function withTagKinds(draft: RecipeDraft, tags: readonly TagNodeOut[]): RecipeDraft {
  return {
    ...draft,
    tags: draft.tags.map((tag) => ({ ...tag, kind: findTag(tags, tag.name)?.kind ?? tag.kind })),
  };
}
