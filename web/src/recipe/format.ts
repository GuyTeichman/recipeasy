import type {
  DisplayNote,
  DisplayPreference,
  FlagReason,
  LineView,
  LineViewItemSize,
  PortionView,
  StepViewTemperatureUnit,
} from '../api/generated/recipeasy.schemas';
import { isolated } from '../text';
import type { Scale } from './scale';

// Quantities, scaling and units arrive from the backend already formatted (the view endpoint);
// this module only words things that are not quantities: durations, labels, grouping.

/** "45 min", "1 h 30 min", "2 d 3 h": seconds rounded to whole minutes; "<1 min" for a few seconds. */
export function formatDuration(seconds: number): string {
  if (seconds > 0 && seconds < 30) return '<1 min';
  const totalMinutes = Math.round(seconds / 60);
  const days = Math.floor(totalMinutes / (24 * 60));
  const hours = Math.floor((totalMinutes % (24 * 60)) / 60);
  const minutes = totalMinutes % 60;
  if (days > 0) return hours > 0 ? `${days} d ${hours} h` : `${days} d`;
  if (hours > 0) return minutes > 0 ? `${hours} h ${minutes} min` : `${hours} h`;
  return `${minutes} min`;
}

/**
 * A step's portion of an input, named: "½ tsp baking powder (2 g)" (an amount, a spoon's grams in
 * brackets as the line shows them) or "½ of the vanilla (≈ ½ tsp, 2 g)" (a fraction and what it
 * comes to).
 */
export function portionText(portion: PortionView, name: string): string {
  if (portion.kind === 'amount') {
    return `${isolated(portion.text)} ${isolated(name)}${portion.weight_text ? ` (${portion.weight_text})` : ''}`;
  }
  return `${isolated(portion.text)} of ${isolated(name)}${fractionAmount(portion)}`;
}

/** What a fraction comes to, in brackets: " (≈ ½ tsp, 2 g)", " (≈ 300 g)"; empty for none. */
export function fractionAmount(portion: PortionView): string {
  if (portion.kind !== 'fraction' || !portion.amount_text) return '';
  const weight = portion.weight_text ? `, ${portion.weight_text}` : '';
  return ` (≈ ${isolated(portion.amount_text)}${weight})`;
}

/** "180 °C": the temperature as written; converting it would be a unit rule, which is the backend's. */
export function formatTemperature(value: number, unit: StepViewTemperatureUnit): string {
  return unit === null ? `${value}°` : `${value} °${unit}`;
}

const ITEM_SIZES: Record<NonNullable<LineViewItemSize>, string | null> = {
  each: null,
  s: 'small',
  m: 'medium',
  l: 'large',
  xl: 'extra large',
};

/** "large" for an item size worth saying; null for none or "each". */
export function itemSizeLabel(size: LineViewItemSize): string | null {
  return size === null ? null : ITEM_SIZES[size];
}

/** What a cook should check about a scaled line, step or recipe. */
export const FLAG_LABELS: Record<FlagReason, string> = {
  fractional_count: 'Not a whole number: round as you see fit',
  leavening: 'Leavening does not scale evenly: check the amount',
  unreadable_range: 'Range could not be read: showing the most you will need',
  tin_size: 'Check the tin size for the new amount',
  step_needs_review: 'Check times, heat and any amounts in this step',
  unknown_sub_recipe_factor:
    'Not scaled: how much of the sub-recipe this is could not be worked out',
  portion_overused: 'The method uses more than all of this',
};

/** A recipe's region as a cook reads it: `eu` covers UK recipes too. */
export const REGION_LABELS: Record<'us' | 'eu', string> = {
  us: 'US',
  eu: 'EU/UK',
};

/** Why a line is not in the chosen units. */
export const NOTE_LABELS: Record<DisplayNote, string> = {
  missing_density: 'No density recorded: shown as entered',
  missing_weight_per_item: 'No weight per item recorded: shown as entered',
  region_unknown: "Weight depends on the recipe's region: shown as entered",
  unreadable_range: 'Range could not be read: showing the most you will need',
};

export const UNIT_LABELS: Record<DisplayPreference, string> = {
  as_entered: 'As entered',
  // Stored and sent as 'metric_weight' (saved choices and links keep working); shown as "Metric" since #169.
  metric_weight: 'Metric',
  metric_volume: 'Metric volume',
  imperial: 'Imperial',
};

/** The page of the sub-recipe a line uses: the variant's, when the line uses one. */
export function subRecipePath(line: Pick<LineView, 'sub_recipe_id' | 'sub_recipe'>): string {
  // A view in the offline copy from before the variant was sent has none.
  const variantId = line.sub_recipe?.variant?.id;
  const recipe = `/recipes/${line.sub_recipe_id}`;
  return variantId === undefined ? recipe : `${recipe}/variants/${variantId}`;
}

export interface LineGroup {
  label: string | null;
  lines: LineView[];
}

/** Lines grouped by group label, groups in order of first appearance, lines in recipe order. */
export function groupLines(lines: LineView[]): LineGroup[] {
  const groups: LineGroup[] = [];
  const byLabel = new Map<string | null, LineGroup>();
  for (const line of lines) {
    // A blank label is no label: it would otherwise make an empty heading.
    const label = line.group_label?.trim() || null;
    let group = byLabel.get(label);
    if (group === undefined) {
      group = { label, lines: [] };
      byLabel.set(label, group);
      groups.push(group);
    }
    group.lines.push(line);
  }
  return groups;
}

/** "2×", "1.5×", "0.33×": a factor as a cook reads it, to at most two decimals. */
export function formatFactor(factor: number): string {
  return `${Number(factor.toFixed(2))}×`;
}

/** A scale as its closed picker shows it: "1×", "½×", "0.75×", "to 18 cookies", "to 1.5 kg". */
export function scaleLabel(scale: Scale | null, yieldUnit: string | null): string {
  if (scale === null) return '1×';
  if (scale.kind === 'factor') return scale.value === 0.5 ? '½×' : formatFactor(scale.value);
  const unit = scale.unit ?? yieldUnit;
  return `to ${scale.value}${unit ? ` ${isolated(unit)}` : ''}`;
}

/** Only http(s) sources become links; anything else ("Grandma's notebook") stays text. */
export function sourceUrl(source: string): string | null {
  try {
    const url = new URL(source.trim());
    return url.protocol === 'http:' || url.protocol === 'https:' ? url.href : null;
  } catch {
    return null;
  }
}

/**
 * A variant's own source to credit beside its base's (#286): null when it has none, or when it is
 * the base's own, which the page then shows once.
 */
export function creditedSource(own: string | null | undefined, base: string | null): string | null {
  const text = own?.trim() ?? '';
  return text === '' || text === base?.trim() ? null : text;
}

/**
 * A yield with what goes beside it, as the view reads it: "18 cupcakes (muffin tin)", "30 cupcakes
 * (to frost)", "1.5 l (to fill; loaf tin)". The amount comes from the backend, scaled and rounded.
 */
export function yieldWithAside(text: string, ...aside: (string | null | undefined)[]): string {
  const said = aside.filter((part): part is string => Boolean(part?.trim())).join('; ');
  return said ? `${text} (${said})` : text;
}
