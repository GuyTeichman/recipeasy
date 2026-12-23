import { type FormEvent, useEffect, useId, useRef, useState } from 'react';
import {
  deleteTag,
  mergeTag,
  updateTag,
  useListTagUsage,
  useListTags,
} from '../api/generated/recipeasy';
import { TagInKind, type TagNodeOut, type TagUsageOut } from '../api/generated/recipeasy.schemas';
import { tagParents, withAncestors } from '../matrix/matrix';
import { matchTags, TAG_KIND_LABELS, tagChoices } from '../recipe-form/tagChoices';
import { isolated, listed, plural } from '../text';
import {
  deleteEffect,
  keepParentEdits,
  mergeEffect,
  tagNames,
  tagOutline,
  type TagPlace,
  tagsUnder,
} from './tagOutline';
import { useWrite } from './useWrite';

const MAX_PARENTS = 3; // the server's cap (domain/tag_hierarchy.py)

/** One place in the lists. If it goes (a parent deleted), the tag's first other place stands for it. */
interface Spot {
  tagId: string;
  path: string;
}

/** An edit under way: kept out of the row, which a change of the hierarchy may move. */
interface TagEdit {
  name: string;
  kind: TagInKind;
  /** The parents picked, and the stored ones they were picked over. */
  parents: readonly string[];
  over: readonly string[];
}

type Open = Spot & { mode: 'edit' | 'merge'; edit: TagEdit };

/** What every row needs: all the tags, their use, and which place is open or was refused a change. */
interface TagTools {
  all: TagNodeOut[];
  uses: Map<string, TagUsageOut>;
  /** By place, not by tag, so a tag listed under several is opened only where it was tapped. */
  open: Open | null;
  refused: (Spot & { message: string }) | null;
  onOpen: (open: Open) => void;
  onEdit: (edit: TagEdit) => void;
  /** Close this tag's panel, if it is still the open one, and focus `next`'s Edit button (its own). */
  onDone: (spot: Spot, next?: Spot) => void;
  onError: (spot: Spot, message: string) => void;
  /** Where focus goes when this tag is deleted: the next tag listed (where it moves to), or the one before. */
  neighbour: (spot: Spot) => Spot | null;
  onDeleted: (spot: Spot, next: Spot | null) => void;
}

/** Every place in a list, the nested ones included. */
const flat = (places: TagPlace[]): TagPlace[] =>
  places.flatMap((place) => [place, ...flat(place.children)]);

