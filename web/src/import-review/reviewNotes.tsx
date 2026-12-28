import type { RecipeDraft } from '../recipe-form/draft';
import type { FieldNote } from '../recipe-form/formTools';
import { focusInput } from './focusInput';
import { type Facts, fieldQuestions, guessedFields, lineGuesses, lineQuestions } from './questions';
import { activeMarks, markLabel, unreadText, type Review } from './review';
import { isolated } from '../text';

/**
 * The notes of the review that asks only what it must (#376): a box on each field written and not read,
 * to fill in or keep, and a dot on each read with a small guess. The questions on a line are its own
 * (`ReviewLine`); only its guesses are said here, under its inputs.
 */
export function questionNotes(
  current: RecipeDraft,
  facts: Facts,
  byModel: boolean,
  keep: (paths: readonly string[]) => void,
): Record<string, FieldNote> {
  const notes: Record<string, FieldNote> = {};
  for (const path of fieldQuestions(current, facts)) {
    notes[path] = {
      text: 'This is in the original, but could not be read surely.',
      action: (
        <button
          type="button"
          className="button quiet"
          aria-label={`Keep ${markLabel(path, current)} as it is`}
          onClick={() => {
            keep([path]);
            // The button goes with its note: focus moves to the input the note was about.
            focusInput(path);
          }}
        >
          Keep it as it is
        </button>
      ),
    };
  }
  for (const path of guessedFields(current, facts, byModel)) {
    notes[path] = { text: 'Read with a small guess.', guess: true };
  }
  for (const line of current.lines) {
    for (const { path, text } of lineGuesses(line, facts)) notes[path] = { text, guess: true };
    // Behind "⋯", which a note on it holds open.
    for (const question of lineQuestions(line, facts)) {
      if (question.kind === 'unread' && question.field === 'item_size')
        notes[question.paths[0]!] = { text: 'Not read from the original.', guess: true };
    }
  }
  // The region the import inferred, while it stands: say what it was inferred from.
  const { initial, review } = facts;
  if (
    initial.regionInferred &&
    current.region === initial.region &&
    current.regionInferred &&
    review.regionClues.length > 0
  ) {
    const clues = review.regionClues.map(isolated).join(', ');
    notes.region = { text: `Inferred by the import from: ${clues}.`, guess: true };
  }
  return notes;
}

/**
 * The notes of a variant's own editor, whose marks are only the fields the import could not read, by
 * path, each with "Mark as checked". A field the cook changed or checked has none.
 */
export function reviewNotes(
  review: Review,
  initial: RecipeDraft,
  current: RecipeDraft,
  checked: ReadonlySet<string>,
  markChecked: (paths: string[]) => void,
): Record<string, FieldNote> {
  return Object.fromEntries(
    Object.keys(activeMarks(review.marks, initial, current, checked)).map((path) => [
      path,
      {
        text: unreadText(path),
        action: (
          <button
            type="button"
            className="button quiet"
            aria-label={`Mark ${markLabel(path, current)} as checked`}
            onClick={() => {
              markChecked([path]);
              // The button goes with its note: focus moves to the input the note was about.
              focusInput(path);
            }}
          >
            Mark as checked
          </button>
        ),
      },
    ]),
  );
}
