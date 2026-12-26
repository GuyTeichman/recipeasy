import type { RecipeDraft } from './draft';

type Usage = Pick<RecipeDraft, 'lines' | 'steps'>;

/** A line or step, by key, with the numbers (from 1) of the other steps that use it. */
export interface UsedInput {
  key: string;
  usedIn: number[];
}

/** A step's "Uses" list in three parts (#484), each in the recipe's order: lines first, then steps. */
export interface UsesGroups {
  /** What the step uses now: its ticked lines, and its ticked steps (a later one too, to untick). */
  own: { lines: string[]; steps: string[] };
  /** What no step uses yet: lines, and the step just before while nothing uses its result. */
  notYet: { lines: string[]; steps: string[] };
  /** The rest, behind "Show all": lines other steps use, and the other earlier steps. */
  rest: { lines: UsedInput[]; steps: UsedInput[] };
}

/** The numbers (from 1) of the steps that use each line and step, by its key. */
function users(draft: Usage): Map<string, number[]> {
  const found = new Map<string, number[]>();
  draft.steps.forEach((step, index) => {
    for (const key of new Set([...step.inputLineKeys, ...step.inputStepKeys])) {
      found.set(key, [...(found.get(key) ?? []), index + 1]);
    }
  });
  return found;
}

/**
 * A step's "Uses" list, grouped so the likely inputs come first (#484): what it uses, then what no
 * step uses yet, then the rest, each marked with the steps it is used in.
 */
export function usesGroups(draft: Usage, index: number): UsesGroups {
  const step = draft.steps[index];
  const usedBy = users(draft);
  const own = (key: string) =>
    step !== undefined && (step.inputLineKeys.includes(key) || step.inputStepKeys.includes(key));
  const others = (key: string) => (usedBy.get(key) ?? []).filter((n) => n !== index + 1);
  const earlier = draft.steps.slice(0, index);
  const previous = earlier.at(-1);
  const groups: UsesGroups = {
    own: {
      lines: draft.lines.filter((l) => own(l.key)).map((l) => l.key),
      steps: draft.steps.filter((s, i) => i !== index && own(s.key)).map((s) => s.key),
    },
    notYet: { lines: [], steps: [] },
    rest: { lines: [], steps: [] },
  };
  for (const { key } of draft.lines) {
    if (own(key)) continue;
    const usedIn = others(key);
    if (usedIn.length === 0) groups.notYet.lines.push(key);
    else groups.rest.lines.push({ key, usedIn });
  }
  for (const { key } of earlier) {
    if (own(key)) continue;
    const usedIn = others(key);
    if (key === previous?.key && usedIn.length === 0) groups.notYet.steps.push(key);
    else groups.rest.steps.push({ key, usedIn });
  }
  return groups;
}

/**
 * What the recipe leaves unused (#484): the lines no step uses, and the steps, but the last, whose
 * result no step uses. By key; nothing for a recipe with no steps, which has no inputs to tick.
 */
export function unusedInputs(draft: Usage): { lines: string[]; steps: string[] } {
  if (draft.steps.length === 0) return { lines: [], steps: [] };
  const usedBy = users(draft);
  return {
    lines: draft.lines.filter((l) => !usedBy.has(l.key)).map((l) => l.key),
    steps: draft.steps
      .slice(0, -1)
      .filter((s) => !usedBy.has(s.key))
      .map((s) => s.key),
  };
}
