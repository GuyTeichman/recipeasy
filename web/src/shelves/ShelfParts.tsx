import { type ReactNode, useEffect, useId, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import { checkServer } from '../api/errors';
import type { TagNodeOut } from '../api/generated/recipeasy.schemas';
import type { Tagged } from '../matrix/matrix';
import { TagFilter } from '../matrix/TagFilter';
import { PhotoPlaceholder } from '../recipe/PhotoPlaceholder';
import { useLoadable } from '../recipe/useLoadable';
import { Sheet } from '../Sheet';
import { filterQuery, type ShelfArranging, type useTagFilter } from './hooks';
import { isolated, plural } from '../text';
import { type Shelf, type ShelfEntry, UNTAGGED, UNTAGGED_NAME } from './shelves';
import { type RecipesView, saveView } from './storage';

/**
 * The tag filter as a toolbar button (#388) that opens a sheet with the tags to tick, counting the
 * chosen ones, then `children` (the toolbar's other buttons), then each chosen tag, with a button
 * to take it off, so what narrows the page shows while the sheet is closed. In a `.recipes-toolbar`.
 */
export function TagFilterBar({
  items,
  allTags,
  filter,
  children,
}: {
  items: readonly Tagged[];
  allTags: TagNodeOut[];
  filter: ReturnType<typeof useTagFilter>;
  children?: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const headingId = useId();
  const button = useRef<HTMLButtonElement>(null);
  const chips = useRef<HTMLUListElement>(null);
  const count = filter.chosen.length;
  const names = new Map(allTags.map((tag) => [tag.id, tag.name]));

  const remove = (id: string, index: number) => {
    filter.toggle(id, false);
    // On to the next chip, else the one before; with none left, the button itself.
    const left = [...(chips.current?.querySelectorAll('button') ?? [])].filter(
      (_, at) => at !== index,
    );
    (left[index] ?? left[index - 1] ?? button.current)?.focus();
  };

  return (
    <>
      <button
        ref={button}
        type="button"
        className="button toolbar-button"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={count === 0 ? undefined : `Filter, ${plural(count, 'tag')} chosen`}
        onClick={() => setOpen(true)}
      >
        Filter
        {count > 0 && <span className="toolbar-count">{count}</span>}
      </button>
      {children}
      {count > 0 && (
        <ul className="chips chosen-tags" aria-label="Chosen tags" ref={chips}>
          {filter.chosen.map((id, index) => (
            <li key={id}>
              <bdi>{names.get(id)}</bdi>
              <button
                type="button"
                className="chip-remove"
                aria-label={`Remove ${names.get(id) ?? ''} from the filter`}
                onClick={() => remove(id, index)}
              >
                <span aria-hidden="true">×</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {open && (
        <Sheet
          labelledBy={headingId}
          closeLabel="Done"
          className="filter-sheet"
          onClose={() => setOpen(false)}
        >
          <h2 id={headingId}>Filter by tag</h2>
          <TagFilter
            items={items}
            allTags={allTags}
            chosen={filter.chosen}
            onToggle={filter.toggle}
            onClear={filter.clear}
          />
        </Sheet>
      )}
    </>
  );
}

/** Shelves, List and Matrix: the Recipes page's views, each keeping the chosen tags. */
export function ViewSwitch({ current }: { current: RecipesView | 'matrix' }) {
  const [searchParams] = useSearchParams();
  const chosen = searchParams.getAll('tag');
  const views = [
    { view: 'shelves', label: 'Shelves', to: `/${filterQuery(chosen, { view: 'shelves' })}` },
    { view: 'list', label: 'List', to: `/${filterQuery(chosen, { view: 'list' })}` },
    { view: 'matrix', label: 'Matrix', to: `/matrix${filterQuery(chosen)}` },
  ] as const;
  return (
    <nav className="view-switch" aria-label="View">
      {views.map(({ view, label, to }) => (
        <Link
          key={view}
          to={to}
          aria-current={view === current ? 'page' : undefined}
          onClick={() => {
            if (view !== 'matrix') saveView(view);
          }}
        >
          {label}
        </Link>
      ))}
    </nav>
  );
}

function CardPhoto({ url }: { url: string | null }) {
  const [shown, fail] = useLoadable(url);
  if (shown === null) return <PhotoPlaceholder />;
  return (
    <img
      className="shelf-card-photo"
      src={shown}
      alt=""
      width={160}
      height={120}
      loading="lazy"
      decoding="async"
      onError={fail}
    />
  );
}

/** A recipe or variant on a shelf: its photo over its name. */
export function ShelfCard({ entry }: { entry: ShelfEntry }) {
  return (
    <Link to={entry.href} className="shelf-card">
      <CardPhoto url={entry.photoUrl} />
      <span className="shelf-card-title" dir="auto" title={entry.name}>
        {entry.name}
      </span>
      {entry.variantOf !== null && (
        <span className="muted shelf-card-note" title={`Variant of ${entry.variantOf}`}>
          Variant of <bdi>{entry.variantOf}</bdi>
        </span>
      )}
    </Link>
  );
}

/**
 * A shelf: its title (opening its tag's page, when it has one), its own 🎲, and a row of cards that
 * scrolls sideways.
 */
export function ShelfRow({
  shelf,
  chosen,
  onLucky,
  action,
}: {
  shelf: Shelf;
  chosen: readonly string[];
  onLucky: () => void;
  /** Something to do about the shelf's recipes, beside its 🎲. */
  action?: ReactNode;
}) {
  const headingId = `shelf-${shelf.id}`;
  return (
    <section className="shelf" aria-labelledby={headingId}>
      <div className="shelf-heading">
        <h2 id={headingId}>
          {shelf.tagId !== null ? (
            <Link to={`/shelves/${shelf.tagId}${filterQuery(chosen)}`} dir="auto">
              {shelf.name}
            </Link>
          ) : (
            shelf.name
          )}{' '}
          <span className="muted shelf-count">{shelf.entries.length}</span>
        </h2>
        <span className="shelf-actions">
          {action}
          {/* One recipe is nothing to pick between (#388). */}
          {shelf.entries.length > 1 && (
            <button
              type="button"
              className="lucky-button"
              aria-label={`Lucky pick from ${shelf.name}`}
              title={`Lucky pick from ${shelf.name}`}
              onClick={onLucky}
            >
              <span aria-hidden="true">🎲</span>
            </button>
          )}
        </span>
      </div>
      <ul className="shelf-row">
        {shelf.entries.map((entry) => (
          <li key={entry.key}>
            <ShelfCard entry={entry} />
          </li>
        ))}
      </ul>
    </section>
  );
}

/** The pick, with "Try another" from the same scope; moved into view and focused when it changes. */
export function LuckyPick({
  drawn,
  onAnother,
  onClose,
}: {
  drawn: { name: string; pick: ShelfEntry | null };
  onAnother: () => void;
  onClose: () => void;
}) {
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    ref.current?.focus();
    ref.current?.scrollIntoView?.({ block: 'nearest' });
  }, [drawn.pick]);
  return (
    <section className="lucky-pick" aria-label="Lucky pick" tabIndex={-1} ref={ref}>
      {drawn.pick === null ? (
        <p>Nothing to pick from {isolated(drawn.name)}.</p>
      ) : (
        <>
          <p className="muted">
            <span aria-hidden="true">🎲</span> From {isolated(drawn.name)}:
          </p>
          <ShelfCard entry={drawn.pick} />
        </>
      )}
      <div className="lucky-actions">
        {drawn.pick !== null && (
          <button type="button" className="button primary" onClick={onAnother}>
            Try another
          </button>
        )}
        <button type="button" className="button" onClick={onClose}>
          Close
        </button>
      </div>
    </section>
  );
}

/** What arranging is, under the toolbar while the shelves are arranged: or why it can't be done. */
export function ArrangeNotes({ arranging }: { arranging: ShelfArranging }) {
  if (arranging.offline) {
    return <p className="muted arrange-notes">Arranging the shelves needs a connection.</p>;
  }
  return (
    <div className="arrange-notes">
      <p className="muted">
        Move a shelf up or down, or untick it to hide it here and from the 🎲 draw.
      </p>
      {arranging.changed && (
        <button type="button" className="button" onClick={arranging.reset}>
          Back to the default order, every shelf shown
        </button>
      )}
      {arranging.failed && (
        <p role="alert" className="notice notice-error">
          {checkServer('Could not save the shelves')}
        </p>
      )}
    </div>
  );
}

/**
 * A shelf while the shelves are arranged: its Show box and name, its count, and its up and down
 * buttons, over its cards. Hidden, or with nothing on it, it shows no cards and says so.
 */
export function ArrangedShelf({
  id,
  shelf,
  index,
  arranging,
}: {
  id: string;
  /** What is on it, within the chosen tags; null for nothing. */
  shelf: Shelf | null;
  index: number;
  arranging: ShelfArranging;
}) {
  const headingId = `shelf-${id}`;
  const boxId = `show-shelf-${id}`;
  const hidden = arranging.hidden.has(id);
  const name = shelf?.name ?? (id === UNTAGGED ? UNTAGGED_NAME : (arranging.names.get(id) ?? ''));
  // Quoted in labels, where "Show Not sorted yet" would not read as a name.
  const labelName = id === UNTAGGED ? `“${UNTAGGED_NAME}”` : name;
  const last = arranging.order.length - 1;
  return (
    <section
      className={['shelf', 'shelf-arranged', hidden ? 'shelf-hidden' : null]
        .filter(Boolean)
        .join(' ')}
      aria-labelledby={headingId}
    >
      <div className="shelf-heading">
        {/* The box before the heading, not in it: the shelf's name is the heading's text alone. */}
        <span className="arrange-show">
          <input
            id={boxId}
            type="checkbox"
            checked={!hidden}
            onChange={(event) => arranging.show(id, event.target.checked)}
            aria-label={`Show ${labelName}`}
          />
          <h2 id={headingId}>
            <label htmlFor={boxId}>
              <bdi>{name}</bdi>
            </label>{' '}
            <span className="muted shelf-count">{shelf?.entries.length ?? 0}</span>
            {(hidden || shelf === null) && (
              <>
                {' '}
                <span className="shelf-state">{hidden ? 'hidden' : 'empty'}</span>
              </>
            )}
          </h2>
        </span>
        <span className="arrange-moves">
          <button
            type="button"
            data-move={`${id}:-1`}
            aria-label={`Move ${labelName} up`}
            disabled={index === 0}
            onClick={() => arranging.move(id, -1)}
          >
            <span aria-hidden="true">↑</span>
          </button>
          <button
            type="button"
            data-move={`${id}:1`}
            aria-label={`Move ${labelName} down`}
            disabled={index === last}
            onClick={() => arranging.move(id, 1)}
          >
            <span aria-hidden="true">↓</span>
          </button>
        </span>
      </div>
      {!hidden && shelf !== null && (
        <ul className="shelf-row">
          {shelf.entries.map((entry) => (
            <li key={entry.key}>
              <ShelfCard entry={entry} />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
