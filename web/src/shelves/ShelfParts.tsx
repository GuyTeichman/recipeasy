import { useQueryClient } from '@tanstack/react-query';
import { type ReactNode, useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import { checkServer } from '../api/errors';
import {
  getGetShelfLayoutSettingQueryKey,
  putShelfLayoutSetting,
} from '../api/generated/recipeasy';
import type { ShelfLayoutSetting, TagNodeOut } from '../api/generated/recipeasy.schemas';
import { useCanWrite } from '../auth/session';
import type { Tagged } from '../matrix/matrix';
import { TagFilter } from '../matrix/TagFilter';
import { useOffline } from '../offline/connection';
import { PhotoPlaceholder } from '../recipe/PhotoPlaceholder';
import { useLoadable } from '../recipe/useLoadable';
import { filterQuery, type useTagFilter } from './hooks';
import { isolated } from '../text';
import {
  moveShelf,
  type Shelf,
  type ShelfEntry,
  shelfOrder,
  topTags,
  UNTAGGED,
  UNTAGGED_NAME,
} from './shelves';
import { type RecipesView, saveView } from './storage';

/** The tag filter, folded away until opened (open from the start while a tag is chosen). */
export function FilterPanel({
  items,
  allTags,
  filter,
}: {
  items: readonly Tagged[];
  allTags: TagNodeOut[];
  filter: ReturnType<typeof useTagFilter>;
}) {
  const [open, setOpen] = useState(filter.chosen.length > 0);
  return (
    <details
      className="filter-panel"
      open={open}
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary>
        Filter by tag{filter.chosen.length > 0 && ` (${filter.chosen.length} chosen)`}
      </summary>
      <div className="controls">
        <TagFilter
          items={items}
          allTags={allTags}
          chosen={filter.chosen}
          onToggle={filter.toggle}
          onClear={filter.clear}
        />
      </div>
    </details>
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
          <button type="button" onClick={onAnother}>
            Try another
          </button>
        )}
        <button type="button" className="button-link" onClick={onClose}>
          Close
        </button>
      </div>
    </section>
  );
}

/**
 * The cook's order and visibility of the front page's shelves: up and down buttons and a Show box
 * per shelf, which work alike with a finger, a mouse or a keyboard (no drag). Saved at once, on the
 * server, so every device shows the same. Owners only, and only online.
 */
export function ArrangeShelves({
  tags,
  layout,
}: {
  tags: readonly TagNodeOut[];
  layout: ShelfLayoutSetting;
}) {
  const writable = useCanWrite();
  const offline = useOffline();
  const queryClient = useQueryClient();
  const [failed, setFailed] = useState(false);
  // Saves one at a time, so the server ends on the last tap: each tap shows at once, and a save
  // still waiting when a newer tap comes is skipped for it. The chain outlives the panel, so a
  // tap made just before leaving the page is still saved.
  const latest = useRef<ShelfLayoutSetting | null>(null);
  const saving = useRef<Promise<void>>(Promise.resolve());
  if (!writable) return null;

  const key = getGetShelfLayoutSettingQueryKey();
  const save = (next: ShelfLayoutSetting) => {
    // A refetch still on its way would put the old layout back over this tap.
    void queryClient.cancelQueries({ queryKey: key });
    queryClient.setQueryData(key, next);
    latest.current = next;
    saving.current = saving.current.then(async () => {
      if (latest.current !== next) return;
      try {
        const saved = await putShelfLayoutSetting(next);
        if (latest.current === next) {
          latest.current = null;
          queryClient.setQueryData(key, saved);
        }
        setFailed(false);
      } catch {
        if (latest.current === next) latest.current = null;
        setFailed(true);
        // Show what the server holds after all.
        await queryClient.invalidateQueries({ queryKey: key });
      }
    });
  };

  const names = new Map(topTags(tags).map((tag) => [tag.id, tag.name]));
  const order = shelfOrder(tags, layout);
  const hidden = new Set(layout.hidden);
  // Each tap builds on the one before, even if the page has not shown that one yet.
  // While a save is on its way, the last tap is the truth, whatever a refetch put in the cache.
  const current = () =>
    latest.current ?? queryClient.getQueryData<ShelfLayoutSetting>(key) ?? layout;
  const move = (id: string, by: -1 | 1) => {
    const before = current();
    const next = moveShelf(tags, before, id, by);
    if (next !== null) save({ order: next, hidden: before.hidden });
  };
  const show = (id: string, on: boolean) => {
    const { order: kept, hidden: before } = current();
    save({ order: kept, hidden: on ? before.filter((h) => h !== id) : [...before, id] });
  };

  return (
    <details className="arrange-shelves">
      <summary>Arrange shelves</summary>
      {offline ? (
        <p className="muted">Arranging the shelves needs a connection.</p>
      ) : (
        <>
          <p className="muted">
            Move a shelf up or down, or untick it to hide it here and from the 🎲 draw.
          </p>
          <ol className="arrange-list">
            {order.map((id, index) => {
              const name = id === UNTAGGED ? UNTAGGED_NAME : (names.get(id) ?? '');
              // Quoted in labels, where "Show Not sorted yet" would not read as a name.
              const labelName = id === UNTAGGED ? `“${UNTAGGED_NAME}”` : name;
              return (
                <li key={id}>
                  <label>
                    <input
                      type="checkbox"
                      checked={!hidden.has(id)}
                      onChange={(event) => show(id, event.target.checked)}
                      aria-label={`Show ${labelName}`}
                    />
                    <bdi>{name}</bdi>
                  </label>
                  <span className="arrange-moves">
                    <button
                      type="button"
                      aria-label={`Move ${labelName} up`}
                      disabled={index === 0}
                      onClick={() => move(id, -1)}
                    >
                      <span aria-hidden="true">↑</span>
                    </button>
                    <button
                      type="button"
                      aria-label={`Move ${labelName} down`}
                      disabled={index === order.length - 1}
                      onClick={() => move(id, 1)}
                    >
                      <span aria-hidden="true">↓</span>
                    </button>
                  </span>
                </li>
              );
            })}
          </ol>
          {(layout.order.length > 0 || layout.hidden.length > 0) && (
            <button
              type="button"
              className="button-link"
              onClick={() => save({ order: [], hidden: [] })}
            >
              Back to the default order, every shelf shown
            </button>
          )}
          {failed && (
            <p role="alert" className="inline-error">
              {checkServer('Could not save the shelves')}
            </p>
          )}
        </>
      )}
    </details>
  );
}
