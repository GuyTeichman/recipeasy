import { useEffect, useState } from 'react';
import type { QuantityReadingOut } from '../api/generated/recipeasy.schemas';
import { maybeTwoAmounts } from './draft';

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
 * A quiet note under a line's amount saying what the line will store ("= 3 g") where the text does
 * not say just that itself, so the cook sees the number behind text such as "1/2 tsp (3g)"; or that it stores no number ("a pinch"), so the
 * line will not scale; or why the server would refuse the text. An unchanged amount's number is
 * the one already known (stored, or the import's). An edited one is the server's own reading
 * (domain/ranges.py), in the line's unit, so the form never guesses how the backend reads numbers.
 *
 * "1 lb 2 oz" saved when only its first number was read is stored as 1 lb. The note says so, and offers
 * to read it again; nothing changes unless the cook does.
 */
export function AmountNote({
  text,
  subRecipe,
  unit,
  labelFor,
  asTyped,
  known,
  readQuantity,
  chooseUnit,
  readAgain,
  onRead,
  quiet = false,
  brief = false,
}: {
  text: string;
  subRecipe: boolean;
  /** The line's unit, as it is sent. */
  unit: string | null;
  /** How the note names a unit ("g", "cup (US)"); null for a bare count. */
  labelFor: (unit: string | null) => string | null;
  /** Whether the text already says this number, in the line's unit: then the note does not. */
  asTyped: (quantity: number) => boolean;
  /** The number that goes with the text while it is unchanged; undefined once it is edited. */
  known: number | null | undefined;
  readQuantity: ReadQuantity;
  /** Sets the line's unit: offered when the text names another unit than the line's ("200 g", no unit). */
  chooseUnit: (unit: string) => void;
  /** Lets the known number go, for the server to read the text: offered when it would read another. */
  readAgain: () => void;
  /** Told the number typed text that may hold two amounts gives. */
  onRead: (quantity: number) => void;
  /** Says nothing, while an error on the amount says it; a unit fix is still offered. */
  quiet?: boolean;
  /** Leaves out that text such as "a pinch" has no number, for a line only shown. */
  brief?: boolean;
}) {
  // The last reading, with what it was read for: the same text reads differently in another unit.
  const [note, setNote] = useState<{
    text: string;
    subRecipe: boolean;
    unit: string | null;
    reading: QuantityReadingOut;
  } | null>(null);
  const trimmed = text.trim();
  const read =
    trimmed !== '' && (known === undefined || (known !== null && maybeTwoAmounts(trimmed)));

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

  const unitLabel = labelFor(unit);
  const amount = (quantity: number) =>
    `${formatAmount(quantity)}${unitLabel === null ? '' : ` ${unitLabel}`}`;
  const stores = (quantity: number) => (asTyped(quantity) ? null : `= ${amount(quantity)}`);
  let message: string | null = null;
  let offered: string | null = null;
  let another: string | null = null; // what the text gives now, where that is not the known number
  // A note about text, or a unit, the user has since changed is out of date.
  const reading =
    read && note?.text === trimmed && note.subRecipe === subRecipe && note.unit === unit
      ? note.reading
      : null;
  const twoRead =
    known === undefined && maybeTwoAmounts(trimmed) ? (reading?.quantity ?? null) : null;
  // After the render that shows it, so it is added to the draft as it is then, not as it was asked.
  useEffect(() => {
    if (twoRead !== null) onRead(twoRead);
  }, [twoRead, onRead]);
  if (known !== undefined) {
    message = known === null ? null : stores(known);
    const now = reading?.quantity ?? null;
    if (known !== null && now !== null && formatAmount(now) !== formatAmount(known)) {
      message = `Read as ${amount(known)} when it was saved.`;
      another = amount(now);
    }
  } else if (reading !== null) {
    offered = reading.text_unit ?? null;
    message =
      reading.problem !== null
        ? sentence(reading.problem)
        : reading.quantity === null
          ? brief
            ? null
            : 'No number here: the line will be saved without a quantity and will not scale.'
          : stores(reading.quantity);
  }
  return (
    <>
      <span role="status" className="field-note">
        {quiet ? null : message}
      </span>
      {another !== null && (
        <button type="button" className="button quiet" onClick={readAgain}>
          Read as {trimmed} ({another})
        </button>
      )}
      {offered !== null && <UseUnit unit={offered} label={labelFor(offered)} choose={chooseUnit} />}
    </>
  );
}

/** The one-tap fix for text naming a unit the line is not in: "Use g as the unit". */
function UseUnit({
  unit,
  label,
  choose,
}: {
  unit: string;
  label: string | null;
  choose: (unit: string) => void;
}) {
  return (
    <button type="button" className="button quiet" onClick={() => choose(unit)}>
      Use {label ?? unit} as the unit
    </button>
  );
}

const sentence = (message: string) => {
  const capital = message.charAt(0).toUpperCase() + message.slice(1);
  return /[.!?]$/.test(capital) ? capital : `${capital}.`;
};
