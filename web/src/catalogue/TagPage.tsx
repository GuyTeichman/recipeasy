import { useQueryClient } from '@tanstack/react-query';
import { type FormEvent, type ReactNode, useId, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { describeError } from '../api/errors';
import { LoadError } from '../api/LoadError';
import {
  deleteTag,
  ensureTag,
  listTags,
  mergeTag,
  updateTag,
  useListRecipes,
  useListTags,
  useListTagUsage,
} from '../api/generated/recipeasy';
import {
  type RecipeSummaryOut,
  TagInKind,
  type TagNodeOut,
  type TagUsageOut,
} from '../api/generated/recipeasy.schemas';
import { tagParents, withAncestors } from '../matrix/matrix';
import type { ComboOption } from '../search/combo';
import { Combobox } from '../search/Combobox';
import { findTag, TAG_KIND_LABELS, tagChoices } from '../recipe-form/tagChoices';
import { isolated, listed, plural } from '../text';
import { DetailFrame } from './Outline';
import { TAGS_HOME, tagAddress, tagCounts } from './outlineModel';
import {
  deleteEffect,
  firstPath,
  keepParentEdits,
  mergeEffect,
  recipesUnder,
  tagLevel,
  tagNames,
  tagsInside,
  tagsUnder,
} from './tagOutline';
import { lowered, useWrite } from './useWrite';

const MAX_PARENTS = 3; // the server's cap (domain/tag_hierarchy.py)
const MAX_LEVELS = 4; // likewise: tags along a path from a top tag down

const NO_TAGS: TagNodeOut[] = [];

/** "3 recipes, 1 variant", "Not used", or nothing while the counts load. */
function usageText(use: TagUsageOut | undefined, hasChildren: boolean): string {
  if (use === undefined) return '';
  // Recipes under it may well carry a tag below it.
  if (use.recipes === 0 && use.variants === 0)
    return hasChildren ? 'No recipes of its own' : 'Not used';
  return usedBy(use).join(', ');
}

const usedBy = (use: TagUsageOut): string[] => [
  ...(use.recipes > 0 ? [plural(use.recipes, 'recipe')] : []),
  ...(use.variants > 0 ? [plural(use.variants, 'variant')] : []),
];

/**
 * /categories-and-tags/tags/:tagId (#499, option B's tag page): where a tag sits, how many recipes
 * use it, its actions (rename, change kind, move, merge, delete, with the rules and questions the
 * list had before), the tags inside it and the recipes tagged with it.
 */
export function TagPage() {
  const { tagId = '' } = useParams();
  const tags = useListTags();
  const all = Array.isArray(tags.data) ? tags.data : NO_TAGS;
  const tag = all.find((candidate) => candidate.id === tagId);

  if (tags.isPending) return <p role="status">Loading the tag…</p>;
  if (tags.data === undefined) return <LoadError what="the tags" />;
  if (tag === undefined) {
    return (
      <section className="catalogue-detail-page" aria-labelledby="no-such-tag">
        <h2 id="no-such-tag">No such tag</h2>
        <p>
          It may have been merged into another or deleted.{' '}
          <Link to={TAGS_HOME}>All recipe tags</Link>
        </p>
      </section>
    );
  }
  // Its own state per tag: a form left open on one is not carried to the next.
  return <TagDetail key={tag.id} tag={tag} all={all} />;
}

type Mode = 'rename' | 'kind' | 'move' | 'merge' | 'add';

function TagDetail({ tag, all }: { tag: TagNodeOut; all: TagNodeOut[] }) {
  const usage = useListTagUsage();
  const recipes = useListRecipes();
  const write = useWrite();
  const navigate = useNavigate();
  const [mode, setMode] = useState<Mode | null>(null);
  const [error, setError] = useState('');
  const buttons = useRef(new Map<Mode, HTMLButtonElement | null>());
  const use = usage.data?.find((entry) => entry.tag_id === tag.id);
  const links = tagParents(all);
  const parents = links.get(tag.id) ?? [];
  const children = tagsUnder(tag.id, all);
  const inside = tagsInside(tag.id, all);
  const way = firstPath(tag.id, all);
  const counts = recipes.data === undefined ? undefined : recipesUnder(recipes.data, all);
  const others = tagNames(
    parents.filter((id) => id !== way.at(-1)),
    all,
  );

  const open = (next: Mode) => {
    setError('');
    setMode((now) => (now === next ? null : next));
  };
  /** Close the form, focusing the button that opened it once the page is drawn again. */
  const done = (from: Mode) => {
    setMode(null);
    setError('');
    setTimeout(() => buttons.current.get(from)?.focus());
  };
  const button = (which: Mode, label: string) => (
    <button
      type="button"
      className="button-link small"
      aria-expanded={mode === which}
      ref={(element) => void buttons.current.set(which, element)}
      onClick={() => open(which)}
    >
      {label}
    </button>
  );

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
    const above = way.at(-1);
    const message = await write('delete the tag', () => deleteTag(tag.id));
    if (message !== '') return setError(message);
    // To the tag it sat under, where the tags inside it now are; or back to the outline.
    void navigate(above === undefined ? TAGS_HOME : tagAddress(above), { replace: true });
  };

  const meta = [
    `${TAG_KIND_LABELS[tag.kind]} tag`,
    usageText(use, children.length > 0),
    inside.size > 0 && counts !== undefined
      ? `${plural(counts.get(tag.id) ?? 0, 'recipe')} counting the tags inside`
      : '',
  ].filter(Boolean);

  return (
    <DetailFrame
      crumbs={[
        { to: TAGS_HOME, label: 'Recipe tags' },
        ...way.map((id) => ({
          to: tagAddress(id),
          label: all.find((other) => other.id === id)?.name ?? '',
        })),
      ]}
      name={tag.name}
    >
      <p className="muted">{meta.join(' · ')}</p>
      {others.length > 0 && <p className="muted">Also under {listed(others.map(isolated))}</p>}
      <div className="detail-actions">
        {button('rename', 'Rename')}
        {button('kind', 'Change kind')}
        {tag.kind === 'type' && button('move', 'Move…')}
        {all.length > 1 && button('merge', 'Merge…')}
        <button type="button" className="button-link small" onClick={() => void remove()}>
          Delete
        </button>
      </div>
      {mode === 'rename' && (
        <RenameForm tag={tag} onDone={() => done('rename')} onError={setError} />
      )}
      {mode === 'kind' && (
        <KindForm tag={tag} all={all} onDone={() => done('kind')} onError={setError} />
      )}
      {mode === 'move' && (
        <MoveForm tag={tag} all={all} onDone={() => done('move')} onError={setError} />
      )}
      {mode === 'merge' && (
        <MergeForm
          tag={tag}
          all={all}
          onDone={() => done('merge')}
          onMerged={(into) => void navigate(tagAddress(into), { replace: true })}
          onError={setError}
        />
      )}
      {error !== '' && mode !== 'add' && (
        <p role="alert" className="notice notice-error">
          {error}
        </p>
      )}

      {tag.kind === 'type' && (
        <section aria-labelledby="tag-inside-heading">
          <h3 id="tag-inside-heading">
            Inside <bdi>{tag.name}</bdi>
          </h3>
          {children.length > 0 ? (
            <ul className="detail-list" aria-label={`Inside ${tag.name}`}>
              {children.map((child) => {
                const also = tagNames(
                  (links.get(child.id) ?? []).filter((id) => id !== tag.id),
                  all,
                );
                return (
                  <li key={child.id}>
                    <span className="outline-text">
                      <Link to={tagAddress(child.id)} dir="auto">
                        {child.name}
                      </Link>
                      {also.length > 0 && (
                        <span className="outline-note muted">
                          also under {listed(also.map(isolated))}
                        </span>
                      )}
                    </span>
                    <span className="outline-counts muted">
                      {tagCounts(
                        counts === undefined ? undefined : (counts.get(child.id) ?? 0),
                        tagsUnder(child.id, all).length,
                      )}
                    </span>
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="muted">No tag inside it yet.</p>
          )}
          {tagLevel(tag.id, all) >= MAX_LEVELS ? (
            <p className="muted">It is four levels down already, so no tag can go inside it.</p>
          ) : (
            <>
              {button('add', '+ Add a tag inside')}
              {mode === 'add' && (
                <AddInside
                  tag={tag}
                  all={all}
                  error={error}
                  onDone={() => done('add')}
                  onError={setError}
                />
              )}
            </>
          )}
        </section>
      )}

      <TaggedRecipes tag={tag} recipes={recipes.data} hasInside={inside.size > 0} />
    </DetailFrame>
  );
}

function TaggedRecipes({
  tag,
  recipes,
  hasInside,
}: {
  tag: TagNodeOut;
  recipes: RecipeSummaryOut[] | undefined;
  hasInside: boolean;
}) {
  const tagged = (recipes ?? [])
    .filter((recipe) => recipe.tags.some((other) => other.id === tag.id))
    .sort((a, b) => a.title.localeCompare(b.title));
  return (
    <section aria-labelledby="tag-recipes-heading">
      <h3 id="tag-recipes-heading">
        Recipes tagged <bdi>{tag.name}</bdi>
      </h3>
      {recipes === undefined ? (
        <p role="status">Loading recipes…</p>
      ) : tagged.length === 0 ? (
        <p className="muted">No recipe carries it itself.</p>
      ) : (
        <ul className="detail-list" aria-label={`Recipes tagged ${tag.name}`}>
          {tagged.map((recipe) => (
            <li key={recipe.id}>
              <Link to={`/recipes/${recipe.id}`} dir="auto">
                {recipe.title}
              </Link>
            </li>
          ))}
        </ul>
      )}
      {tag.kind === 'type' && hasInside && (
        <p>
          <Link to={`/shelves/${tag.id}`}>
            Every recipe under <bdi>{tag.name}</bdi>, on its shelf
          </Link>
        </p>
      )}
    </section>
  );
}

/** A small form under the page's buttons: its fields, then Save (or another verb) and Cancel. */
function ActionForm({
  label,
  submit,
  busy,
  disabled = false,
  onSubmit,
  onCancel,
  children,
}: {
  label: string;
  submit: string;
  busy: boolean;
  /** The submit button is off: nothing to send yet. */
  disabled?: boolean;
  onSubmit: () => void;
  onCancel: () => void;
  children: ReactNode;
}) {
  return (
    <form
      className="manage-edit"
      aria-label={label}
      onSubmit={(event: FormEvent) => {
        event.preventDefault();
        onSubmit();
      }}
    >
      {children}
      <div className="manage-actions">
        <button type="submit" className="button-link small primary" disabled={busy || disabled}>
          {submit}
        </button>
        <button type="button" className="button-link small" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

interface FormProps {
  tag: TagNodeOut;
  onDone: () => void;
  onError: (message: string) => void;
}

/** Run a save, keeping the form open with the reason if it is refused. */
function useSave({ onDone, onError }: Pick<FormProps, 'onDone' | 'onError'>) {
  const write = useWrite();
  const [busy, setBusy] = useState(false);
  const save = async (action: string, run: () => Promise<unknown>) => {
    setBusy(true);
    const message = await write(action, run);
    setBusy(false);
    if (message === '') onDone();
    else onError(message);
  };
  return { busy, save };
}

function RenameForm({ tag, onDone, onError }: FormProps) {
  const id = useId();
  const [name, setName] = useState(tag.name);
  const { busy, save } = useSave({ onDone, onError });
  return (
    <ActionForm
      label={`Rename ${tag.name}`}
      submit="Save"
      busy={busy}
      onCancel={onDone}
      onSubmit={() =>
        void save('save', () => updateTag(tag.id, { name: name.trim(), kind: tag.kind }))
      }
    >
      <div className="field">
        <label htmlFor={`${id}-name`}>Name</label>
        <input
          id={`${id}-name`}
          dir="auto"
          value={name}
          required
          onChange={(event) => setName(event.target.value)}
        />
      </div>
    </ActionForm>
  );
}

function KindForm({ tag, all, onDone, onError }: FormProps & { all: TagNodeOut[] }) {
  const id = useId();
  const [kind, setKind] = useState<TagInKind>(tag.kind);
  const { busy, save } = useSave({ onDone, onError });
  const parents = tagParents(all).get(tag.id) ?? [];
  const children = tagsUnder(tag.id, all);
  return (
    <ActionForm
      label={`Change the kind of ${tag.name}`}
      submit="Save"
      busy={busy}
      onCancel={onDone}
      onSubmit={() => void save('save', () => updateTag(tag.id, { name: tag.name, kind }))}
    >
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
      {kind !== 'type' && (parents.length > 0 || children.length > 0) && (
        <p className="field-hint">
          Only type tags can belong to one another. To change the kind, first{' '}
          {[
            parents.length > 0 &&
              `take it out from under ${listed(tagNames(parents, all))} with Move…`,
            children.length > 0 && `move the ${plural(children.length, 'tag')} inside it elsewhere`,
          ]
            .filter(Boolean)
            .join(' and ')}
          .
        </p>
      )}
    </ActionForm>
  );
}

/**
 * What it belongs to (#388): the parents chosen, as chips with ×, and a box to find another by typing,
 * each match saying where it sits, up to the cap.
 */
function MoveForm({ tag, all, onDone, onError }: FormProps & { all: TagNodeOut[] }) {
  const links = tagParents(all);
  const stored = links.get(tag.id) ?? [];
  // The parents picked, and the stored ones they were picked over: a parent deleted or merged
  // meanwhile changes the stored ones under the form (keepParentEdits).
  const [edit, setEdit] = useState({ parents: stored, over: stored });
  const { busy, save } = useSave({ onDone, onError });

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
  const choose = (next: readonly string[]) => setEdit({ parents: next, over: stored });
  const options: ComboOption[] = choices
    .filter(({ tag: { id } }) => !parents.includes(id))
    .map(({ tag: other, place }) => ({
      id: other.id,
      label: other.name,
      ...(place.startsWith('under ') && { detail: `in ${place.slice('under '.length)}` }),
    }));

  return (
    <ActionForm
      label={`Move ${tag.name}`}
      submit="Save"
      busy={busy}
      onCancel={onDone}
      onSubmit={() => {
        if (parents.join() === stored.join()) return onDone();
        void save('save', () =>
          updateTag(tag.id, { name: tag.name, kind: tag.kind, parents: [...parents] }),
        );
      }}
    >
      <fieldset className="tag-parents">
        <legend>Belongs to</legend>
        {parents.length > 0 && (
          <ul className="chips">
            {parents.map((id) => {
              const name = tagNames([id], all)[0] ?? id;
              return (
                <li key={id}>
                  <bdi>{name}</bdi>
                  <button
                    type="button"
                    className="chip-remove"
                    aria-label={`Remove ${name}`}
                    onClick={() => choose(parents.filter((parent) => parent !== id))}
                  >
                    <span aria-hidden="true">×</span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
        {parents.length === 0 && (
          <p className="field-hint">Under no other tag, it is a shelf of its own.</p>
        )}
        {parents.length < MAX_PARENTS ? (
          <Combobox
            // A new box for each choice: empty, and focused for the next one (or after a removal).
            key={parents.join()}
            label="Add a tag it belongs to"
            options={options}
            emptyReason="No other type tag can hold it."
            hint={`Up to ${MAX_PARENTS} · a tag can’t go under itself or under anything inside it.`}
            onPick={(option) => choose([...parents, option.id])}
          />
        ) : (
          <p className="field-hint">Up to {MAX_PARENTS}: remove one to choose another.</p>
        )}
      </fieldset>
    </ActionForm>
  );
}

function MergeForm({
  tag,
  all,
  onDone,
  onMerged,
  onError,
}: FormProps & { all: TagNodeOut[]; onMerged: (into: string) => void }) {
  const id = useId();
  const write = useWrite();
  const others = all.filter((other) => other.id !== tag.id);
  // Nothing chosen to begin with: a stray press must not merge two tags (#388).
  const [into, setInto] = useState('');
  const kept = others.find((other) => other.id === into);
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
    <ActionForm
      label={`Merge ${tag.name}`}
      submit="Merge"
      busy={busy}
      disabled={kept === undefined}
      onCancel={onDone}
      onSubmit={() => void merge()}
    >
      <div className="field">
        <label htmlFor={`${id}-into`}>Merge into</label>
        <select
          id={`${id}-into`}
          value={kept?.id ?? ''}
          onChange={(event) => setInto(event.target.value)}
        >
          <option value="" disabled>
            Choose a tag…
          </option>
          {others.map((other) => (
            <option key={other.id} value={other.id}>
              {other.name}
            </option>
          ))}
        </select>
      </div>
    </ActionForm>
  );
}

/**
 * A new type tag, made and put inside this one: two writes, as the recipe editor makes a tag first.
 * A name a tag already has is that tag, and an Add never moves it (that is Move…'s job), so the list
 * is read afresh first. If the server will not put the new tag here, it is taken back.
 */
function AddInside({
  tag,
  all,
  error,
  onDone,
  onError,
}: FormProps & { all: TagNodeOut[]; error: string }) {
  const id = useId();
  const queryClient = useQueryClient();
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const taken = (other: { name: string }) =>
    `There is already a tag ${other.name}: open it and use Move… to put it here.`;

  /** The writes, and what to tell the cook: '' when the tag is made and placed. */
  const make = async (wanted: string): Promise<string> => {
    let fresh: TagNodeOut[];
    let made: { id: string; name: string };
    try {
      fresh = await listTags();
      const found = findTag(fresh, wanted);
      if (found !== undefined) return taken(found);
      made = await ensureTag({ name: wanted, kind: 'type' });
    } catch (failure) {
      return describeError(failure, { action: 'add the tag', say: lowered });
    }
    // Made by someone else between the read and the write: it is theirs, not to be moved.
    if (fresh.some((other) => other.id === made.id)) return taken(made);
    try {
      await updateTag(made.id, { name: made.name, kind: 'type', parents: [tag.id] });
      return '';
    } catch (failure) {
      const why = describeError(failure, {
        action: `put ${made.name} inside ${tag.name}`,
        say: lowered,
      });
      try {
        await deleteTag(made.id); // new a moment ago: nothing uses it yet
        return `${why} ${made.name} was not kept.`;
      } catch {
        return `${why} ${made.name} was made but not placed: it is a shelf of its own until you move it.`;
      }
    }
  };

  const add = async () => {
    const wanted = name.trim();
    const known = findTag(all, wanted);
    if (known !== undefined) return onError(taken(known));
    setBusy(true);
    const message = await make(wanted);
    // Whatever was written, the lists show it: a tag made but not placed is in the outline too.
    await queryClient.invalidateQueries();
    setBusy(false);
    if (message === '') onDone();
    else onError(message);
  };

  return (
    <ActionForm
      label={`Add a tag inside ${tag.name}`}
      submit="Add"
      busy={busy}
      onCancel={onDone}
      onSubmit={() => void add()}
    >
      <div className="field">
        <label htmlFor={`${id}-name`}>Name of the new tag</label>
        <input
          id={`${id}-name`}
          dir="auto"
          value={name}
          required
          onChange={(event) => setName(event.target.value)}
        />
      </div>
      {error !== '' && (
        <p role="alert" className="notice notice-error">
          {error}
        </p>
      )}
    </ActionForm>
  );
}