/** The recipe tags (#174): type tags as the outline of their hierarchy (#317), the others by kind. */
export function TagSection() {
  const tags = useListTags();
  const usage = useListTagUsage();
  const id = useId();
  const [find, setFind] = useState('');
  const [open, setOpen] = useState<TagTools['open']>(null);
  const [refused, setRefused] = useState<TagTools['refused']>(null);
  const [focus, setFocus] = useState<{ spot: Spot | null; closed: boolean } | null>(null);
  const section = useRef<HTMLElement>(null);
  const all = tags.data ?? [];

  // A tag found is shown in its place: with every tag above it.
  const parents = tagParents(all);
  const found = new Set(
    matchTags(tagChoices(all), find).flatMap(({ tag }) => [...withAncestors(tag.id, parents)]),
  );
  // The tag being changed stays in sight, or its edit would be lost.
  if (open) for (const id of withAncestors(open.tagId, parents)) found.add(id);
  const shown = all.filter((tag) => found.has(tag.id));

  const groups = Object.values(TagInKind).map((kind) => ({
    kind,
    places:
      kind === 'type'
        ? tagOutline(shown)
        : shown
            .filter((tag) => tag.kind === kind)
            .map((tag) => ({ tag, path: tag.id, alsoUnder: [], where: '', children: [] })),
  }));
  const listedPlaces = flat(groups.flatMap((group) => group.places));
  const placed = <T extends Spot>(spot: T | null): T | null => {
    if (spot === null || listedPlaces.some((place) => place.path === spot.path)) return spot;
    const other = listedPlaces.find((place) => place.tag.id === spot.tagId);
    return other ? { ...spot, path: other.path } : spot;
  };

  const focusPath = placed(focus?.spot ?? null)?.path;
  useEffect(() => {
    // Only a lost focus is put back: the cook may have moved on, or opened another tag, while a save ran.
    if (focus === null || document.activeElement !== document.body) return;
    if (focus.closed && open !== null) return;
    const buttons = [...(section.current?.querySelectorAll<HTMLElement>('[data-edit]') ?? [])];
    const button = buttons.find((candidate) => candidate.dataset.edit === focusPath);
    (button ?? section.current?.querySelector<HTMLElement>('input[type="search"]'))?.focus();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once per request, not as places move
  }, [focus]);

  // After a timeout: the lists just read again are drawn by then, so the button found stays.
  const focusSpot = (spot: Spot | null, closed: boolean) =>
    void setTimeout(() => setFocus({ spot, closed }));

  const tools: TagTools = {
    all,
    uses: new Map((usage.data ?? []).map((use) => [use.tag_id, use])),
    open: placed(open),
    refused: placed(refused),
    onOpen: (next) => {
      setRefused(null);
      setOpen(next);
    },
    onEdit: (edit) => setOpen((current) => current && { ...current, edit }),
    onDone: (spot, next = spot) => {
      setRefused((current) => (current?.tagId === spot.tagId ? null : current));
      setOpen((current) => (current?.tagId === spot.tagId ? null : current));
      focusSpot(next, true);
    },
    onError: (spot, message) => setRefused({ ...spot, message }),
    neighbour: ({ tagId, path }) => {
      const at = listedPlaces.findIndex((place) => place.path === path);
      const next =
        listedPlaces.slice(at).find((place) => place.tag.id !== tagId) ??
        listedPlaces.slice(0, at).findLast((place) => place.tag.id !== tagId);
      if (next === undefined) return null;
      const left = next.path.split('/').filter((id) => id !== tagId);
      return { tagId: next.tag.id, path: left.join('/') };
    },
    onDeleted: (spot, next) => {
      setOpen((current) => (current?.tagId === spot.tagId ? null : current));
      focusSpot(next, false);
    },
  };

  return (
    <section ref={section} aria-labelledby="tags-heading" className="settings-section">
      <h2 id="tags-heading">Recipe tags</h2>
      <p>
        A recipe with a type tag is also on the shelf of every tag above it. The top type tags are
        the shelves on the Recipes page.
      </p>
      <p className="muted">
        Edit a tag to choose what it sits under. New tags are added in the recipe editor. Diet and
        allergen tags are worked out from the ingredients, so they are not listed.
      </p>
      {tags.data !== undefined && tags.isError && (
        <p role="alert" className="inline-error">
          Could not reload the tags: showing them as last loaded.
        </p>
      )}
      {tags.isPending ? (
        <p role="status">Loading tags…</p>
      ) : tags.data === undefined ? (
        <p role="alert" className="error">
          Could not load the tags. Check that the server is running, then reload.
        </p>
      ) : all.length === 0 ? (
        <p className="muted">No tags yet.</p>
      ) : (
        <>
          <div className="manage-edit tag-find">
            <label htmlFor={`${id}-find`}>Find a tag</label>
            <input
              id={`${id}-find`}
              type="search"
              dir="auto"
              value={find}
              onChange={(event) => setFind(event.target.value)}
            />
          </div>
          {shown.length === 0 && <p role="status">No tag matches.</p>}
          {groups.map(({ kind, places }) => {
            const label = `${TAG_KIND_LABELS[kind]} tags`;
            return (
              places.length > 0 && (
                <div key={kind}>
                  <h3>{label}</h3>
                  <TagList places={places} label={label} tools={tools} />
                </div>
              )
            );
          })}
        </>
      )}
    </section>
  );
}

function TagList({ places, label, tools }: { places: TagPlace[]; label: string; tools: TagTools }) {
  return (
    <ul className="manage-list" aria-label={label}>
      {places.map((place) => (
        <li key={place.path} aria-label={place.tag.name}>
          <TagRow place={place} tools={tools} />
          {place.children.length > 0 && (
            <TagList places={place.children} label={`Under ${place.tag.name}`} tools={tools} />
          )}
        </li>
      ))}
    </ul>
  );
}

/** "3 recipes, 1 variant", "Not used", or nothing while the counts load. */
function usageText(use: TagUsageOut | undefined, hasChildren: boolean): string {
  if (use === undefined) return '';
  // Recipes under it may well carry a tag below it.
  if (use.recipes === 0 && use.variants === 0) return hasChildren ? 'Not used itself' : 'Not used';
  return usedBy(use).join(', ');
}

const usedBy = (use: TagUsageOut): string[] => [
  ...(use.recipes > 0 ? [plural(use.recipes, 'recipe')] : []),
  ...(use.variants > 0 ? [plural(use.variants, 'variant')] : []),
];

