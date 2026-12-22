import type {
  Draft,
  DraftLine,
  ImportSummaryOut,
  LinePairIn,
  ProposalProblemOut,
  SaveAsVariantIn,
  SaveWithBaseIn,
  SaveWithVariationsIn,
  StepPairIn,
  VariantProposalOut,
} from '../api/generated/recipeasy.schemas';
import { sentence } from '../recipe-form/draft';
import { nameKey } from '../recipe-form/names';

/**
 * Saving an import as a variant (#290): the server's proposal (#275) as the review shows it, the
 * cook's fixes to its pairings, and the checks before a base is saved with its variations. Nothing
 * here works out a patch: the server proposes it, again with the cook's pairings when they change.
 */

export type RowStatus = 'kept' | 'changed' | 'replaced' | 'added' | 'removed';

/** One ingredient or step of the variant as proposed: what the base had, and what the draft has. */
export interface ProposalRow {
  key: string;
  status: RowStatus;
  label: string;
  before: string | null;
  after: string | null;
  /** A pairing the server guessed: the cook should check it. */
  guess: boolean;
  /** Paired as the cook said. */
  byCook: boolean;
  draftIndex: number | null;
  baseId: string | null;
}

type Pairing = VariantProposalOut['lines'][number] | VariantProposalOut['steps'][number];

const LABELS: Record<Pairing['change'], [RowStatus, string]> = {
  same: ['kept', 'Same'],
  kept: ['kept', 'Kept from the base'],
  rescale: ['changed', 'Amount changed'],
  replace: ['changed', 'Changed'],
  swap: ['replaced', 'Replaced'],
  add: ['added', 'Added'],
  remove: ['removed', 'Removed'],
};

/** A draft line in a few words: its amount and what it names, as the cook has picked it. */
export function draftLineText(
  line: DraftLine,
  names: ReadonlyMap<string, string>,
  recipeTitles: ReadonlyMap<string, string>,
): string {
  const what =
    (line.ingredient_id ? names.get(line.ingredient_id) : undefined) ??
    (line.sub_recipe_id ? recipeTitles.get(line.sub_recipe_id) : undefined) ??
    line.name ??
    null;
  if (what === null) return line.text;
  let text = [line.quantity_text, what].filter(Boolean).join(' ');
  if (line.prep_note) text += `, ${line.prep_note}`;
  return line.optional ? `${text} (optional)` : text;
}

/** Each line and step of a proposal, in its order, with what it was and what it becomes. */
export function proposalRows(
  proposal: VariantProposalOut,
  draft: Draft,
  names: ReadonlyMap<string, string>,
  recipeTitles: ReadonlyMap<string, string>,
): { lines: ProposalRow[]; steps: ProposalRow[] } {
  const baseLines = new Map(proposal.base_lines.map((line) => [line.id, line.text]));
  const baseSteps = new Map(proposal.base_steps.map((step) => [step.id, step.text]));
  const factors = new Map<string, number>();
  for (const op of proposal.operations) {
    if (op.op === 'rescale_line') factors.set(op.line_id, op.factor);
  }
  const row = (
    kind: 'line' | 'step',
    baseId: string | null,
    draftIndex: number | null,
    pairing: Pairing,
    before: string | null,
    after: string | null,
  ): ProposalRow => {
    const [status, label] = LABELS[pairing.change];
    const factor = pairing.change === 'rescale' && baseId ? factors.get(baseId) : undefined;
    return {
      key: draftIndex !== null ? `${kind}-d${draftIndex}` : `${kind}-${baseId}`,
      status,
      label: factor !== undefined ? `${label} (×${round(factor)})` : label,
      before,
      after,
      guess: !pairing.certain,
      byCook: pairing.basis === 'cook',
      draftIndex,
      baseId,
    };
  };
  const draftLines = draft.lines ?? [];
  const draftSteps = draft.steps ?? [];
  const lineText = (index: number | null) => {
    const line = index === null ? undefined : draftLines[index];
    return line === undefined ? null : draftLineText(line, names, recipeTitles);
  };
  return {
    lines: proposal.lines.map((p) =>
      row(
        'line',
        p.base_line_id,
        p.draft_line,
        p,
        p.base_line_id === null ? null : (baseLines.get(p.base_line_id) ?? null),
        lineText(p.draft_line),
      ),
    ),
    steps: proposal.steps.map((p) =>
      row(
        'step',
        p.base_step_id,
        p.draft_step,
        p,
        p.base_step_id === null ? null : (baseSteps.get(p.base_step_id) ?? null),
        p.draft_step === null ? null : (draftSteps[p.draft_step]?.text ?? null),
      ),
    ),
  };
}

function round(factor: number): string {
  return String(Math.round(factor * 1000) / 1000);
}

/** The cook's own pairings, by draft index: a base id, or null for none. */
export interface Pairs {
  lines: ReadonlyMap<number, string | null>;
  steps: ReadonlyMap<number, string | null>;
}

