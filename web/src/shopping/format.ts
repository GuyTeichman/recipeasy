import type {
  CombinedShoppingItemView,
  CombinedShoppingListView,
  NeedsReviewView,
  ShareView,
  ShoppingSourceView,
  SourcedAmountsView,
  Excluded,
  ShoppingAmountsView,
  ShoppingCategoryView,
  ShoppingItemView,
  ShoppingListView,
  ShoppingPartView,
  ShoppingTotalView,
  SubRecipeProblem,
} from '../api/generated/recipeasy.schemas';
import { formatFactor, itemSizeLabel, NOTE_LABELS, REGION_LABELS } from '../recipe/format';
import { variantTitle } from '../variant/changes';

/** The items under one top-level category, or the uncategorised (`category` null). */
export interface ItemGroup<T> {
  category: ShoppingCategoryView | null;
  items: T[];
}

/**
 * The items in their groups (#178). The server sends them in group order (by category name, the
 * uncategorised last, alphabetical inside each), so each run of one category is a group.
 */
export function groupItems<T extends { category: ShoppingCategoryView | null }>(
  items: readonly T[],
): ItemGroup<T>[] {
  const groups: ItemGroup<T>[] = [];
  for (const item of items) {
    const last = groups.at(-1);
    if (last !== undefined && last.category?.id === item.category?.id) last.items.push(item);
    else groups.push({ category: item.category, items: [item] });
  }
  return groups;
}

/** A group's heading; the uncategorised are "Other". */
export const groupLabel = (group: ItemGroup<unknown>): string => group.category?.name ?? 'Other';

/**
 * Item lines as plain text, each group under its heading and a blank line between groups; a list
 * with no categories at all is one list, with no heading.
 */
function groupedText<T extends { category: ShoppingCategoryView | null }>(
  items: readonly T[],
  line: (item: T) => string,
): string[] {
  const groups = groupItems(items);
  if (groups.every((group) => group.category === null)) return items.map((i) => `- ${line(i)}`);
  return groups.flatMap((group, index) => [
    ...(index > 0 ? [''] : []),
    `${groupLabel(group)}:`,
    ...group.items.map((i) => `- ${line(i)}`),
  ]);
}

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

function amountsText<A extends ShoppingAmountsView | SourcedAmountsView>(
  amounts: A,
  where: (part: A['others'][number]) => string = (part) => part.recipe_title,
  shares = '',
): string {
  return [
    // A total's note says why it is not in the chosen units ("No density recorded: shown as entered"),
    // or which of its eggs were taken as the kitchen's sizes.
    ...amounts.totals.map((t, index) => {
      const notes = [t.note && NOTE_LABELS[t.note], assumedText(t)].filter(Boolean);
      const text = notes.length > 0 ? `${totalText(t)} (${notes.join('; ')})` : totalText(t);
      // Where the totals come from, after the last of them: "475 g (Cake 375 g, Cookies 100 g)".
      return shares && index === amounts.totals.length - 1 ? `${text} (${shares})` : text;
    }),
    ...amounts.others.map((part) => `${partText(part)} (${where(part)}: ${excludedLabel(part)})`),
  ].join(' + ');
}

function isEmpty(amounts: ShoppingAmountsView | SourcedAmountsView): boolean {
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
    ...groupedText(list.items, itemText),
  ];
  if (list.flagged.length > 0) {
    lines.push('', 'Check:');
    lines.push(...list.flagged.map((f) => `- ${f.title}: ${PROBLEM_LABELS[f.problem]}`));
  }
  return lines.join('\n');
}

// --- a list across several recipes -----------------------------------------------------------------

/**
 * Each chosen recipe's name: its title, or a variant's own name ("Vegan cookies"), as its page has
 * it (#283). A variant's name is unique only among its base's variants, so where another chosen
 * recipe or variant goes by the same name, the variant is named with its base ("Cookies · Vegan").
 */
function sourceTitles(sources: ShoppingSourceView[]): string[] {
  const which = (source: ShoppingSourceView) => `${source.recipe_id}/${source.variant?.id ?? ''}`;
  const own = sources.map((source) => source.variant?.name ?? source.title);
  return sources.map((source, index) =>
    source.variant !== null &&
    sources.some((other, at) => own[at] === own[index] && which(other) !== which(source))
      ? variantTitle(source.title, source.variant.name)
      : own[index]!,
  );
}