function TagRow({ place, tools }: { place: TagPlace; tools: TagTools }) {
  const { tag, path, alsoUnder, where } = place;
  const { all, open, refused } = tools;
  const write = useWrite();
  const use = tools.uses.get(tag.id);
  const spot = { tagId: tag.id, path };
  const mode = open?.path === path ? open.mode : null;
  const onError = (message: string) => tools.onError(spot, message);
  const start = (mode: 'edit' | 'merge') => {
    const over = tagParents(all).get(tag.id) ?? [];
    tools.onOpen({ ...spot, mode, edit: { name: tag.name, kind: tag.kind, parents: over, over } });
  };

  const remove = async () => {
    const users =
      use === undefined
        ? ''
        : use.recipes === 0 && use.variants === 0
          ? ' Nothing uses it.'
          : use.recipes + use.variants === 1
            ? ` ${listed(usedBy(use))} uses it; it comes off that one.`
            : ` ${listed(usedBy(use))} use it; it comes off all of them.`;
    const question = `Delete the tag ${tag.name}?${users}${deleteEffect(tag, all)} This cannot be undone.`;
    if (!window.confirm(question)) return;
    const next = tools.neighbour(spot);
    const message = await write('delete the tag', () => deleteTag(tag.id));
    if (message === '') tools.onDeleted(spot, next);
    else onError(message);
  };

  return (
    <>
      {mode === 'edit' ? (
        <TagEditor
          tag={tag}
          all={all}
          edit={open!.edit}
          onEdit={tools.onEdit}
          onDone={() => tools.onDone(spot)}
          onError={onError}
        />
      ) : (
        <div className="manage-row">
          <span className="manage-name" dir="auto">
            {tag.name}
          </span>
          <span className="muted">{usageText(use, tagsUnder(tag.id, all).length > 0)}</span>
          {alsoUnder.length > 0 && (
            <span className="muted">also under {listed(alsoUnder.map(isolated))}</span>
          )}
          <span className="manage-actions">
            <button
              type="button"
              className="button-link small"
              aria-label={`Edit ${tag.name}${where}`}
              data-edit={path}
              onClick={() => start('edit')}
            >
              Edit
            </button>
            {all.length > 1 && (
              <button
                type="button"
                className="button-link small"
                aria-label={`Merge ${tag.name}${where}`}
                onClick={() => start('merge')}
              >
                Merge…
              </button>
            )}
            <button
              type="button"
              className="button-link small"
              aria-label={`Delete ${tag.name}${where}`}
              onClick={() => void remove()}
            >
              Delete
            </button>
          </span>
        </div>
      )}
      {mode === 'merge' && (
        <TagMerge
          tag={tag}
          all={all}
          onDone={() => tools.onDone(spot)}
          onMerged={(into) => tools.onDone(spot, { tagId: into, path: '' })}
          onError={onError}
        />
      )}
      {refused?.path === path && (
        <p role="alert" className="inline-error">
          {refused.message}
        </p>
      )}
    </>
  );
}

