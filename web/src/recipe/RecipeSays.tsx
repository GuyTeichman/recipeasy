import { type ReactNode, useId, useState } from 'react';
import type { LineView } from '../api/generated/recipeasy.schemas';
import { itemSizeLabel, REGION_LABELS } from './format';

/** "3 large (US) eggs", "300 g egg": a line before translation, at the scale and in the units shown. */
export function asWritten(line: LineView): string {
  const amount = line.text ?? line.quantity_text;
  const tag = line.region_tag && `(${REGION_LABELS[line.region_tag]})`;
  const sized = [itemSizeLabel(line.item_size), tag].filter(Boolean).join(' ');
  return [amount, sized, line.display_name ?? line.name ?? 'Unnamed'].filter(Boolean).join(' ');
}

/**
 * A line given in the kitchen's own eggs, "≈ 3 medium", as the ingredient list and the flow chart
 * show it (#345): `amount` is a button for where the line's amount goes, and `note` what the recipe
 * says, for under the line once the button is pressed. Hover shows it too, and a screen reader
 * reads it as the button's description; a tap, Enter or Space shows it in the line, since a phone
 * has no hover. It is the line before translation: the recipe's amount at the scale and in the units
 * shown, in the recipe's own sizes and region, nothing estimated (CLAUDE.md rule 7). Null for a line
 * that is not translated.
 */
export function useRecipeSays(line: LineView): { amount: ReactNode; note: ReactNode } | null {
  const [shown, setShown] = useState(false);
  const noteId = useId();
  const translation = line.translation;
  if (!translation) return null;
  const says = asWritten(line);
  const size = itemSizeLabel(translation.item_size);
  return {
    amount: (
      <>
        <button
          type="button"
          className="translation"
          dir="auto"
          title={`Recipe says: ${says}`}
          aria-expanded={shown}
          aria-controls={shown ? noteId : undefined}
          onClick={() => setShown(!shown)}
        >
          <span className="amount">≈ {translation.count_text}</span>
          {size && ` ${size}`}
        </button>{' '}
      </>
    ),
    note: shown && (
      <span id={noteId} className="line-note">
        Recipe says: <bdi>{says}</bdi>
      </span>
    ),
  };
}