export const NO_PAIRS: Pairs = { lines: new Map(), steps: new Map() };

/** The value of the "as proposed" choice, and of "nothing in the base". */
export const AS_PROPOSED = '';
export const PAIR_NONE = 'none';

/** What a draft line or step may be paired with: as proposed, nothing, or any base line or step. */
export function pairChoices(
  proposal: VariantProposalOut,
  kind: 'line' | 'step',
): { value: string; label: string }[] {
  const base =
    kind === 'line'
      ? proposal.base_lines.map((line) => ({ value: line.id, label: line.text }))
      : proposal.base_steps.map((step, i) => ({
          value: step.id,
          label: `Step ${i + 1}: ${step.text}`,
        }));
  return [
    { value: AS_PROPOSED, label: 'As proposed' },
    { value: PAIR_NONE, label: 'Nothing in the base: a new one' },
    ...base,
  ];
}

/**
 * The pairings with one more choice: `''` leaves the draft line or step to the proposal, `'none'`
 * pairs it with nothing, else the base id. A base line or step goes to one draft line only, so the
 * one that had it is left to the proposal again (the server refuses one paired twice).
 */
export function withPair(
  pairs: Pairs,
  kind: 'line' | 'step',
  draftIndex: number,
  choice: string,
): Pairs {
  const was = kind === 'line' ? pairs.lines : pairs.steps;
  const next = new Map(was);
  if (choice === AS_PROPOSED) {
    next.delete(draftIndex);
  } else {
    const baseId = choice === PAIR_NONE ? null : choice;
    if (baseId !== null) {
      for (const [index, other] of was) if (other === baseId) next.delete(index);
    }
    next.set(draftIndex, baseId);
  }
  return kind === 'line' ? { ...pairs, lines: next } : { ...pairs, steps: next };
}

/** The pairings as the proposal request takes them. */
export function pairsBody(pairs: Pairs): { line_pairs: LinePairIn[]; step_pairs: StepPairIn[] } {
  return {
    line_pairs: [...pairs.lines].map(([draft_line, base_line_id]) => ({
      draft_line,
      base_line_id,
    })),
    step_pairs: [...pairs.steps].map(([draft_step, base_step_id]) => ({
      draft_step,
      base_step_id,
    })),
  };
}

/** A problem in plain words, with the ingredient or step it is about. */
export function problemText(problem: ProposalProblemOut, draft: Draft): string {
  const message = problem.message.replace(/[.\s]+$/, '');
  if (problem.part === 'line' && problem.index !== null) {
    const text = draft.lines?.[problem.index]?.text;
    const what = text ? ` (“${text}”)` : '';
    return `Ingredient ${problem.index + 1}${what}: ${message}.`;
  }
  if (problem.part === 'step' && problem.index !== null) {
    return `Step ${problem.index + 1}: ${message}.`;
  }
  return sentence(message);
}

const NOT_EXPRESSED: Record<string, string> = {
  yield: 'the yield',
  extra_yields: 'the other yields',
  tin_size: 'the tin size',
  description: 'the description',
  notes: 'the notes',
  line_order: 'the order of the ingredients',
  step_order: 'the order of the steps',
};

/** What the draft changes that a variant cannot store (#287): kept from the base. Null if nothing. */
export function notExpressedText(fields: readonly string[]): string | null {
  if (fields.length === 0) return null;
  const words = fields.map((field) => NOT_EXPRESSED[field] ?? field.replaceAll('_', ' '));
  const list =
    words.length === 1 ? words[0] : `${words.slice(0, -1).join(', ')} and ${words.at(-1)}`;
  return `Not saved on the variant: ${list}. A variant cannot change these yet; it keeps the base’s.`;
}

/** How one variation is saved: with its base while that is in review, else on the saved recipe. */
export function singleSave(
  proposal: VariantProposalOut,
  name: string,
): { kind: 'with-base'; body: SaveWithBaseIn } | { kind: 'as-variant'; body: SaveAsVariantIn } {
  // The operations go back as the server proposed them: what the cook saw is what is saved, and
  // only while the draft is as it was then (`updated_at`: a 409 otherwise).
  const operations = proposal.operations as SaveAsVariantIn['operations'];
  if (proposal.base.kind === 'import' && proposal.base.import_id !== null) {
    return {
      kind: 'with-base',
      body: {
        base_import_id: proposal.base.import_id,
        name: name.trim(),
        operations,
        base_updated_at: proposal.base.import_updated_at,
        updated_at: proposal.draft_updated_at,
      },
    };
  }
  return {
    kind: 'as-variant',
    body: {
      base_recipe_id: proposal.base.recipe_id,
      name: name.trim(),
      operations,
      updated_at: proposal.draft_updated_at,
    },
  };
}