function TagEditor({
  tag,
  all,
  edit,
  onEdit,
  onDone,
  onError,
}: {
  tag: TagNodeOut;
  all: TagNodeOut[];
  edit: TagEdit;
  onEdit: (edit: TagEdit) => void;
  onDone: () => void;
  onError: (message: string) => void;
}) {
  const write = useWrite();
  const id = useId();
  const links = tagParents(all);
  const stored = links.get(tag.id) ?? [];
  const { name, kind } = edit;
  const [busy, setBusy] = useState(false);
  const children = tagsUnder(tag.id, all);

  // Neither itself nor a tag under it: placing it there would loop. Other rules are the server's.
  const choices = tagChoices(all).filter(
    ({ tag: other }) => other.kind === 'type' && !withAncestors(other.id, links).has(tag.id),
  );
  const parents = keepParentEdits(
    edit.over,
    edit.parents,
    stored,
    new Set(choices.map((choice) => choice.tag.id)),
  );
  // One box per parent, and an empty one to add another.
  const boxes = parents.length < MAX_PARENTS ? [...parents, ''] : parents;

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    const moved = parents.join() !== stored.join();
    const message = await write('save', () =>
      updateTag(tag.id, { name: name.trim(), kind, ...(moved && { parents: [...parents] }) }),
    );
    setBusy(false);
    if (message === '') onDone();
    else onError(message);
  };

  return (
    <form className="manage-edit" onSubmit={(event) => void save(event)}>
      <div className="field-row">
        <div className="field">
          <label htmlFor={`${id}-name`}>Name</label>
          <input
            id={`${id}-name`}
            dir="auto"
            value={name}
            required
            onChange={(event) => onEdit({ ...edit, name: event.target.value })}
          />
        </div>
        <div className="field">
          <label htmlFor={`${id}-kind`}>Kind</label>
          <select
            id={`${id}-kind`}
            value={kind}
            onChange={(event) => onEdit({ ...edit, kind: event.target.value as TagInKind })}
          >
            {Object.values(TagInKind).map((value) => (
              <option key={value} value={value}>
                {TAG_KIND_LABELS[value]}
              </option>
            ))}
          </select>
        </div>
      </div>
      {kind === 'type' ? (
        <fieldset className="tag-parents">
          <legend>Sits under</legend>
          {boxes.map((parent, index) => (
            <select
              key={index}
              aria-label={`Sits under, tag ${index + 1} of up to ${MAX_PARENTS}`}
              value={parent}
              onChange={(event) =>
                onEdit({
                  ...edit,
                  parents: boxes.with(index, event.target.value).filter((value) => value !== ''),
                  over: stored,
                })
              }
            >
              <option value="">
                {parents.length > 1 && parent ? 'Remove' : index === 0 ? 'None' : 'Add another…'}
              </option>
              {choices
                .filter(({ tag: { id } }) => id === parent || !parents.includes(id))
                .map(({ tag: other, place }) => (
                  <option key={other.id} value={other.id}>
                    {links.get(other.id)?.length ? `${other.name} (${place})` : other.name}
                  </option>
                ))}
            </select>
          ))}
          {parents.length === 0 && (
            <p className="field-hint">Under no other tag, it is a shelf of its own.</p>
          )}
        </fieldset>
      ) : (
        (parents.length > 0 || children.length > 0) && (
          <p className="field-hint">
            Only type tags sit under one another. To change the kind, first go back to Type and{' '}
            {[
              parents.length === 1 &&
                `set “Sits under” to None (now ${listed(tagNames(parents, all))})`,
              parents.length > 1 &&
                `remove every tag it sits under (${listed(tagNames(parents, all))})`,
              children.length > 0 &&
                `move the ${plural(children.length, 'tag')} under this one elsewhere`,
            ]
              .filter(Boolean)
              .join(' and ')}
            .
          </p>
        )
      )}
      <div className="manage-actions">
        <button type="submit" className="button-link small primary" disabled={busy}>
          Save
        </button>
        <button type="button" className="button-link small" onClick={onDone}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function TagMerge({
  tag,
  all,
  onDone,
  onMerged,
  onError,
}: {
  tag: TagNodeOut;
  all: TagNodeOut[];
  onDone: () => void;
  onMerged: (into: string) => void;
  onError: (message: string) => void;
}) {
  const write = useWrite();
  const id = useId();
  const others = all.filter((other) => other.id !== tag.id);
  const [into, setInto] = useState('');
  const kept = others.find((other) => other.id === into) ?? others[0];
  const [busy, setBusy] = useState(false);

  const merge = async () => {
    if (kept === undefined) return;
    const question =
      `Merge ${tag.name} into ${kept.name}? Every recipe and variant tagged ${tag.name} is ` +
      `tagged ${kept.name} instead, and ${tag.name} is removed.${mergeEffect(tag, kept, all)} ` +
      'This cannot be undone.';
    if (!window.confirm(question)) return;
    setBusy(true);
    const message = await write('merge the tags', () => mergeTag(tag.id, { into: kept.id }));
    setBusy(false);
    if (message === '') onMerged(kept.id);
    else onError(message);
  };

  return (
    <div className="manage-edit" role="group" aria-label={`Merge ${tag.name}`}>
      <div className="field">
        <label htmlFor={`${id}-into`}>Merge into</label>
        <select
          id={`${id}-into`}
          value={kept?.id}
          onChange={(event) => setInto(event.target.value)}
        >
          {others.map((other) => (
            <option key={other.id} value={other.id}>
              {other.name}
            </option>
          ))}
        </select>
      </div>
      <div className="manage-actions">
        <button
          type="button"
          className="button-link small primary"
          disabled={busy}
          onClick={() => void merge()}
        >
          Merge
        </button>
        <button type="button" className="button-link small" onClick={onDone}>
          Cancel
        </button>
      </div>
    </div>
  );
}
