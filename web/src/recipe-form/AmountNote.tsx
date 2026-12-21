import { useEffect, useState } from 'react';
import type { QuantityReadingOut } from '../api/generated/recipeasy.schemas';

/** Asks the server what a line with this typed amount, in this unit, and no quantity would store. */
export type ReadQuantity = (
  text: string,
  subRecipe: boolean,
  unit: string | null,
) => Promise<QuantityReadingOut>;

/** How long typing must pause before the amount is read. */
export const READ_DELAY_MS = 300;

/** "3", "0.5", "0.333333": a stored number as the form writes one, without float noise. */
const formatAmount = (quantity: number) => String(Number(quantity.toPrecision(6)));

/**
 * A quiet note under a line's amount saying what the line will store ("= 3 g"), so the cook sees
 * the number behind text such as "1/2 tsp (3g)"; or that it stores no number ("a pinch"), so the
 * line will not scale; or why the server would refuse the text. An unchanged amount's number is
 * the one already known (stored, or the import's). An edited one is the server's own reading
 * (domain/ranges.py), in the line's unit, so the form never guesses how the backend reads numbers.
 */
export function AmountNote({
  text,
  subRecipe,
  unit,
  unitLabel,
  known,
  readQuantity,
}: {
  text: string;
  subRecipe: boolean;
  /** The line's unit, as it is sent. */
  unit: string | null;
  /** How the note names the unit ("g", "cup (US)"); null for a bare count. */
  unitLabel: string | null;
  /** The number that goes with the text while it is unchanged; undefined once it is edited. */
  known: number | null | undefined;
  readQuantity: ReadQuantity;
}) {
  // The last reading, with what it was read for: the same text reads differently in another unit.
  const [note, setNote] = useState<{
    text: string;
    subRecipe: boolean;
    unit: string | null;
    reading: QuantityReadingOut;
  } | null>(null);
  const trimmed = text.trim();
  const read = known === undefined && trimmed !== '';

  useEffect(() => {
    if (!read) return;
    let current = true;
    const timer = setTimeout(() => {
      readQuantity(trimmed, subRecipe, unit).then(
        (reading) => {
          if (current) setNote({ text: trimmed, subRecipe, unit, reading });
        },
        () => {}, // no note is better than a wrong one
      );
    }, READ_DELAY_MS);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [read, trimmed, subRecipe, unit, readQuantity]);

  const stores = (quantity: number) =>
    `= ${formatAmount(quantity)}${unitLabel === null ? '' : ` ${unitLabel}`}`;
  let message: string | null = null;
  if (known !== undefined) {
    message = known === null ? null : stores(known);
  } else if (
    // A note about text, or a unit, the user has since changed is out of date.
    read &&
    note?.text === trimmed &&
    note.subRecipe === subRecipe &&
    note.unit === unit
  ) {
    const { reading } = note;
    message =
      reading.problem !== null
        ? sentence(reading.problem)
        : reading.quantity === null
          ? 'No number here: the line will be saved without a quantity and will not scale.'
          : stores(reading.quantity);
  }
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
