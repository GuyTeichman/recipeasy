import { type FormEvent, useId, useState } from 'react';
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
import { listed, plural } from '../text';
import {
  deleteEffect,
  mergeEffect,
  tagNames,
  tagOutline,
  type TagPlace,
  tagsUnder,
} from './tagOutline';
import { useWrite } from './useWrite';

const MAX_PARENTS = 3; // the server's cap (domain/tag_hierarchy.py)

/** What every row needs: all the tags, their use, and which place is open or was refused a change. */
interface TagTools {
  all: TagNodeOut[];
  uses: Map<string, TagUsageOut>;
  /** By place, not by tag, so a tag listed under several is opened only where it was tapped. */
  open: { path: string; mode: 'edit' | 'merge' } | null;
  refused: { path: string; message: string } | null;
  onOpen: (path: string, mode: 'edit' | 'merge' | null) => void;
  onError: (path: string, message: string) => void;
}

/** The recipe tags (#174): type tags as the outline of their hierarchy (#317), the others by kind. */
export function TagSection() {
  const tags = useListTags();
  const usage = useListTagUsage();
  const id = useId();
  const [find, setFind] = useState('');
  const [open, setOpen] = useState<TagTools['open']>(null);
  const [refused, setRefused] = useState<TagTools['refused']>(null);
  const all = tags.data ?? [];

  // A tag found is shown in its place: with every tag above it.
  const parents = tagParents(all);
  const found = new Set(
    matchTags(tagChoices(all), find).flatMap(({ tag }) => [...withAncestors(tag.id, parents)]),
  );
  const shown = all.filter((tag) => found.has(tag.id));

  const tools: TagTools = {
    all,
    uses: new Map((usage.data ?? []).map((use) => [use.tag_id, use])),
    open,
    refused,
    onOpen: (path, mode) => {
      setRefused(null);
      setOpen(mode === null ? null : { path, mode });
    },
    onError: (path, message) => setRefused(message === '' ? null : { path, message }),
  };

  return (
    <section aria-labelledby="tags-heading" className="settings-section">
      <h2 id="tags-heading">Recipe tags</h2>
      <p>
        A recipe with a type tag is also on the shelf of every tag above it. The top type tags are
        the shelves on the Recipes page.
      </p>
      <p className="muted">
        Edit a tag to choose what it sits under. New tags are added in the recipe editor. Diet and
        allergen tags are worked out from the ingredients, so they are not listed.
      </p>
      {tags.isPending ? (
        <p role="status">Loading tags…</p>
      ) : tags.isError ? (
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
              value={find}
              onChange={(event) => setFind(event.target.value)}
            />
          </div>
          {shown.length === 0 && <p role="status">No tag matches.</p>}
          {Object.values(TagInKind).map((kind) => {
            const places =
              kind === 'type'
                ? tagOutline(shown)
                : shown
                    .filter((tag) => tag.kind === kind)
                    .map((tag) => ({ tag, path: tag.id, alsoUnder: [], children: [] }));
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
  const { tag, path, alsoUnder } = place;
  const { all, open, refused } = tools;
  const write = useWrite();
  const use = tools.uses.get(tag.id);
  const mode = open?.path === path ? open.mode : null;
  const done = () => tools.onOpen(path, null);
  const onError = (message: string) => tools.onError(path, message);

  const remove = async () => {
    const users =
      use === undefined
        ? ''
        : use.recipes === 0 && use.variants === 0
          ? ' Nothing uses it.'
          : ` ${listed(usedBy(use))} use it; it comes off all of them.`;
    const question = `Delete the tag ${tag.name}?${users}${deleteEffect(tag, all)} This cannot be undone.`;
    if (!window.confirm(question)) return;
    onError(await write('delete the tag', () => deleteTag(tag.id)));
  };

  return (
    <>
      {mode === 'edit' ? (
        <TagEditor tag={tag} all={all} onDone={done} onError={onError} />
      ) : (
        <div className="manage-row">
          <span className="manage-name">{tag.name}</span>
          <span className="muted">{usageText(use, tagsUnder(tag.id, all).length > 0)}</span>
          {alsoUnder.length > 0 && <span className="muted">also under {listed(alsoUnder)}</span>}
          <span className="manage-actions">
            <button
              type="button"
              className="button-link small"
              aria-label={`Edit ${tag.name}`}
              onClick={() => tools.onOpen(path, 'edit')}
            >
              Edit
            </button>
            {all.length > 1 && (
              <button
                type="button"
                className="button-link small"
                aria-label={`Merge ${tag.name}`}
                onClick={() => tools.onOpen(path, 'merge')}
              >
                Merge…
              </button>
            )}
            <button
              type="button"
              className="button-link small"
              aria-label={`Delete ${tag.name}`}
              onClick={() => void remove()}
            >
              Delete
            </button>
          </span>
        </div>
      )}
      {mode === 'merge' && <TagMerge tag={tag} all={all} onDone={done} onError={onError} />}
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
  onDone,
  onError,
}: {
  tag: TagNodeOut;
  all: TagNodeOut[];
  onDone: () => void;
  onError: (message: string) => void;
}) {
  const write = useWrite();
  const id = useId();
  const links = tagParents(all);
  const [stored] = useState(() => links.get(tag.id) ?? []);
  const [name, setName] = useState(tag.name);
  const [kind, setKind] = useState(tag.kind);
  const [parents, setParents] = useState(stored);
  const [busy, setBusy] = useState(false);
  const children = tagsUnder(tag.id, all);

  // Neither itself nor a tag under it: placing it there would loop. Other rules are the server's.
  const choices = tagChoices(all).filter(
    ({ tag: other }) => other.kind === 'type' && !withAncestors(other.id, links).has(tag.id),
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
    onError(message);
    if (message === '') onDone();
  };

  return (
    <form className="manage-edit" onSubmit={(event) => void save(event)}>
      <div className="field-row">
        <div className="field">
          <label htmlFor={`${id}-name`}>Name</label>
          <input
            id={`${id}-name`}
            value={name}
            required
            onChange={(event) => setName(event.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor={`${id}-kind`}>Kind</label>
          <select
            id={`${id}-kind`}
            value={kind}
            onChange={(event) => setKind(event.target.value as TagInKind)}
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
                setParents(boxes.with(index, event.target.value).filter((value) => value !== ''))
              }
            >
              <option value="">{index === 0 ? 'None' : parent ? 'Remove' : 'Add another…'}</option>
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
              parents.length > 0 &&
                `set “Sits under” to None (now ${listed(tagNames(parents, all))})`,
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
  onError,
}: {
  tag: TagNodeOut;
  all: TagNodeOut[];
  onDone: () => void;
  onError: (message: string) => void;
}) {
  const write = useWrite();
  const id = useId();
  const others = all.filter((other) => other.id !== tag.id);
  const [into, setInto] = useState(others[0]?.id ?? '');
  const [busy, setBusy] = useState(false);

  const merge = async () => {
    const kept = others.find((other) => other.id === into);
    if (kept === undefined) return;
    const question =
      `Merge ${tag.name} into ${kept.name}? Every recipe and variant tagged ${tag.name} is ` +
      `tagged ${kept.name} instead, and ${tag.name} is removed.${mergeEffect(tag, kept, all)} ` +
      'This cannot be undone.';
    if (!window.confirm(question)) return;
    setBusy(true);
    const message = await write('merge the tags', () => mergeTag(tag.id, { into }));
    setBusy(false);
    onError(message);
    if (message === '') onDone();
  };

  return (
    <div className="manage-edit" role="group" aria-label={`Merge ${tag.name}`}>
      <div className="field">
        <label htmlFor={`${id}-into`}>Merge into</label>
        <select id={`${id}-into`} value={into} onChange={(event) => setInto(event.target.value)}>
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
