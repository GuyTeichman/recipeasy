import type {
  NeedsReviewView,
  Excluded,
  ShoppingAmountsView,
  ShoppingItemView,
  ShoppingListView,
  ShoppingPartView,
  ShoppingTotalView,
  SubRecipeProblem,
} from '../api/generated/recipeasy.schemas';
import { formatFactor, itemSizeLabel, NOTE_LABELS, REGION_LABELS } from '../recipe/format';
import { variantTitle } from '../variant/changes';

/** Why a line is listed beside a total instead of added to it, in a few words. */
export const EXCLUDED_LABELS: Record<Excluded, string> = {
  unmeasured: 'no amount given',
  sub_recipe_amount_unknown: 'as written: how much of its recipe is needed is unknown',
};

/** Why a part is not added up. */
export function excludedLabel(part: ShoppingPartView): string {
  return EXCLUDED_LABELS[part.excluded];
}

/** A variant's title as the pages show it: "Sponge · Oily". */
export function needsReviewTitle(stale: NeedsReviewView): string {
  return variantTitle(stale.recipe_title, stale.variant_name);
}

/** Why a sub-recipe is flagged on the list. */
export const PROBLEM_LABELS: Record<SubRecipeProblem, string> = {
  amount_unknown:
    'how much of it is needed could not be worked out: its ingredients are listed as written, not added up',
  no_lines: 'it has no ingredients listed, so what it needs is unknown',
};

/**
 * A total as a cook reads it: "563 g", "6 large (300 g)", "≈ 5 large (300 g)" or "≈ 1½ medium (75 g)"
 * in the kitchen's own eggs, "up to 6 large (300 g)" when a part is a range counted at its high end,
 * a count with no weight alone ("7½"), a free-text unit ("6 cans"), and amount words as written at
 * any scale: "2 pinches (not scaled)".
 */
export function totalText(total: ShoppingTotalView): string {
  const translated = total.translation;
  const amount = translated ? `≈ ${translated.count_text}` : total.text;
  const size = itemSizeLabel(translated ? translated.item_size : total.item_size);
  // A count from another region than the kitchen's, left as summed: "6 large (US)".
  const tag = !translated && total.region_tag ? `(${REGION_LABELS[total.region_tag]})` : null;
  const weight = translated ? translated.weight_text : total.weight_text;
  return [
    total.has_range && 'up to',
    amount,
    size,
    tag,
    weight && `(${weight})`,
    total.not_scaled && '(not scaled)',
  ]
    .filter(Boolean)
    .join(' ');
}

/** What a translated total says before translation, "6 large (US) (300 g)"; null for any other. */
export function untranslatedText(total: ShoppingTotalView): string | null {
  if (!total.translation) return null;
  return totalText({ ...total, translation: null });
}

/**
 * Eggs of recipes with no region that a total took as the kitchen's own sizes, said so the cook can
 * check: "2 assumed to be EU/UK sizes"; null when none were.
 */
export function assumedText(total: ShoppingTotalView): string | null {
  if (!total.assumed) return null;
  return `${total.assumed.text} assumed to be ${REGION_LABELS[total.assumed.region]} sizes`;
}

/** A line that is not added up, as the recipe view shows its amount: "2 cans", "to taste", "2 large". */
export function partText(part: ShoppingPartView): string {
  const amount = part.text ?? part.quantity_text ?? '';
  const size = itemSizeLabel(part.item_size);
  return [amount, size, part.weight_text && `(${part.weight_text})`].filter(Boolean).join(' ');
}

function amountsText(amounts: ShoppingAmountsView): string {
  return [
    // A total's note says why it is not in the chosen units ("No density recorded: shown as entered"),
    // or which of its eggs were taken as the kitchen's sizes.
    ...amounts.totals.map((t) => {
      const notes = [t.note && NOTE_LABELS[t.note], assumedText(t)].filter(Boolean);
      return notes.length > 0 ? `${totalText(t)} (${notes.join('; ')})` : totalText(t);
    }),
    ...amounts.others.map(
      (part) => `${partText(part)} (${part.recipe_title}: ${excludedLabel(part)})`,
    ),
  ].join(' + ');
}

function isEmpty(amounts: ShoppingAmountsView): boolean {
  return amounts.totals.length === 0 && amounts.others.length === 0;
}

/** One item as a line of plain text: "Butter: 563 g", "Hazelnuts: 40 g; optional: 100 g". */
export function itemText(item: ShoppingItemView): string {
  const required = isEmpty(item.required) ? null : amountsText(item.required);
  const optional = isEmpty(item.optional) ? null : `optional: ${amountsText(item.optional)}`;
  return `${item.name}: ${[required, optional].filter(Boolean).join('; ')}`;
}

/** The whole list as plain text, to paste into a note or a message. */
export function listText(list: ShoppingListView, title: string): string {
  const scaled = list.factor === 1 ? '' : ` (${formatFactor(list.factor)})`;
  const lines = [
    `Shopping list: ${title}${scaled}`,
    // A variant with stale operations resolves without them: the list may not be what the cook meant.
    ...list.needs_review.map(
      (stale) =>
        `${needsReviewTitle(stale)} needs review: some of its changes no longer apply, so check the list.`,
    ),
    '',
    ...list.items.map((i) => `- ${itemText(i)}`),
  ];
  if (list.flagged.length > 0) {
    lines.push('', 'Check:');
    lines.push(...list.flagged.map((f) => `- ${f.title}: ${PROBLEM_LABELS[f.problem]}`));
  }
  return lines.join('\n');
}
