/**
 * Quantity checks on the import review (#143): what to send the server, and what its hints say. A
 * hint is words for the cook to check against the original, never a correction: nothing here
 * changes a line, and a suggested unit is a question, not a button (rule 7).
 */
import type {
  QuantityCheckIn,
  QuantityCheckOut,
  QuantityHintOut,
  UnitOut,
} from '../api/generated/recipeasy.schemas';
import { type RecipeDraft, textUnchanged } from '../recipe-form/draft';

/** How long editing must pause before the amounts are checked again. */
export const CHECK_DELAY_MS = 400;

/**
 * The draft's ingredient lines as the check reads them. A retyped amount goes as its text, which
 * the server reads as saving would; an unchanged one goes with the import's number.
 */
export function checkRequest(draft: RecipeDraft): QuantityCheckIn {
  return {
    region: draft.region,
    lines: draft.lines.flatMap((line) =>
      line.item?.kind === 'ingredient'
        ? [
            {
              key: line.key,
              ingredient_id: line.item.id,
              quantity: textUnchanged(line) ? (line.known?.quantity ?? null) : null,
              quantity_text: line.quantityText.trim() === '' ? null : line.quantityText,
              unit: line.unit,
              item_size: line.itemSize,
            },
          ]
        : [],
    ),
  };
}

/** A share of the flour weight as a percentage: one decimal below 10 %, whole above ("5.5 %", "88 %"). */
export function percent(share: number): string {
  const value = share * 100;
  const text = value < 10 ? value.toFixed(1).replace(/\.0$/, '') : String(Math.round(value));
  return `${text} %`;
}

/** What recipes usually use: "0.9–1.8 %", or "up to 2.5 %". */
export function typicalText(hint: QuantityHintOut): string {
  return hint.typical_low === null
    ? `up to ${percent(hint.typical_high)}`
    : `${percent(hint.typical_low).replace(' %', '')}–${percent(hint.typical_high)}`;
}

const FRACTIONS: Record<string, string> = { '0.25': '¼', '0.5': '½', '0.75': '¾' };

function amountText(quantity: number): string {
  const whole = Math.floor(quantity);
  const fraction = FRACTIONS[String(Math.round((quantity - whole) * 100) / 100)];
  if (fraction !== undefined) return whole === 0 ? fraction : `${whole}${fraction}`;
  return String(Math.round(quantity * 100) / 100);
}

/** A unit as a sentence names it: a US measure by its bare name ("tsp"), others by their label. */
function unitText(name: string, units: readonly UnitOut[]): string {
  if (name.startsWith('us_')) return name.slice(3).replace(/_/g, ' ');
  return units.find((unit) => unit.name === name)?.label ?? name;
}

/**
 * The hint's words for a line: what was measured and what is typical. `ingredientName` names the
 * hint's ingredient. A hint on two or more lines says the flour may be what is wrong.
 */
export function hintText(hint: QuantityHintOut, ingredientName: string): string {
  if (hint.keys.length > 1) {
    return `${ingredientName} is ${percent(hint.share)} of the flour weight. Check these amounts.`;
  }
  return `${ingredientName} here is ${percent(hint.share)} of the flour weight; recipes usually use ${typicalText(hint)}.`;
}

/** The likely slip as a question ("Did the source mean 1 tsp?"), or null when no smaller unit fits. */
export function suggestionText(hint: QuantityHintOut, units: readonly UnitOut[]): string | null {
  const suggestion = hint.suggestion;
  if (suggestion === null) return null;
  return `Did the source mean ${amountText(suggestion.quantity)} ${unitText(suggestion.unit, units)}?`;
}

/** A check's answer, with the request it answers: a line edited since is not judged by it. */
export interface CheckState {
  sent: QuantityCheckIn;
  result: QuantityCheckOut;
}

/** Each line of a request, as it was judged, by key. */
const sentLines = (request: QuantityCheckIn) =>
  new Map(request.lines.map((line) => [line.key, JSON.stringify(line)]));

/**
 * What the current draft would send for each line, by key: compared with what was sent, it says
 * which lines the answer still describes, and keys a dismissal to the amount the cook vouched for.
 */
export const currentLines = (draft: RecipeDraft) => sentLines(checkRequest(draft));

/** Whether every line a hint names is still as it was when it was judged (or a stale hint would stay up). */
function fresh(state: CheckState, now: ReadonlyMap<string, string>, keys: readonly string[]) {
  const then = sentLines(state.sent);
  return keys.every((key) => now.has(key) && now.get(key) === then.get(key));
}

/**
 * What a dismissal is keyed by: the line and what it holds. "Looks right" vouches for that amount
 * only, so a retyped amount is judged again.
 */
export const dismissKey = (hint: QuantityHintOut, now: ReadonlyMap<string, string>): string =>
  `${hint.keys[0]}:${now.get(hint.keys[0] ?? '') ?? ''}`;

/** The hints still shown: on lines unchanged since they were judged, and not dismissed for what they hold. */
export function openHints(
  state: CheckState | null,
  draft: RecipeDraft,
  dismissed: Pick<ReadonlySet<string>, 'has'>,
): QuantityHintOut[] {
  if (state === null) return [];
  const now = currentLines(draft);
  return state.result.hints.filter(
    (hint) => fresh(state, now, hint.keys) && !dismissed.has(dismissKey(hint, now)),
  );
}

/** The lines with an amount the check could not weigh, still as they were when it was asked. */
export function unweighedLines(state: CheckState | null, draft: RecipeDraft): string[] {
  if (state === null) return [];
  const now = currentLines(draft);
  return state.result.unweighed.filter((key) => fresh(state, now, [key]));
}

export const UNWEIGHED_TEXT =
  'Amount not checked: its weight is unknown (a unit or density is missing), so it could not be compared with the flour.';

/**
 * The review's summary of the check: how many amounts to check or could not be checked, or that none
 * were checked and why. Null when there is nothing to say: no answer yet, or nothing to report.
 */
export function checkSummary(
  result: QuantityCheckOut | null,
  open: readonly QuantityHintOut[],
  unweighed = 0,
): string | null {
  if (result === null) return null;
  const unchecked = uncheckedSummary(result, unweighed);
  if (result.not_checked_reason !== null || open.length === 0) return unchecked;
  const hints = open.length === 1 ? '1 amount to check.' : `${open.length} amounts to check.`;
  return unchecked === null ? hints : `${hints} ${unchecked}`;
}

/** Of the summary, only what could not be checked, and why; null when all could. */
export function uncheckedSummary(
  result: QuantityCheckOut | null,
  unweighed: number,
): string | null {
  if (result === null) return null;
  if (result.not_checked_reason === 'no_flour') return 'Amounts not checked: no flour weight.';
  if (result.not_checked_reason === 'flour_weight_unknown') {
    return 'Amounts not checked: the flour’s weight is unknown (its unit or density is missing).';
  }
  if (unweighed === 0) return null;
  return unweighed === 1
    ? '1 amount not checked: its weight is unknown.'
    : `${unweighed} amounts not checked: their weight is unknown.`;
}
