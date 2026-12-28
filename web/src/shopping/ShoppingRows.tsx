import { type ReactNode, useId, useLayoutEffect, useRef, useState } from 'react';
import type {
  NeedView,
  ShoppingCategoryView,
  ShoppingItemView,
  SourcedAmountsView,
} from '../api/generated/recipeasy.schemas';
import { isolated } from '../text';
import {
  footnotes,
  groupItems,
  groupLabel,
  itemRow,
  type SourceLine,
  untranslatedText,
} from './format';
import type { ListMarks } from './useMarks';
import { type ListView, useListView } from './useListView';

/** An item of either shopping list: one recipe's, or several's. */
export type RowItem = Omit<ShoppingItemView, 'required' | 'optional'> & {
  category: ShoppingCategoryView | null;
  required: ShoppingItemView['required'] | SourcedAmountsView;
  optional: ShoppingItemView['optional'] | SourcedAmountsView;
};

/** What a row's details say of where it comes from. */
export interface RowSources {
  /** "For 2 recipes", "For Sample cake"; null when the page itself says what it is for. */
  heading: string | null;
  lines: SourceLine[];
}

/**
 * A shopping list to shop with (#380): a row for each item, ticked as it goes in the basket, laid
 * out as one list or by aisle, with what is probably at home folded away below. `lead` opens the
 * line that counts what is left ("For 3 recipes"), and `about` the notes under the list.
 */
export function ShoppingRows<T extends RowItem>({
  items,
  marks,
  locked = null,
  lead,
  about,
  sourcesOf,
  neededOf,
}: {
  items: readonly T[];
  marks: ListMarks;
  /** Why nothing can be ticked here, said under the count; null where it can (#472). */
  locked?: string | null;
  lead: string;
  about: string;
  sourcesOf: (item: T) => RowSources;
  /** What each recipe on the list needs of an item, in their order: what it is ticked for. */
  neededOf: (item: T) => NeedView[][];
}) {
  const [view, setView] = useListView();
  const [folded, setFolded] = useState<ReadonlySet<string>>(new Set());
  const body = useRef<HTMLDivElement>(null);
  const lockedId = useId();
  // Where focus goes once a row or button that had it is drawn elsewhere, or not at all: the element
  // found by a selector, else the list itself.
  const focusNext = useRef<{ on: string | null } | null>(null);
  // A layout effect, so one left over from the render before cannot use it up while the button is still there.
  useLayoutEffect(() => {
    if (focusNext.current === null) return;
    const { on } = focusNext.current;
    const next = on === null ? null : body.current?.querySelector<HTMLElement>(on);
    focusNext.current = null;
    (next ?? body.current)?.focus({ preventScroll: true });
  });

  const { todo, done, home, more } = marks.sort(items);
  // A row that moves would take the keyboard's place with it: leave it on the next one.
  const moving = (item: T, among: readonly T[]) => {
    const at = among.indexOf(item);
    const next = among[at + 1] ?? among[at - 1];
    focusNext.current = { on: next ? `#${tickId(next)}` : null };
  };
  const row = (item: T, among: readonly T[], ticked: boolean) => (
    <Row
      key={item.ingredient_id}
      item={item}
      ticked={ticked}
      lockedBy={locked === null ? null : lockedId}
      more={more.has(item.ingredient_id)}
      sources={sourcesOf(item)}
      onTick={() => {
        if (view === 'list') moving(item, among);
        marks.toggle(item, neededOf(item));
      }}
      onHome={() => {
        moving(item, among);
        marks.setHome(item, true);
      }}
    />
  );
  const isDone = new Set(done);
  const listed = items.filter((item) => !home.includes(item));
  const inView = listed.filter((item) => !folded.has(aisleOf(item)));

  return (
    <div className="shopping-rows" ref={body} tabIndex={-1}>
      {/* Read out as it counts down, after whatever is being read. */}
      <p className="muted shopping-left" aria-live="polite">
        {lead} · {todo.length} left to buy
      </p>
      {locked !== null && (
        <p className="field-hint shopping-locked no-print" id={lockedId}>
          {locked}
        </p>
      )}
      <ViewSwitch view={view} onChange={setView} />
      {view === 'list' ? (
        <>
          <RowList>{todo.map((item) => row(item, todo, false))}</RowList>
          {done.length > 0 && (
            <section className="shopping-basket" aria-labelledby="shopping-basket">
              <h2 id="shopping-basket">In the basket</h2>
              <RowList>{done.map((item) => row(item, done, true))}</RowList>
            </section>
          )}
        </>
      ) : (
        groupItems(listed).map((group) => {
          const key = aisleOf(group);
          return (
            <Aisle
              key={key}
              name={groupLabel(group)}
              left={group.items.filter((item) => !isDone.has(item)).length}
              open={!folded.has(key)}
              onToggle={() =>
                setFolded((before) => {
                  const next = new Set(before);
                  if (!next.delete(key)) next.add(key);
                  return next;
                })
              }
            >
              {group.items.map((item) => row(item, inView, isDone.has(item)))}
            </Aisle>
          );
        })
      )}
      {done.length + more.size > 0 && (
        <button
          type="button"
          className="button-link shopping-clear no-print"
          onClick={() => {
            focusNext.current = { on: null }; // the button goes with them
            marks.clear();
          }}
        >
          Clear ticks
        </button>
      )}
      {home.length > 0 && (
        <AtHome
          items={home}
          onBuy={(item) => {
            focusNext.current = { on: '.at-home-toggle' };
            marks.setHome(item, false);
          }}
        />
      )}
      <div className="shopping-notes">
        <p>{about}</p>
        {footnotes(items).map((note) => (
          <p key={note}>{note}</p>
        ))}
        <p className="no-print">Ticks are remembered on this device.</p>
      </div>
    </div>
  );
}

