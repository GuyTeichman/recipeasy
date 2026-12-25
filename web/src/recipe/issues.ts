import type {
  FlagReason,
  LineView,
  StepView,
  SubRecipeView,
} from '../api/generated/recipeasy.schemas';
import { isolated, listed } from '../text';
import { subRecipePath } from './format';
import { isFactorInRange } from './scale';

/** What needs checking in one sub-recipe, itself or one inside it, and the page that shows it. */
export interface SubRecipeIssue {
  /** Its line's id: a sub-recipe used twice has two. */
  id: string;
  name: string;
  /** Its page, at the scale it is made here, so what is named is flagged there too. */
  to: string;
  /** The scale it opens at ("2×"), when that is not the recipe as written. */
  scale: string | null;
  /** What to check, to read after "check": "the tin size and step 1 (times, heat or amounts)". */
  check: string;
}

/**
 * What needs checking inside the sub-recipe a line uses, by recipe: itself, then those inside it.
 * Empty when nothing is flagged. `scaled`: whether the pages it links to can be opened at a scale
 * (offline they cannot).
 */
export function subRecipeIssues(line: LineView, scaled: boolean): SubRecipeIssue[] {
  const sub = line.sub_recipe;
  if (!sub?.has_flags) return [];
  const toCheck = ownIssues(sub);
  const query = scaled ? factorQuery(sub.factor) : '';
  const own =
    toCheck.length === 0
      ? []
      : [
          {
            id: line.id,
            name: line.display_name ?? line.name ?? sub.title,
            to: subRecipePath(line) + query,
            scale: query === '' ? null : sub.factor_text,
            check: listed(toCheck),
          },
        ];
  return [...own, ...sub.lines.flatMap((inner) => subRecipeIssues(inner, scaled))];
}

function factorQuery(factor: number | null): string {
  return factor === null || factor === 1 || !isFactorInRange(factor) ? '' : `?factor=${factor}`;
}

/** What is flagged on a sub-recipe itself, its lines and its steps, each thing once. */
function ownIssues(sub: SubRecipeView): string[] {
  const onYields = [...sub.flags, ...sub.extra_yields.flatMap((extra) => extra.flags)];
  const uneven = [
    sub.flags.includes('fractional_count') ? sub.yield_text : null,
    ...sub.extra_yields.map((extra) =>
      extra.flags.includes('fractional_count') ? extra.text : null,
    ),
  ].filter((text) => text !== null);
  const leavening = sub.lines.filter((line) => line.flags.includes('leavening')).map(lineName);
  return [
    ...(onYields.includes('tin_size') ? ['the tin size'] : []),
    ...(uneven.length > 0
      ? [`the yield (${listed(uneven.map(isolated))}: not a whole number)`]
      : []),
    ...(leavening.length > 0 ? [`the leavening (${listed(leavening)})`] : []),
    ...sub.lines.flatMap(lineIssues),
    ...stepIssue(sub.steps, 'step_needs_review', 'times, heat or amounts'),
    ...stepIssue(sub.steps, 'portion_overused', 'the method uses more than all of it'),
  ];
}

const lineName = (line: LineView) => isolated(line.display_name ?? line.name ?? 'Unnamed');

function lineIssues(line: LineView): string[] {
  const name = lineName(line);
  const said: Partial<Record<FlagReason, string>> = {
    fractional_count: `${line.text ? `${isolated(line.text)} ` : ''}${name} (not a whole number)`,
    unreadable_range: `${name} (its range could not be read)`,
    unknown_sub_recipe_factor: `${name} (not scaled)`,
    portion_overused: `${name} (the method uses more than all of it)`,
  };
  return line.flags.flatMap((flag) => said[flag] ?? []);
}

/** "step 1 (times, heat or amounts)", "steps 1 and 3 (…)": the steps with a flag, by number. */
function stepIssue(steps: StepView[], flag: FlagReason, why: string): string[] {
  const numbers = steps.flatMap((step, i) => (step.flags.includes(flag) ? [String(i + 1)] : []));
  if (numbers.length === 0) return [];
  return [`${numbers.length === 1 ? 'step' : 'steps'} ${listed(numbers)} (${why})`];
}
