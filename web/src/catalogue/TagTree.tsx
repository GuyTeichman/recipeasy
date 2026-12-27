import { useId, useState } from 'react';
import { LoadError } from '../api/LoadError';
import { useListRecipes, useListTags, useListTagUsage } from '../api/generated/recipeasy';
import { TagInKind, type TagNodeOut } from '../api/generated/recipeasy.schemas';
import { tagParents, withAncestors } from '../matrix/matrix';
import { EditLink } from '../offline/OfflineParts';
import { matchTags, TAG_KIND_LABELS, tagChoices } from '../recipe-form/tagChoices';
import { isolated, listed, plural } from '../text';
import { OutlineList } from './Outline';
import { type OutlineNode, openState, tagAddress, wayTo } from './outlineModel';
import {
  keepPlaces,
  recipesUnder,
  tagOutline,
  type TagPlace,
  tagsInside,
  usedTags,
} from './tagOutline';

const NO_TAGS: TagNodeOut[] = [];

/** "3 recipes · 2 inside", "none": the recipes under a tag (once the list is read) and the tags inside it. */
function tagCounts(recipes: number | undefined, inside: number): string {
  return [
    recipes === undefined ? '' : recipes === 0 ? 'none' : plural(recipes, 'recipe'),
    inside > 0 ? `${inside} inside` : '',
  ]
    .filter(Boolean)
    .join(' · ');
}

/**
 * The recipe tags as a folded outline (#499, option A of its mock-ups): type tags nested, the
 * others in a flat list per kind. "Find a tag" keeps the matches and opens the way to them; the kind
 * buttons and "Hide unused" narrow it. A row opens the tag's own page.
 */
export function TagTree({ current }: { current: string | null }) {
  const tags = useListTags();
  const usage = useListTagUsage();
  const recipes = useListRecipes();
  const id = useId();
  const [find, setFind] = useState('');
  const [kinds, setKinds] = useState<TagInKind[]>([]);
  const [hideUnused, setHideUnused] = useState(false);
  const [opened, setOpened] = useState<ReadonlyMap<string, boolean>>(new Map());
  const all = Array.isArray(tags.data) ? tags.data : NO_TAGS;
  const searching = find.trim() !== '';

  let keep = new Set(
    all.filter((tag) => kinds.length === 0 || kinds.includes(tag.kind)).map((tag) => tag.id),
  );
  if (hideUnused && usage.data !== undefined) {
    const used = usedTags(all, usage.data);
    keep = new Set([...keep].filter((tagId) => used.has(tagId)));
  }
  if (searching) {
    // A tag found is shown in its place: with every tag above it.
    const parents = tagParents(all);
    const found = new Set(
      matchTags(tagChoices(all), find)
        .filter(({ tag }) => keep.has(tag.id))
        .flatMap(({ tag }) => [...withAncestors(tag.id, parents)]),
    );
    keep = new Set([...keep].filter((tagId) => found.has(tagId)));
  }

  const counts = recipes.data === undefined ? undefined : recipesUnder(recipes.data, all);
  const node = (place: TagPlace): OutlineNode => ({
    key: place.path,
    id: place.tag.id,
    name: place.tag.name,
    href: tagAddress(place.tag.id),
    counts: tagCounts(
      counts === undefined ? undefined : (counts.get(place.tag.id) ?? 0),
      tagsInside(place.tag.id, all).size,
    ),
    note: place.alsoUnder.length > 0 ? `also under ${listed(place.alsoUnder.map(isolated))}` : '',
    children: place.children.map(node),
  });
  const groups = Object.values(TagInKind)
    .map((kind) => ({
      kind,
      nodes: (kind === 'type'
        ? keepPlaces(tagOutline(all), keep)
        : all
            .filter((tag) => tag.kind === kind && keep.has(tag.id))
            .map((tag) => ({ tag, path: tag.id, alsoUnder: [], where: '', children: [] }))
      ).map(node),
    }))
    .filter((group) => group.nodes.length > 0);
  const way = wayTo(
    groups.flatMap((group) => group.nodes),
    current,
  );
  const isOpen = openState(opened, (row) => searching || way.has(row.key));

  const toggleKind = (kind: TagInKind) =>
    setKinds((chosen) =>
      chosen.includes(kind) ? chosen.filter((other) => other !== kind) : [...chosen, kind],
    );

  return (
    <section className="catalogue-outline" aria-label="All recipe tags">
      {tags.data !== undefined && tags.isError && (
        <p role="alert" className="inline-error">
          Could not reload the tags: showing them as last loaded.
        </p>
      )}
      {tags.isPending ? (
        <p role="status">Loading tags…</p>
      ) : tags.data === undefined ? (
        <LoadError what="the tags" />
      ) : all.length === 0 ? (
        <p className="muted">No tags yet. Tags are added in the recipe editor.</p>
      ) : (
        <>
          <div className="manage-edit outline-find">
            <label htmlFor={`${id}-find`}>Find a tag</label>
            <input
              id={`${id}-find`}
              type="search"
              dir="auto"
              value={find}
              onChange={(event) => {
                setFind(event.target.value);
                // A new search opens the way to its own matches.
                setOpened(new Map());
              }}
            />
          </div>
          <div className="outline-filters">
            <div role="group" aria-label="Kinds shown" className="outline-chips">
              {Object.values(TagInKind).map((kind) => (
                <button
                  key={kind}
                  type="button"
                  className="outline-chip"
                  aria-pressed={kinds.includes(kind)}
                  onClick={() => toggleKind(kind)}
                >
                  {TAG_KIND_LABELS[kind]}
                </button>
              ))}
            </div>
            <button
              type="button"
              className="outline-chip"
              aria-pressed={hideUnused}
              onClick={() => setHideUnused((hide) => !hide)}
            >
              Hide unused
            </button>
          </div>
          {groups.length === 0 && (
            <p role="status">{searching ? 'No tag matches.' : 'No tags to show.'}</p>
          )}
          {groups.map(({ kind, nodes }) => {
            const label = `${TAG_KIND_LABELS[kind]} tags`;
            return (
              <div key={kind}>
                <h3>{label}</h3>
                <OutlineList
                  nodes={nodes}
                  label={label}
                  current={current}
                  isOpen={isOpen}
                  onToggle={(row) => setOpened((now) => new Map(now).set(row.key, !isOpen(row)))}
                  insideLabel={(name) => `Tags inside ${name}`}
                />
              </div>
            );
          })}
          <p className="muted small">
            A recipe with a type tag is also on the shelf of every tag above it; the top type tags
            are the shelves on the Recipes page. Diet and allergen tags are worked out from the
            ingredients, so they are not listed.
          </p>
          <p className="small">
            Recipes with no type tag are on the Untagged shelf.{' '}
            <EditLink to="/suggest-tags">Suggest type tags for them</EditLink>
          </p>
        </>
      )}
    </section>
  );
}
