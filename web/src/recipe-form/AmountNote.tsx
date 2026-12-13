import { useEffect, useState } from 'react';
import type { QuantityReadingOut } from '../api/generated/recipeasy.schemas';

/** Asks the server what a line with this typed amount (and no quantity) would store. */
export type ReadQuantity = (text: string, subRecipe: boolean) => Promise<QuantityReadingOut>;

/** How long typing must pause before the amount is read. */
export const READ_DELAY_MS = 300;

/**
 * A note under an edited amount when the server would store no number for it ("a pinch", "2 to
 * about 3"), so the line will no longer scale; or the reason it would refuse the text. The reading
 * is the server's own (domain/ranges.py), so the form never guesses how the backend reads numbers.
 */
export function AmountNote({
  text,
  subRecipe,
  readQuantity,
}: {
  text: string;
  subRecipe: boolean;
  readQuantity: ReadQuantity;
}) {
  // The last reading, with what it was read for: the same text reads differently on a sub-recipe line.
  const [note, setNote] = useState<{
    text: string;
    subRecipe: boolean;
    message: string | null;
  } | null>(null);
  const trimmed = text.trim();

  useEffect(() => {
    if (trimmed === '') return;
    let current = true;
    const timer = setTimeout(() => {
      readQuantity(trimmed, subRecipe).then(
        (reading) => {
          if (!current) return;
          const message =
            reading.problem !== null
              ? `${sentence(reading.problem)}`
              : reading.quantity === null
                ? 'No number here: the line will be saved without a quantity and will not scale.'
                : null;
          setNote({ text: trimmed, subRecipe, message });
        },
        () => {}, // no note is better than a wrong one
      );
    }, READ_DELAY_MS);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [trimmed, subRecipe, readQuantity]);

  // A note about text the user has since changed is out of date.
  const message =
    trimmed !== '' && note?.text === trimmed && note.subRecipe === subRecipe ? note.message : null;
  return (
    <span role="status" className="field-note">
      {message}
    </span>
  );
}

const sentence = (message: string) => {
  const capital = message.charAt(0).toUpperCase() + message.slice(1);
  return /[.!?]$/.test(capital) ? capital : `${capital}.`;
};
