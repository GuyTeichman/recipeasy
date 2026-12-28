import { type KeyboardEvent, type ReactNode, useEffect, useRef, useState } from 'react';
import { TagInKind } from '../api/generated/recipeasy.schemas';
import { emptyTag, type TagDraft } from './draft';
import type { FormTools } from './formTools';
import { nameKey } from './names';
import { completion, findTag, matchTags, TAG_KIND_LABELS, tagChoices } from './tagChoices';
import type { KnownTags } from './useKnownTags';

const NO_KNOWN_TAGS: KnownTags = {
  tags: [],
  complete: false,
  failed: false,
  refresh: () => {},
};

/** The new tags the cook asked to create, for a form whose save must be told of them (#448). */
export interface NewTags {
  /** Whether a new tag is created only once asked for: one already on the form then offers it. */
  onlyAsked: boolean;
  has: (name: string) => boolean;
  /** "Create tag" was pressed. */
  ask: (name: string) => void;
  /** Its name was changed, or it was taken off. */
  forget: (name: string) => void;
}

/** The recipe's manual tags, and adding one. */
export function TagsSection({
  form,
  note,
  knownTags = NO_KNOWN_TAGS,
  newTags,
}: {
  form: FormTools;
  note: ReactNode;
  knownTags?: KnownTags;
  newTags?: NewTags;
}) {
  const { draft, update } = form;
  return (
    <section className="form-section" aria-labelledby="tags-heading">
      <h2 id="tags-heading">Tags</h2>
      {note}
      {knownTags.failed && <p className="error">Could not load the tags.</p>}
      <ul className="tag-edit-list">
        {draft.tags.map((tag, index) => (
          <TagRow
            key={tag.key}
            form={form}
            tag={tag}
            index={index}
            knownTags={knownTags}
            newTags={newTags}
          />
        ))}
      </ul>
      <button
        type="button"
        id="add-tags"
        className="button"
        onClick={() => update({ ...draft, tags: [...draft.tags, emptyTag()] })}
      >
        Add tag
      </button>
    </section>
  );
}

/**
 * One tag: its name, with the existing tags suggested as it is typed (#316), and its kind. A name an
 * existing tag has is that tag, so its kind is shown, not asked. Any other text is no tag until its
 * "Create tag" row is pressed: the draft's name stays empty, which no save accepts (#383).
 * Suggestions are plain buttons, as the ingredient picker's; Down and Up move through them, Enter
 * completes an existing name and Escape closes them.
 */
