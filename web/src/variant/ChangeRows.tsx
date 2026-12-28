import type { ReactNode } from 'react';
import { changeButtonId, removeButtonId, restoreButtonId } from './rowIds';

/*
 * How a variant's changes are marked in place on its base's lines and steps (#377): a row to read, a
 * card to edit, a row left out. They show what they are given and call back; where a line or step comes
 * from, and what a change does, is the page's.
 */

/** What a variant did to a row. */
export type RowMark = 'changed' | 'added' | 'left-out';

const MARKS: Record<RowMark, { words: string; className: string }> = {
  changed: { words: 'Changed', className: 'mark-badge-changed' },
  added: { words: 'Added', className: 'mark-badge-added' },
  'left-out': { words: 'Left out', className: 'mark-badge-left-out' },
};

/** The word that says what the variant did, in its colour. */
export function RowBadge({ mark }: { mark: RowMark }) {
  const { words, className } = MARKS[mark];
  return <span className={`mark-badge ${className}`}>{words}</span>;
}

/** What the base has where the variant changed it. */
export function WasLine({ children }: { children: ReactNode }) {
  return (
    <p className="was-line">
      Was: <bdi>{children}</bdi>
    </p>
  );
}

/** A button to take a row off: ✕, named for what it does to which row. */
function RemoveButton({ id, name, onClick }: { id?: string; name: string; onClick: () => void }) {
  return (
    <button
      id={id}
      type="button"
      className="button icon-button"
      aria-label={name}
      title={name}
      onClick={onClick}
    >
      <span aria-hidden="true">✕</span>
    </button>
  );
}

interface RowProps {
  /** Names the row's buttons' ids; unique on the page. */
  id: string;
  /** What the row is, for a screen reader's list: "Ingredient 2". */
  label: string;
  /** The row in plain words, to name its buttons by: "200 g Rolled oats". */
  words: string;
}

/** A line or step to read, as the base has it, or one the variant adds: changed or taken off by its buttons. */
export function ReadRow({
  id,
  label,
  words,
  added = false,
  mark = added ? 'added' : undefined,
  note,
  children,
  onChange,
  onRemove,
}: RowProps & {
  added?: boolean;
  mark?: RowMark;
  /** Why it is marked, where the row alone does not say. */
  note?: ReactNode;
  /** The row's text. */
  children: ReactNode;
  /** Open it to edit; omitted, it can only be taken off. */
  onChange?: () => void;
  /** Omitted, it cannot be taken off here. */
  onRemove?: () => void;
}) {
  return (
    <li className="change-row" aria-label={label}>
      <div className="change-row-text">
        {children}
        {note && <p className="was-line">{note}</p>}
      </div>
      {mark && <RowBadge mark={mark} />}
      {onChange && (
        <button
          className="button"
          type="button"
          id={changeButtonId(id)}
          aria-label={`Change ${words}`}
          onClick={onChange}
        >
          Change
        </button>
      )}
      {onRemove && (
        <RemoveButton
          id={removeButtonId(id)}
          name={`${added ? 'Remove' : 'Leave out'} ${words}`}
          onClick={onRemove}
        />
      )}
    </li>
  );
}

/**
 * A line or step open to edit: its inputs in a card, headed by what the variant did to it so far
 * (nothing yet, changed, added), the way back, and what it was.
 */
export function ChangeCard({
  label,
  words,
  mark,
  was,
  note,
  children,
  onUndo,
  onClose,
  onRemove,
}: Omit<RowProps, 'id'> & {
  mark?: RowMark;
  /** The base's line or step in words, once it differs. */
  was?: ReactNode;
  /** Why it is marked, where its inputs do not say. */
  note?: ReactNode;
  /** The inputs. */
  children: ReactNode;
  /** Back to the base's; for a changed one. */
  onUndo?: () => void;
  /** Back to a row to read, keeping what is typed. */
  onClose?: () => void;
  onRemove?: () => void;
}) {
  return (
    <li className="change-card" aria-label={label}>
      <div className="change-card-head">
        {mark ? <RowBadge mark={mark} /> : <span className="muted small">No change yet</span>}
        <span className="change-card-actions">
          {onUndo && (
            <button
              type="button"
              className="button quiet"
              aria-label={`Undo the change to ${words}`}
              onClick={onUndo}
            >
              Undo
            </button>
          )}
          {onClose && (
            <button
              type="button"
              className="button quiet"
              aria-label={`Close ${words}`}
              onClick={onClose}
            >
              Close
            </button>
          )}
          {onRemove && <RemoveButton name={`Leave out ${words}`} onClick={onRemove} />}
        </span>
      </div>
      {children}
      {was !== undefined && <WasLine>{was}</WasLine>}
      {note && <p className="was-line">{note}</p>}
    </li>
  );
}

/** A line or step of the base the variant leaves out: struck through, with a way back. */
export function LeftOutRow({
  id,
  label,
  words,
  children,
  onRestore,
}: RowProps & { children: ReactNode; onRestore: () => void }) {
  return (
    <li className="change-row change-row-left-out" aria-label={label}>
      <del className="change-row-text">{children}</del>
      <RowBadge mark="left-out" />
      <button
        className="button"
        type="button"
        id={restoreButtonId(id)}
        aria-label={`Restore ${words}`}
        onClick={onRestore}
      >
        Restore
      </button>
    </li>
  );
}
