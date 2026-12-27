import type { DraftLine } from '../api/generated/recipeasy.schemas';
import { preciseMeasure } from './amountText';
import { type LineDraft, type LineItem, text } from './draft';

/**
 * The form's fields for a line as an import reads it, using `item`: a kept bracketed amount shown
 * in place of the text. How an import's lines join its review, and pasted lines the form (#426).
 */
export function formLine(line: DraftLine, item: LineItem | null): Omit<LineDraft, 'key'> {
  const precise = preciseMeasure(line);
  // Written in full, so the text reads back as exactly the number it is sent with.
  const quantityText = precise === null ? text(line.quantity_text) : String(precise);
  return {
    groupLabel: text(line.group_label),
    quantityText,
    // The import's number goes with its text while that is unchanged; with no number, the server
    // reads the text itself, and refuses what it cannot read rather than store no amount.
    ...(line.quantity_text && line.quantity !== null && line.quantity !== undefined
      ? { known: { quantityText, quantity: line.quantity, unit: line.unit ?? null } }
      : {}),
    unit: line.unit ?? null,
    itemSize: line.item_size ?? null,
    item,
    optional: line.optional ?? false,
    prepNote: text(line.prep_note),
  };
}