export function TagRow({
  form,
  tag,
  index,
  knownTags: { tags, complete },
  newTags,
}: {
  form: FormTools;
  tag: TagDraft;
  index: number;
  knownTags: KnownTags;
  newTags?: NewTags;
}) {
  const { draft, update, latest, removeItem, field, describedBy, errorFor, itemErrors } = form;
  const path = `tags.${tag.key}`;
  const nameField = field(`${path}.name`);
  const listId = `${nameField.id}-existing`;
  const newId = `${nameField.id}-new`;
  const [open, setOpen] = useState(false);
  /** What was last typed that is no tag. It is in the box only while the draft's name is empty. */
  const [typed, setTyped] = useState('');
  const text = tag.name === '' ? typed : tag.name;
  const noTagYet = tag.name === '' && nameKey(typed) !== '';
  // The kind a new tag gets: the cook's choice, kept while the typed name passes through an existing tag's.
  const [newKind, setNewKind] = useState(tag.kind);
  const row = useRef<HTMLLIElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLUListElement>(null);

  const change = (patch: Partial<TagDraft>) => {
    if (patch.name !== undefined && nameKey(patch.name) !== nameKey(tag.name))
      newTags?.forget(tag.name);
    const now = latest();
    update(
      { ...now, tags: now.tags.map((t) => (t.key === tag.key ? { ...t, ...patch } : t)) },
      path,
    );
  };

  const existing = findTag(tags, text);
  const isNew = complete && tag.name.trim() !== '' && existing === undefined;
  /** Read from a source, say: on the form, and not to be created before the cook says so. */
  const notAsked = isNew && newTags !== undefined && newTags.onlyAsked && !newTags.has(tag.name);
  const added = new Set(draft.tags.filter((t) => t !== tag).map((t) => nameKey(t.name)));
  const choices = open
    ? matchTags(tagChoices(tags), text).filter((c) => !added.has(nameKey(c.tag.name)))
    : [];
  // Offered as long as its text stops a save, wherever the cook went meanwhile.
  const canCreate = noTagYet && (open || nameField['aria-invalid'] === true);
  const showList = choices.length > 0 || canCreate;

  // Closed by a finished tap or a key pressed elsewhere, not on blur: that would move the button
  // being tapped below the list before the tap lands.
  useEffect(() => {
    if (!open) return;
    const elsewhere = (event: Event) => {
      if (!row.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener('click', elsewhere);
    document.addEventListener('keyup', elsewhere);
    return () => {
      document.removeEventListener('click', elsewhere);
      document.removeEventListener('keyup', elsewhere);
    };
  }, [open]);

  // The tags came after the text was typed, and one of them has that name: it is that tag.
  const arrived = noTagYet ? existing : undefined;
  useEffect(() => {
    if (arrived !== undefined) change({ name: typed, kind: arrived.kind });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, as the tag arrives
  }, [arrived]);

  // Above the phone's keyboard and the form's Save bar.
  useEffect(() => {
    if (showList) list.current?.scrollIntoView?.({ block: 'nearest' });
  }, [showList, text]);

  const pick = (picked: Pick<TagDraft, 'name' | 'kind'>) => {
    change({ name: picked.name, kind: picked.kind });
    input.current?.focus(); // before closing: focusing an empty box opens it
    setOpen(false);
  };

  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === 'Escape' && open) {
      input.current?.focus();
      setOpen(false);
    } else if (event.key === 'Enter' && showList && event.target === input.current) {
      event.preventDefault(); // Enter never saves the form with tags on offer
      const completed = completion(choices, text);
      if (completed) pick(completed);
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      const stops = [input.current, ...(list.current?.querySelectorAll('button') ?? [])];
      const at = stops.findIndex((stop) => stop === event.target);
      if (at === -1) return; // the kind select has its own arrow keys
      event.preventDefault();
      setOpen(true);
      stops[at + (event.key === 'ArrowDown' ? 1 : -1)]?.focus();
    }
  };

  return (
    // The arrow keys between the row's box and its offers, caught as they bubble up: the row only
    // listens.
    // oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
    <li ref={row} onKeyDown={onKeyDown}>
      <span className="inline-inputs">
        <input
          ref={input}
          type="text"
          autoComplete="off"
          aria-label={`Tag ${index + 1}`}
          {...nameField}
          aria-describedby={
            [describedBy(`${path}.name`), isNew && newId].filter(Boolean).join(' ') || undefined
          }
          aria-controls={showList ? listId : undefined}
          value={text}
          onFocus={() => tag.name.trim() === '' && setOpen(true)}
          onClick={() => setOpen(true)}
          onChange={(event) => {
            const name = event.target.value;
            const found = findTag(tags, name);
            setTyped(name);
            change({ name: found === undefined ? '' : name, kind: found?.kind ?? newKind });
            setOpen(true);
          }}
        />
        {existing !== undefined ? (
          <span className="tag-kind">{TAG_KIND_LABELS[existing.kind]}</span>
        ) : (
          <select
            aria-label={`Kind of tag ${index + 1}`}
            value={tag.kind}
            onChange={(event) => {
              const kind = event.target.value as TagInKind;
              setNewKind(kind);
              change({ kind });
            }}
          >
            {Object.values(TagInKind).map((kind) => (
              <option key={kind} value={kind}>
                {TAG_KIND_LABELS[kind]}
              </option>
            ))}
          </select>
        )}
        <button
          type="button"
          className="button icon-button"
          aria-label={`Remove tag ${index + 1}`}
          onClick={() => {
            newTags?.forget(tag.name);
            removeItem('tags', index, {
              ...draft,
              tags: draft.tags.filter((t) => t.key !== tag.key),
            });
          }}
        >
          ✕
        </button>
      </span>
      {errorFor(`${path}.name`)}
      {itemErrors('tags', tag.key)}
      <span role="status">
        {isNew && (
          <span id={newId} className="field-hint">
            {notAsked
              ? 'New tag: none has this name yet. A variant gets it only if you create it.'
              : tag.kind === 'type'
                ? 'New tag: a shelf of its own until you place it in Settings › Categories and tags.'
                : 'New tag: none has this name yet.'}
          </span>
        )}
        {choices.length > 0 && <span className="sr-only"> {choices.length} found</span>}
      </span>
      {notAsked && (
        <button
          type="button"
          className="button quiet"
          onClick={() => {
            newTags.ask(tag.name);
            input.current?.focus(); // this button goes
          }}
        >
          <span>
            Create tag “<bdi>{tag.name.trim()}</bdi>”
          </span>
        </button>
      )}
      {showList && (
        // Only keeps a click from taking the focus out of the box; the buttons inside are the controls.
        // oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
        <ul
          ref={list}
          id={listId}
          className="picker-results tag-results"
          aria-label={`Tags offered for tag ${index + 1}`}
          // Keep focus in the box, so a phone's keyboard stays up and the list still.
          onMouseDown={(event) => event.preventDefault()}
        >
          {choices.map(({ tag: choice, place }) => (
            <li key={choice.id}>
              <button className="button" type="button" onClick={() => pick(choice)}>
                <bdi>{choice.name}</bdi> <span className="muted">{place}</span>
              </button>
            </li>
          ))}
          {canCreate && (
            <li className="tag-create">
              <button
                type="button"
                className="button create"
                onClick={() => {
                  pick({ name: typed.trim(), kind: tag.kind });
                  if (complete) newTags?.ask(typed.trim());
                }}
              >
                {/* Without the whole list, whether a tag has this name is not known. */}
                <span>
                  {complete ? 'Create tag' : 'Use tag'} “<bdi>{typed.trim()}</bdi>”
                </span>
              </button>
            </li>
          )}
        </ul>
      )}
    </li>
  );
}