/**
 * What each chosen recipe is called on the list: its name, or, for one chosen more than once, its
 * name and scale ("Cookies (0.5×)"), numbered when even that is the same ("Cookies (0.5×, #3)").
 */
export function sourceLabels(sources: ShoppingSourceView[]): string[] {
  const count = (labels: string[], label: string) => labels.filter((l) => l === label).length;
  const names = sourceTitles(sources);
  const scaled = sources.map((source, index) => {
    const name = names[index]!;
    return count(names, name) > 1 ? `${name} (${formatFactor(source.factor)})` : name;
  });
  return scaled.map((label, index) =>
    count(scaled, label) > 1 ? `${label.slice(0, -1)}, #${index + 1})` : label,
  );
}

/** A chosen recipe with its scale, as the list's heading names it: "Vegan cookies 2×". */
export function scaledSourceLabel(source: ShoppingSourceView, label: string): string {
  return source.factor === 1 ? label : `${label} ${formatFactor(source.factor)}`;
}

/**
 * Where an item's totals come from: "Cake 375 g, Cookies 100 g", or just "Cake" when only one
 * chosen recipe adds to them; empty when none does (its lines could not be added up).
 */
export function sharesText(
  shares: ShareView[],
  labels: string[],
  which: 'required' | 'optional',
): string {
  const adding = shares.filter((share) => share[which].length > 0);
  if (adding.length === 1) return labels[adding[0]!.source] ?? '';
  return (
    adding
      // The total says once that amount words are not scaled; each share need not say it again.
      .map(
        (share) =>
          `${labels[share.source]} ${share[which].map((t) => totalText({ ...t, not_scaled: false })).join(' + ')}`,
      )
      .join(', ')
  );
}

/** Where a line that is not added up comes from: "Cake", or "Cake › Sponge" from a sub-recipe. */
export function partSource(
  part: { recipe_title: string; source: number },
  sources: ShoppingSourceView[],
  labels: string[],
): string {
  const label = labels[part.source] ?? '';
  return sources[part.source]?.title === part.recipe_title
    ? label
    : `${label} › ${part.recipe_title}`;
}

/** One item of a list across several recipes as a line of plain text, with the shares of a shared total. */
export function combinedItemText(
  item: CombinedShoppingItemView,
  list: CombinedShoppingListView,
  labels: string[],
): string {
  const where = (part: { recipe_title: string; source: number }) =>
    partSource(part, list.sources, labels);
  // One recipe's share is the total itself: name the shares only when several add up.
  const shares = (which: 'required' | 'optional') => {
    const adding = item.by_source.filter((share) => share[which].length > 0);
    return adding.length > 1 ? sharesText(item.by_source, labels, which) : '';
  };
  const required = isEmpty(item.required)
    ? null
    : amountsText(item.required, where, shares('required'));
  const optional = isEmpty(item.optional)
    ? null
    : `optional: ${amountsText(item.optional, where, shares('optional'))}`;
  return `${item.name}: ${[required, optional].filter(Boolean).join('; ')}`;
}

/** A list across several recipes as plain text, to paste into a note or a message. */
export function combinedListText(list: CombinedShoppingListView): string {
  const labels = sourceLabels(list.sources);
  const named = list.sources.map((source, index) => scaledSourceLabel(source, labels[index]!));
  const lines = [
    `Shopping list: ${named.join(', ')}`,
    ...list.needs_review.map(
      (stale) =>
        `${needsReviewTitle(stale)} needs review: some of its changes no longer apply, so check the list.`,
    ),
    '',
    ...groupedText(list.items, (item) => combinedItemText(item, list, labels)),
  ];
  if (list.flagged.length > 0) {
    lines.push('', 'Check:');
    lines.push(
      ...list.flagged.map(
        (f) => `- ${labels[f.source]} › ${f.title}: ${PROBLEM_LABELS[f.problem]}`,
      ),
    );
  }
  return lines.join('\n');
}