/** A proposal in a line: how many ingredients and steps it changes, and how many it removes. */
export function proposalSummary(proposal: VariantProposalOut): string {
  const count = (wanted: (change: string) => boolean) => {
    const lines = proposal.lines.filter((row) => wanted(row.change)).length;
    const steps = proposal.steps.filter((row) => wanted(row.change)).length;
    return [
      lines > 0 ? `${lines} ${lines === 1 ? 'ingredient' : 'ingredients'}` : null,
      steps > 0 ? `${steps} ${steps === 1 ? 'step' : 'steps'}` : null,
    ]
      .filter(Boolean)
      .join(' and ');
  };
  const changed = count((change) => !['same', 'kept', 'remove'].includes(change));
  const removed = count((change) => change === 'remove');
  const guesses = [...proposal.lines, ...proposal.steps].filter((row) => !row.certain).length;
  const parts = [
    changed && `changes ${changed}`,
    removed && `removes ${removed}`,
    guesses > 0 && `${guesses} ${guesses === 1 ? 'guess' : 'guesses'} to check`,
  ].filter(Boolean);
  if (!changed && !removed) parts.unshift('changes nothing it can save');
  return sentence(parts.join('; '));
}

const counted = (count: number, one: string, many: string) =>
  `${count} ${count === 1 ? one : many}`;

/** What the cook has left to do on a variation whose proposal has problems. */
export function leftText(problems: readonly ProposalProblemOut[]): string {
  const unpicked = problems.filter((problem) => problem.reason === 'no_ingredient').length;
  const others = problems.length - unpicked;
  const parts = [
    unpicked > 0 && counted(unpicked, 'ingredient', 'ingredients') + ' to pick or create',
    others > 0 && counted(others, 'point', 'points') + ' to check in “Its changes”',
  ].filter(Boolean);
  return `Still to do: ${parts.join('; ')}.`;
}

/** A variation that can be saved, at a glance: "ready" only when nothing in it is still a guess. */
export function readyText(proposal: VariantProposalOut): string {
  const summary = proposalSummary(proposal);
  // A line with a problem is not in the proposal: said even once the cook has accepted that.
  const missing = new Set(
    proposal.problems.filter((problem) => problem.part === 'line').map((problem) => problem.index),
  ).size;
  const leavesOut =
    missing > 0 ? ` Leaves out ${counted(missing, 'ingredient', 'ingredients')}.` : '';
  const guesses = [...proposal.lines, ...proposal.steps].some((row) => !row.certain);
  return `${guesses ? '' : 'Ready. '}${summary}${leavesOut}`;
}

/** An import read beside this one as its variation. */
export interface Variation {
  id: string;
  title: string;
}

/** The imports in review read as variations of `baseId`, in the order listed. */
export function variationsOf(imports: readonly ImportSummaryOut[], baseId: string): Variation[] {
  return imports
    .filter((item) => item.variant_of_import === baseId && item.id !== baseId)
    .map((item) => ({ id: item.id, title: item.title ?? 'Untitled variation' }));
}

/** A variation on the base's page: ticked or not, its name, and its proposal once it is in. */
export interface BatchItem {
  id: string;
  title: string;
  ticked: boolean;
  name: string;
  proposal: VariantProposalOut | null;
  failed: boolean;
  /** The cook has read what the proposal leaves out, and saves it without. */
  acknowledged: boolean;
}

/**
 * Whether "Save base + variations" can go: at least one ticked, and each ticked one with its
 * proposal in, a name no other has, and any problem checked by the cook. `notes` says, by id, what
 * each one still needs.
 */
export function batchCheck(items: readonly BatchItem[]): {
  ready: boolean;
  count: number;
  notes: Record<string, string>;
} {
  const notes: Record<string, string> = {};
  const seen = new Set<string>();
  let count = 0;
  for (const item of items) {
    if (!item.ticked) continue;
    count += 1;
    const key = nameKey(item.name);
    const note = item.failed
      ? 'Its changes could not be worked out: untick it, or reload to try again.'
      : item.proposal === null
        ? 'Still working out its changes…'
        : item.proposal.problems.length > 0 && !item.acknowledged
          ? leftText(item.proposal.problems)
          : key === ''
            ? 'Give it a name.'
            : seen.has(key)
              ? 'Another variation has this name.'
              : null;
    if (key !== '') seen.add(key);
    if (note !== null) notes[item.id] = note;
  }
  return { ready: count > 0 && Object.keys(notes).length === 0, count, notes };
}

/** The batch save's body: each ticked variation with its name and the operations it showed. */
export function batchBody(items: readonly BatchItem[]): SaveWithVariationsIn {
  const ticked = items.filter((item) => item.ticked && item.proposal !== null);
  return {
    variations: ticked.map((item) => ({
      import_id: item.id,
      name: item.name.trim(),
      operations: item.proposal!.operations as SaveAsVariantIn['operations'],
      updated_at: item.proposal!.draft_updated_at,
    })),
    base_updated_at: ticked[0]?.proposal?.base.import_updated_at ?? null,
  };
}
