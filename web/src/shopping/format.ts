import type {
  CombinedShoppingItemView,
  CombinedShoppingListView,
  DisplayNote,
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
import { formatFactor, itemSizeLabel, REGION_LABELS } from '../recipe/format';
import { isolated, plural } from '../text';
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

/**
 * A total as a row's amount: what to buy, alone. A fraction of a whole item is the whole ones to buy
 * ("2" for 1½ lemons, "4 large" for ≈ 3½ eggs); what else `totalText` says goes in `totalNotes`.
 */
export function amountText(total: ShoppingTotalView): string {
  const { translation, buy_text: buy } = total;
  const bare = { ...total, weight_text: null, has_range: false, not_scaled: false };
  if (buy === null) {
    return totalText({
      ...bare,
      translation: translation && { ...translation, weight_text: '' },
    });
  }
  // A number of items to buy, so no longer "≈"; of the kitchen's own where it was given in those.
  const own = translation && { item_size: translation.item_size, region_tag: null };
  return totalText({ ...bare, ...own, text: buy, translation: null });
}

/**
 * What goes beside a row's amount: what the recipes need where that is not what to buy ("needs 1½"),
 * its weight, and what a cook should know about it. Why a total is not in the chosen units is told
 * once for the list (`footnotes`), but for an egg of unknown region, which is another egg.
 */
export function totalNotes(total: ShoppingTotalView): string[] {
  const needed = totalText({ ...total, not_scaled: false });
  const weight = total.translation ? total.translation.weight_text : total.weight_text;
  return [
    ...(total.buy_text !== null
      ? [`needs ${needed}`]
      : [
          // Bought as the number shown, so say that it is short: "2" for 2.1.
          total.needs_over
            ? `needs a little over ${totalText({ ...total, has_range: false, not_scaled: false })}`
            : weight,
          total.has_range && 'the most needed, from a range',
        ]),
    total.not_scaled && 'not scaled',
    total.note === 'region_unknown' && 'region unknown',
    assumedText(total),
  ].filter((note) => typeof note === 'string' && note !== '') as string[];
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

/** What an item of either list comes to. */
export interface Amounted {
  required: ShoppingAmountsView | SourcedAmountsView;
  optional: ShoppingAmountsView | SourcedAmountsView;
}

/** The parts of an item that its row is made from. */
type Item = Amounted & Pick<ShoppingItemView, 'name'>;
type Amounts = Item['required'];
type Part = Amounts['others'][number];

const isEmpty = (amounts: Amounts) => amounts.totals.length === 0 && amounts.others.length === 0;

/** Whether a line's amount was typed but how much of it is needed is unknown: never shown as an amount to buy. */
const unknownAmount = (part: Part) => part.excluded === 'sub_recipe_amount_unknown';

const unique = (texts: string[]) => [...new Set(texts)];

/** An item's amount to buy, and what goes beside it. */
function rowText(amounts: Amounts): { amount: string; notes: string[] } {
  const typed = amounts.others.filter((part) => !unknownAmount(part));
  const unknown = amounts.others.filter(unknownAmount);
  const asWritten = unique(unknown.map(partText).filter(Boolean)).map(
    (text) => `${text} as written`,
  );
  if (amounts.totals.length > 0) {
    return {
      amount: amounts.totals.map(amountText).join(' + '),
      notes: unique([
        ...amounts.totals.flatMap(totalNotes),
        ...typed.map((part) => `+ ${partText(part) || 'some, no amount given'}`),
        ...(unknown.length > 0 ? ['+ an unknown amount', ...asWritten] : []),
      ]),
    };
  }
  const words = unique(typed.map((part) => partText(part) || 'no amount given'));
  return {
    amount: [...words, ...(unknown.length > 0 ? ['amount unknown'] : [])].join(' + '),
    notes: asWritten,
  };
}

/** What an item's row says to buy, as one text to tell whether it still says the same; not to show. */
export function toBuy({ required, optional }: Amounted): string {
  return [required, optional]
    .map(({ totals, others }) => [...totals.map(amountText), others.length].join(' + '))
    .join(' | ');
}

/**
 * An item's row: the amount to buy, and its notes. Optional amounts are never added in: they are a
 * note of their own, or, of an item only optional lines ask for, the amount, said to be optional.
 */
export function itemRow(
  item: Item,
  sharesOf: (which: 'required' | 'optional') => string = () => '',
): { amount: string; notes: string[] } {
  const optional = rowText(item.optional);
  const withShares = (notes: string[], which: 'required' | 'optional') =>
    [...notes, sharesOf(which)].filter(Boolean);
  if (isEmpty(item.required)) {
    return {
      amount: optional.amount,
      notes: ['optional', ...withShares(optional.notes, 'optional')],
    };
  }
  const required = rowText(item.required);
  const beside = withShares(optional.notes, 'optional');
  return {
    amount: required.amount,
    notes: [
      ...withShares(required.notes, 'required'),
      ...(isEmpty(item.optional)
        ? []
        : [`optional: ${optional.amount}${beside.length > 0 ? ` (${beside.join('; ')})` : ''}`]),
    ],
  };
}

const FOOTNOTES: Record<DisplayNote, string> = {
  missing_density: 'Shown as entered, with no density recorded',
  missing_weight_per_item: 'Shown as entered, with no weight per item recorded',
  region_unknown: "Shown as entered, as the weight depends on the recipe's region",
  unreadable_range: 'A range could not be read, so this is the most you will need',
};

/**
 * What the amounts of a list need said once, each with the items it is about: why some are not in
 * the chosen units, and what is rounded up to whole items.
 */
export function footnotes(items: readonly Item[]): string[] {
  const totals = (item: Item) => [...item.required.totals, ...item.optional.totals];
  const reasons = (Object.keys(FOOTNOTES) as DisplayNote[]).flatMap((note) => {
    const names = items.filter((item) => totals(item).some((total) => total.note === note));
    if (names.length === 0) return [];
    return [`${FOOTNOTES[note]}: ${names.map((item) => isolated(item.name)).join(', ')}.`];
  });
  const rounded = items.some((item) => totals(item).some((total) => total.buy_text !== null));
  return [
    // "Some": 2.1 lemons, shown as "2", are 2 to buy, and "1½ cans" stays as it is.
    ...(rounded
      ? ['Some amounts are rounded up to whole items, with what is needed beside them.']
      : []),
    ...reasons,
  ];
}

/** One item as a line of plain text: "Butter: 563 g", "Lemon: 2 (needs 1½)". */
export function itemText(
  item: Item,
  sharesOf?: (which: 'required' | 'optional') => string,
): string {
  const { amount, notes } = itemRow(item, sharesOf);
  return `${item.name}: ${amount}${notes.length > 0 ? ` (${notes.join('; ')})` : ''}`;
}

/** The items of a list as plain text, under their headings, then what the amounts need said. */
function itemsText<T extends Item & { category: ShoppingCategoryView | null }>(
  items: readonly T[],
  line: (item: T) => string,
): string[] {
  // Nothing to say about buying: the rest may be ticked, at home, or unknown (rule 7).
  if (items.length === 0) return ['Nothing left on the list.'];
  const said = footnotes(items);
  return [...groupedText(items, line), ...(said.length > 0 ? ['', ...said] : [])];
}

/** What is left out as probably at home, by name: whoever shops with the text may know better. */
function atHomeText(items: readonly Item[]): string[] {
  if (items.length === 0) return [];
  return ['', `Not listed, probably at home: ${items.map((item) => item.name).join(', ')}`];
}

/** The whole list as plain text, `atHome` named at the end, to paste into a note or a message. */
export function listText(
  list: ShoppingListView,
  title: string,
  atHome: readonly Item[] = [],
): string {
  const scaled = list.factor === 1 ? '' : ` (${formatFactor(list.factor)})`;
  const lines = [
    `Shopping list: ${title}${scaled}`,
    // A variant with stale operations resolves without them: the list may not be what the cook meant.
    ...list.needs_review.map(
      (stale) =>
        `${needsReviewTitle(stale)} needs review: some of its changes no longer apply, so check the list.`,
    ),
    '',
    ...itemsText(list.items, (item) => itemText(item)),
  ];
  if (list.flagged.length > 0) {
    lines.push('', 'Check:');
    lines.push(...list.flagged.map((f) => `- ${f.title}: ${PROBLEM_LABELS[f.problem]}`));
  }
  return [...lines, ...atHomeText(atHome)].join('\n');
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

/** "For 1 recipe", "For 3 recipes". */
export const forRecipes = (count: number): string => `For ${plural(count, 'recipe')}`;

/** Where an item comes from, one line for each recipe: what its own lines come to. */
export interface SourceLine {
  label: string;
  text: string;
}

/** An unsummed line as told apart from its item's totals: "to taste (no amount given, in Sauce)". */
function unsummedText(part: Part, inRecipe: string, optional: boolean): string {
  const place = part.recipe_title === inRecipe ? '' : `, in ${isolated(part.recipe_title)}`;
  const amount = partText(part);
  const why = `${excludedLabel(part)}${place}`;
  return `${optional ? 'optional ' : ''}${amount ? `${amount} (${why})` : why}`;
}

/** What each chosen recipe with an item asks of it, its unsummed lines with why. */
export function sourceLines(
  item: CombinedShoppingItemView,
  sources: ShoppingSourceView[],
  labels: string[],
): SourceLine[] {
  return item.by_source.map((share) => {
    const own = (amounts: SourcedAmountsView, optional: boolean) =>
      amounts.others
        .filter((part) => part.source === share.source)
        .map((part) => unsummedText(part, sources[share.source]?.title ?? '', optional));
    return {
      label: labels[share.source] ?? '',
      text: [
        ...share.required.map(totalText),
        ...own(item.required, false),
        ...share.optional.map((total) => `optional ${totalText(total)}`),
        ...own(item.optional, true),
      ].join(' + '),
    };
  });
}

/** The lines of one recipe's item that are not added up, each by the recipe or sub-recipe it is in. */
export function unsummedLines(item: Item): SourceLine[] {
  return ([item.required, item.optional] as const).flatMap((amounts) =>
    amounts.others.map((part) => ({
      label: part.recipe_title,
      text: unsummedText(part, part.recipe_title, amounts === item.optional),
    })),
  );
}

/** One item of a list across several recipes as a line of plain text, with the shares of a shared total. */
export function combinedItemText(item: CombinedShoppingItemView, labels: string[]): string {
  // One recipe's share is the total itself: name the shares only when several add up.
  return itemText(item, (which) =>
    item.by_source.filter((share) => share[which].length > 0).length > 1
      ? sharesText(item.by_source, labels, which)
      : '',
  );
}

/** A list across several recipes as plain text, to paste into a note or a message. */
export function combinedListText(
  list: CombinedShoppingListView,
  atHome: readonly Item[] = [],
): string {
  const labels = sourceLabels(list.sources);
  const named = list.sources.map((source, index) => scaledSourceLabel(source, labels[index]!));
  const lines = [
    `Shopping list: ${named.join(', ')}`,
    ...list.needs_review.map(
      (stale) =>
        `${needsReviewTitle(stale)} needs review: some of its changes no longer apply, so check the list.`,
    ),
    '',
    ...itemsText(list.items, (item) => combinedItemText(item, labels)),
  ];
  if (list.flagged.length > 0) {
    lines.push('', 'Check:');
    lines.push(
      ...list.flagged.map(
        (f) => `- ${labels[f.source]} › ${f.title}: ${PROBLEM_LABELS[f.problem]}`,
      ),
    );
  }
  return [...lines, ...atHomeText(atHome)].join('\n');
}
