import type { RecipeDraft } from '../recipe-form/draft';
import type { FieldNote } from '../recipe-form/formTools';
import { focusInput } from './focusInput';
import { activeMarks, markLabel, markText, type Review } from './review';

/**
 * The form's notes on the import's unsure fields, by path, each with "Mark as checked", and on the
 * region it inferred. A field the cook changed or checked has none.
 */
export function reviewNotes(
  review: Review,
  initial: RecipeDraft,
  current: RecipeDraft,
  checked: ReadonlySet<string>,
  markChecked: (paths: string[]) => void,
): Record<string, FieldNote> {
  const active = activeMarks(review.marks, initial, current, checked);
  const notes: Record<string, FieldNote> = {};
  // A line's amount and unit sit side by side, their notes stacked under both: the same words twice
  // read as one note doubled. When both are medium, the amount's note stands for both and checks
  // both. Never when low: an unread field is checked on its own, so one tap never vouches for two.
  const amountFor = (unitPath: string) => {
    const [section, key, field] = unitPath.split('.');
    const amount = `lines.${key}.quantity_text`;
    return section === 'lines' &&
      field === 'unit' &&
      active[unitPath] === 'medium' &&
      active[amount] === 'medium'
      ? amount
      : null;
  };
  for (const [path, level] of Object.entries(active)) {
    const [section, key = ''] = path.split('.');
    const nameUnsure = section === 'lines' && (review.lines[key]?.nameUnsure ?? false);
    const text = markText(path, level, nameUnsure);
    const amount = amountFor(path);
    if (amount !== null) {
      notes[path] = { text, shownWith: amount };
      continue;
    }
    const unit = `lines.${key}.unit`;
    const paths = section === 'lines' && amountFor(unit) === path ? [path, unit] : [path];
    const label =
      paths.length > 1
        ? `the amount and unit of ${markLabel(`lines.${key}`, current)}`
        : markLabel(path, current);
    notes[path] = {
      text,
      action: (
        <button
          type="button"
          className="link-button"
          aria-label={`Mark ${label} as checked`}
          onClick={() => {
            markChecked(paths);
            // The button goes with its note: focus moves to the input the note was about.
            focusInput(path);
          }}
        >
          Mark as checked
        </button>
      ),
    };
  }
  // The region the import inferred, while it stands: say what it was inferred from.
  if (
    initial.regionInferred &&
    current.region === initial.region &&
    current.regionInferred &&
    review.regionClues.length > 0
  ) {
    notes.region = { text: `Inferred by the import from: ${review.regionClues.join(', ')}.` };
  }
  return notes;
}
