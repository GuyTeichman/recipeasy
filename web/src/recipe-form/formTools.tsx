import type { ReactNode } from 'react';
import type { FieldErrors, RecipeDraft } from './draft';

/** An input's id for an error path: "lines.new-3.quantity_text" -> "f-lines-new-3-quantity_text". */
export const inputId = (path: string) => `f-${path.replace(/\./g, '-')}`;

/** A note on an input: words that describe it, and a control to act on the note. */
export interface FieldNote {
  text: ReactNode;
  action?: ReactNode;
  /** A small guess, for a look: a dot and a few plain words, not a box. */
  guess?: true;
}

/** An input's own attributes: its id, and what marks it invalid and described. */
export interface InputProps {
  id: string;
  /** What is typed in Hebrew or Arabic reads, and is laid out, from the right. */
  dir: 'auto';
  'aria-invalid'?: true;
  'aria-describedby'?: string;
}

/** How the form's sections show an input's error and note, all by its path. */
export interface FieldTools {
  errors: FieldErrors;
  field: (path: string) => InputProps;
  /** The ids that describe an input: its error, then its note. */
  describedBy: (path: string) => string | undefined;
  noteFor: (path: string) => ReactNode;
  /** Whether an input has a note. */
  noted: (path: string) => boolean;
  /** Under an input: its error, then its note. */
  errorFor: (path: string) => ReactNode;
  /** An item's errors that have no input of their own: on the item itself, or on a field not shown. */
  itemErrors: (section: ItemSection, key: string) => ReactNode;
}

/** What every section of the form works with: the draft, changing it, and its errors and notes. */
export interface FormTools extends FieldTools {
  draft: RecipeDraft;
  /**
   * Change the draft and clear the errors of the paths it touches: a path clears its own error and
   * those below it by whole segments ("lines.k" clears "lines.k.unit", never "lines.k2").
   */
  update: (next: RecipeDraft, ...paths: string[]) => void;
  /** The draft as it is now, for a change that comes after a wait (an ingredient just created). */
  latest: () => RecipeDraft;
  /** Focus the element with this id once the change being made is on the page. */
  focusNext: (id: string) => void;
  /** Remove an item and send focus to the next one, else the previous one, else the Add button. */
  removeItem: (section: 'lines' | 'steps' | 'tags', index: number, next: RecipeDraft) => void;
  /** Move a line or step, keeping focus on the button that moved it. */
  move: (section: 'lines' | 'steps', index: number, delta: number, key: string) => void;
}

/** Item fields shown beside their input; any other error on an item is shown at the foot of the item. */
export type ItemSection = 'lines' | 'steps' | 'tags' | 'extra_yields';
const SHOWN_FIELDS: Record<ItemSection, string[]> = {
  lines: ['quantity_text', 'unit', 'item', 'item_size', 'group_label', 'prep_note'],
  steps: ['text', 'duration_s', 'temperature', 'input_lines', 'input_steps'],
  tags: ['name'],
  extra_yields: ['quantity', 'unit', 'note', 'tin'],
};

/** Whether an item's field has an input of its own; a step's portions do ("portion.<input key>"). */
function shownField(section: ItemSection, field: string): boolean {
  return (
    SHOWN_FIELDS[section].includes(field) || (section === 'steps' && field.startsWith('portion.'))
  );
}

/** The tools for the errors and notes the form has now. */
export function fieldTools(
  errors: FieldErrors,
  fieldNotes: Readonly<Record<string, FieldNote>>,
): FieldTools {
  const describedBy = (path: string) =>
    [path in errors && `${inputId(path)}-error`, path in fieldNotes && `${inputId(path)}-note`]
      .filter(Boolean)
      .join(' ') || undefined;
  const field = (path: string): InputProps => ({
    id: inputId(path),
    dir: 'auto',
    'aria-invalid': path in errors || undefined,
    'aria-describedby': describedBy(path),
  });
  const noteFor = (path: string) => {
    const note = fieldNotes[path];
    if (note === undefined) return null;
    if (note.guess)
      return (
        <span id={`${inputId(path)}-note`} className="guess-note">
          <span className="guess-dot" aria-hidden="true" />
          {note.text}
        </span>
      );
    return (
      <div className="review-note notice notice-warning">
        <span id={`${inputId(path)}-note`}>{note.text}</span>
        {note.action}
      </div>
    );
  };
  const errorFor = (path: string) => (
    <>
      {errors[path] && (
        <span id={`${inputId(path)}-error`} className="field-error">
          {errors[path]}
        </span>
      )}
      {noteFor(path)}
    </>
  );
  const itemErrors = (section: ItemSection, key: string) => {
    const path = `${section}.${key}`;
    const messages = Object.entries(errors)
      .filter(
        ([p]) =>
          p === path ||
          (p.startsWith(`${path}.`) && !shownField(section, p.slice(path.length + 1))),
      )
      .map(([, message]) => message);
    return messages.length > 0 ? (
      <span id={`${inputId(path)}-item-error`} className="field-error item-error" tabIndex={-1}>
        {messages.join(' ')}
      </span>
    ) : null;
  };

  const noted = (path: string) => path in fieldNotes;

  return { errors, field, describedBy, noteFor, noted, errorFor, itemErrors };
}