/** What an item's aisle is folded by. */
const aisleOf = ({ category }: Pick<RowItem, 'category'>) => category?.id ?? '';

const tickId = (item: RowItem) => `tick-${item.ingredient_id}`;

function RowList({ children }: { children: ReactNode }) {
  return <ul className="shopping-items">{children}</ul>;
}

function ViewSwitch({ view, onChange }: { view: ListView; onChange: (view: ListView) => void }) {
  const option = (value: ListView, label: string) => (
    <label>
      <input
        type="radio"
        name="shopping-view"
        checked={view === value}
        onChange={() => onChange(value)}
      />
      <span>{label}</span>
    </label>
  );
  return (
    <div className="view-switch no-print" role="radiogroup" aria-label="Show as">
      {option('list', 'List')}
      {option('aisles', 'By aisle')}
    </div>
  );
}

/** An aisle's rows under a heading that folds them away, counting what is left there. */
function Aisle({
  name,
  left,
  open,
  onToggle,
  children,
}: {
  name: string;
  left: number;
  open: boolean;
  onToggle: () => void;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <section className="shopping-group" aria-label={name}>
      <h2 className="shopping-group-heading">
        <button type="button" aria-expanded={open} aria-controls={id} onClick={onToggle}>
          <bdi>{name}</bdi>
          <span className="aisle-left">{left} left</span>
          <Chevron />
        </button>
      </h2>
      {/* Printed even when folded: paper cannot be opened. */}
      <div id={id} className="aisle-rows" hidden={!open}>
        <RowList>{children}</RowList>
      </div>
    </section>
  );
}

function Row({
  item,
  ticked,
  lockedBy,
  more,
  sources,
  onTick,
  onHome,
}: {
  item: RowItem;
  ticked: boolean;
  /** The id of what says why it cannot be ticked; null where it can. */
  lockedBy: string | null;
  more: boolean;
  sources: RowSources;
  onTick: () => void;
  onHome: () => void;
}) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const { amount, notes } = itemRow(item);
  // Eggs given in the kitchen's own: what the recipes' own amount was.
  const originals = [...item.required.totals, ...item.optional.totals]
    .map(untranslatedText)
    .filter((text) => text !== null);
  return (
    <li className={ticked ? 'shopping-item ticked' : 'shopping-item'}>
      <div className="shopping-row">
        <label>
          <input
            type="checkbox"
            id={tickId(item)}
            checked={ticked}
            disabled={lockedBy !== null}
            aria-describedby={lockedBy ?? undefined}
            onChange={() => {
              setOpen(false);
              onTick();
            }}
          />
          <span className="shopping-name" dir="auto">
            {item.name}
          </span>{' '}
          <span className="shopping-amounts">
            <bdi className="amount">{amount}</bdi>
            {more && (
              <span className="shopping-note more-needed"> more than when you ticked it</span>
            )}
            {notes.length > 0 && <span className="shopping-note"> {notes.join(' · ')}</span>}
          </span>
        </label>
        <button
          type="button"
          className="row-more no-print"
          aria-expanded={open}
          aria-controls={id}
          aria-label={`${sources.heading ?? 'More'}: ${item.name}`}
          onClick={() => setOpen(!open)}
        >
          <Chevron />
        </button>
      </div>
      <div id={id} className="row-details" hidden={!open}>
        {sources.heading !== null && <p className="row-sources">{sources.heading}</p>}
        {sources.lines.length > 0 && (
          <ul>
            {sources.lines.map((line, index) => (
              <li key={index}>
                {isolated(line.label)}: {line.text}
              </li>
            ))}
          </ul>
        )}
        {originals.length > 0 && <p>Added up as the recipes have it: {originals.join(' + ')}</p>}
        <button type="button" className="button-link no-print" onClick={onHome}>
          I have this at home
        </button>
      </div>
    </li>
  );
}

/** What is probably at home, folded to its names; each can go back on the list. */
function AtHome<T extends RowItem>({
  items,
  onBuy,
}: {
  items: readonly T[];
  onBuy: (item: T) => void;
}) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <section className="at-home" aria-labelledby={`${id}-name`}>
      <div className="at-home-head">
        <div>
          <h2 id={`${id}-name`}>Probably at home</h2>
          {!open && <p className="muted">{items.map((item) => isolated(item.name)).join(', ')}</p>}
        </div>
        <button
          type="button"
          className="link-button at-home-toggle no-print"
          aria-expanded={open}
          aria-controls={id}
          aria-describedby={`${id}-name`}
          onClick={() => setOpen(!open)}
        >
          {open ? 'Hide' : 'Show'}
        </button>
      </div>
      <ul id={id} className="shopping-items" hidden={!open}>
        {items.map((item) => {
          const { amount, notes } = itemRow(item);
          return (
            <li key={item.ingredient_id} className="shopping-item at-home-item">
              <span className="shopping-name" dir="auto">
                {item.name}
              </span>{' '}
              <span className="shopping-amounts">
                <bdi className="amount">{amount}</bdi>
                {notes.length > 0 && <span className="shopping-note"> {notes.join(' · ')}</span>}
              </span>
              <button
                type="button"
                className="button-link no-print"
                aria-label={`Put ${item.name} on the list`}
                onClick={() => onBuy(item)}
              >
                Buy it
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function Chevron() {
  return (
    <svg className="chevron" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
      <path d="M3 6l5 5 5-5" fill="none" stroke="currentColor" strokeWidth="2" />
    </svg>
  );
}
