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
import { MAX_TITLE, sentence, titleProblem } from '../recipe-form/draft';
import { nameKey } from '../recipe-form/names';

/**
 * Saving an import as a variant (#290): the server's proposal (#275) as the review shows it, the
 * cook's fixes to its pairings, and the checks before a base is saved with its variations. Nothing
 * here works out a patch: the server proposes it, again with the cook's pairings when they change.
 */

/** `unread`: a base ingredient still to be fixed in the base's review, so not compared (#318). */
export type RowStatus = 'kept' | 'changed' | 'replaced' | 'added' | 'removed' | 'unread';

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

type UnreadLine = VariantProposalOut['base']['unread_lines'][number];

const unreadLabel = (line: UnreadLine) =>
  line.reason === 'no_ingredient'
    ? 'Not matched to your catalogue yet'
    : 'Still to check in the base';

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

/**
 * Each line and step of a proposal, in its order, with what it was and what it becomes. A base line
 * that could not be compared yet comes after the base line before it, so that it is never missing.
 */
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
  const unreadAfter = (baseId: string | null): ProposalRow[] =>
    proposal.base.unread_lines
      .filter((line) => line.after_line_id === baseId)
      .map((line) => ({
        key: `line-u${line.index}`,
        status: 'unread',
        label: unreadLabel(line),
        before: line.text,
        after: null,
        guess: false,
        byCook: false,
        draftIndex: null,
        baseId: null,
      }));
  return {
    lines: [
      ...unreadAfter(null),
      ...proposal.lines.flatMap((p) => [
        row(
          'line',
          p.base_line_id,
          p.draft_line,
          p,
          p.base_line_id === null ? null : (baseLines.get(p.base_line_id) ?? null),
          lineText(p.draft_line),
        ),
        ...(p.base_line_id === null ? [] : unreadAfter(p.base_line_id)),
      ]),
    ],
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

/** One choice of what to pair with; a disabled one is only there to be seen. */
export interface PairChoice {
  value: string;
  label: string;
  disabled?: boolean;
}

/**
 * What a draft line or step may be paired with: as proposed, nothing, or any base line or step. A
 * base line that could not be compared yet is listed in its place, but cannot be picked.
 */
export function pairChoices(proposal: VariantProposalOut, kind: 'line' | 'step'): PairChoice[] {
  const unreadAfter = (baseId: string | null): PairChoice[] =>
    proposal.base.unread_lines
      .filter((line) => line.after_line_id === baseId)
      .map((line) => ({
        value: `unread-${line.index}`,
        label: `${line.text} (${unreadLabel(line).toLowerCase()})`,
        disabled: true,
      }));
  const base: PairChoice[] =
    kind === 'line'
      ? [
          ...unreadAfter(null),
          ...proposal.base_lines.flatMap((line) => [
            { value: line.id, label: line.text },
            ...unreadAfter(line.id),
          ]),
        ]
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

/** A pairing kept by what its lines or steps are, since both sides are otherwise known by place (#323). */
export interface StoredPair {
  kind: 'line' | 'step';
  draft: string;
  /** Null: nothing in the base. */
  base: string | null;
}

/** What tells a line or step from the others: `short` when that is enough, else everything it says. */
interface Described {
  short: string;
  full: string;
}

/** A name for each item that no other item of the list has, now or after a move. */
function identities(items: readonly Described[]): string[] {
  const count = (part: keyof Described, value: string) =>
    items.filter((item) => item[part] === value).length;
  return items.map((item, i) => {
    if (count('short', item.short) === 1) return item.short;
    // Alike in all they say, only their order tells them apart: gone as soon as their number changes.
    const nth = items.slice(0, i).filter((other) => other.full === item.full).length;
    return `${item.full} #${nth + 1}/${count('full', item.full)}`;
  });
}

const same = (text: string): Described => ({ short: text, full: text });

/** The draft's lines by the source's words and what they name, so an edited amount is the same line. */
function draftIdentities(draft: Draft, kind: 'line' | 'step'): string[] {
  if (kind === 'step') return identities((draft.steps ?? []).map((step) => same(step.text ?? '')));
  return identities(
    (draft.lines ?? []).map((line) => {
      const what = [line.text, line.ingredient_id ?? line.sub_recipe_id ?? null];
      return {
        short: JSON.stringify(what),
        full: JSON.stringify([...what, line.quantity_text, line.group_label, line.prep_note]),
      };
    }),
  );
}

/** The base's lines by what they name, so an edited amount is the same line here too. */
function baseIdentities(proposal: VariantProposalOut, kind: 'line' | 'step'): string[] {
  return identities(
    kind === 'step'
      ? proposal.base_steps.map((step) => same(step.text))
      : proposal.base_lines.map((line) => {
          // A line that names nothing yet is known by its words alone.
          const what = line.ingredient_id ?? line.sub_recipe_id ?? line.text;
          return {
            short: JSON.stringify([what]),
            full: JSON.stringify([what, line.text, line.group_label]),
          };
        }),
  );
}

/** The pairings as kept while either draft may change. */
export function storedPairs(
  pairs: Pairs,
  draft: Draft,
  proposal: VariantProposalOut,
): StoredPair[] {
  return (['line', 'step'] as const).flatMap((kind) => {
    const drafts = draftIdentities(draft, kind);
    const bases = baseIdentities(proposal, kind);
    const items = kind === 'line' ? proposal.base_lines : proposal.base_steps;
    return [...(kind === 'line' ? pairs.lines : pairs.steps)].flatMap(([index, baseId]) => {
      const from = drafts[index];
      const to = baseId === null ? null : bases[items.findIndex((item) => item.id === baseId)];
      return from === undefined || to === undefined ? [] : [{ kind, draft: from, base: to }];
    });
  });
}

/**
 * The kept pairings, for the draft and base as they are now. One whose line or step is gone from
 * either, or is no longer read, is left out: it is never given to another line.
 */
export function restoredPairs(
  stored: readonly StoredPair[],
  draft: Draft,
  proposal: VariantProposalOut,
): Pairs {
  const restore = (kind: 'line' | 'step') => {
    const drafts = draftIdentities(draft, kind);
    const bases = baseIdentities(proposal, kind);
    const items = kind === 'line' ? proposal.base_lines : proposal.base_steps;
    const read = new Set(
      kind === 'line'
        ? proposal.lines.map((row) => row.draft_line)
        : proposal.steps.map((row) => row.draft_step),
    );
    const found = new Map<number, string | null>();
    for (const pair of stored) {
      if (pair.kind !== kind) continue;
      const index = drafts.indexOf(pair.draft);
      const baseId = pair.base === null ? null : items[bases.indexOf(pair.base)]?.id;
      if (index >= 0 && read.has(index) && baseId !== undefined) found.set(index, baseId);
    }
    return found;
  };
  return { lines: restore('line'), steps: restore('step') };
}

/**
 * All that a proposal would do and leave out, to tell whether it is the one the cook checked. The ids
 * minted for added lines and steps differ each time it is made, so each is replaced by its place.
 */
export function proposalSignature(proposal: VariantProposalOut): string {
  const { base_lines, base_steps, draft_holds, operations, lines, steps, problems, not_expressed } =
    proposal;
  let text = JSON.stringify([
    base_lines,
    base_steps,
    draft_holds,
    operations,
    lines,
    steps,
    problems,
    not_expressed,
  ]);
  operations.forEach((op, i) => {
    const minted = op.op === 'add_line' ? op.line.id : op.op === 'add_step' ? op.step.id : null;
    if (minted) text = text.replaceAll(JSON.stringify(minted), `"added ${i}"`);
  });
  return text;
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
export function problemText(problem: ProposalProblemOut, draft: Draft | null): string {
  const message = problem.message.replace(/[.\s]+$/, '');
  if (problem.part === 'line' && problem.index !== null) {
    const text = draft?.lines?.[problem.index]?.text;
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

const fieldWords = (field: string) => NOT_EXPRESSED[field] ?? `the ${field.replaceAll('_', ' ')}`;

/** What the draft changes that a variant cannot store (#287): kept from the base. Null if nothing. */
export function notExpressedText(fields: readonly string[]): string | null {
  if (fields.length === 0) return null;
  const words = fields.map(fieldWords);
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

const counted = (count: number, one: string, many = `${one}s`) =>
  `${count} ${count === 1 ? one : many}`;

/** Whether a pairing or a place in the proposal is a guess, for the cook to check. */
export const guessesIn = (proposal: VariantProposalOut): number =>
  [...proposal.lines, ...proposal.steps].filter((row) => !row.certain).length;

/** A proposal in a line: how many ingredients and steps it changes, and how many it removes. */
export function proposalSummary(proposal: VariantProposalOut): string {
  const count = (wanted: (change: string) => boolean) => {
    const lines = proposal.lines.filter((row) => wanted(row.change)).length;
    const steps = proposal.steps.filter((row) => wanted(row.change)).length;
    return [lines > 0 && counted(lines, 'ingredient'), steps > 0 && counted(steps, 'step')]
      .filter(Boolean)
      .join(' and ');
  };
  const changed = count((change) => !['same', 'kept', 'remove'].includes(change));
  const removed = count((change) => change === 'remove');
  const parts = [changed && `changes ${changed}`, removed && `removes ${removed}`].filter(Boolean);
  if (parts.length === 0) {
    const details = proposal.operations.some((op) => op.op === 'set_meta' || op.op === 'add_tag');
    parts.push(details ? 'changes its times, servings or tags' : NO_CHANGES);
  }
  return sentence(parts.join('; '));
}

const NO_CHANGES = 'no changes to save';

/** What is left to do about these problems, counted: "1 ingredient to pick or create; 2 points to check". */
export function toDoText(problems: readonly ProposalProblemOut[]): string {
  const { unpicked, others } = sorted(problems);
  return [
    unpicked > 0 && `${counted(unpicked, 'ingredient')} to pick or create`,
    others > 0 && `${counted(others, 'point')} to check`,
  ]
    .filter(Boolean)
    .join('; ');
}

function sorted(problems: readonly ProposalProblemOut[]) {
  const unpicked = problems.filter((problem) => problem.reason === 'no_ingredient').length;
  return { unpicked, others: problems.length - unpicked };
}

/** Pairings the cook chose whose lines are gone or changed, so that they are not dropped in silence. */
export const droppedText = (count: number): string =>
  count === 1
    ? 'A pairing you chose no longer applies'
    : `${count} pairings you chose no longer apply`;

/** What the cook has left to do on a variation whose proposal has problems, and where. */
function leftText(problems: readonly ProposalProblemOut[], dropped: number): string {
  const { unpicked, others } = sorted(problems);
  const parts = [
    unpicked > 0 && `pick or create ${counted(unpicked, 'ingredient')} in its review`,
    others > 0 && `check ${counted(others, 'point')} in “Its changes”`,
  ].filter(Boolean);
  return [
    dropped > 0 && `${droppedText(dropped)}: check “Its changes”.`,
    parts.length > 0 && `Still to do: ${parts.join('; ')}.`,
    'Or untick it.',
  ]
    .filter(Boolean)
    .join(' ');
}

/** Everything of the draft the variant will not hold, in a few words each. */
function notSaved(proposal: VariantProposalOut): string[] {
  const { problems, not_expressed } = proposal;
  const of = (wanted: (problem: ProposalProblemOut) => boolean) =>
    new Set(problems.filter(wanted).map((problem) => problem.index)).size;
  const lines = of(({ part }) => part === 'line');
  const empty = of(({ reason }) => reason === 'no_text');
  const partly = of(({ part, reason }) => part === 'step' && reason !== 'no_text');
  const tags = problems.filter(({ part }) => part === 'tag').length;
  const fields = [
    ...problems.flatMap(({ part, reason, field }) =>
      part === 'recipe' && reason === 'unsure' && field ? [field] : [],
    ),
    ...not_expressed,
  ];
  return [
    ...(lines > 0 ? [counted(lines, 'ingredient')] : []),
    ...(empty > 0 ? [counted(empty, 'empty step')] : []),
    ...(partly > 0 ? [`details of ${counted(partly, 'step')}`] : []),
    ...(tags > 0 ? [counted(tags, 'new tag')] : []),
    ...(problems.some(({ reason }) => reason === 'meta') ? ['the times, servings or weight'] : []),
    ...new Set(fields.map(fieldWords)),
  ];
}

/**
 * A variation that can be saved, at a glance. "Ready" only with changes to save, and no guess the
 * cook has not checked; what will not be saved is named even once the cook has accepted that. Nor
 * while the base has ingredients it could not be compared with: they may be what it changes.
 */
export function readyText(proposal: VariantProposalOut, acknowledged: boolean): string {
  const summary = proposalSummary(proposal);
  const left = notSaved(proposal);
  const guesses = acknowledged ? 0 : guessesIn(proposal);
  const unread = proposal.base.unread_lines.length;
  const ready = guesses === 0 && unread === 0 && summary !== sentence(NO_CHANGES) ? 'Ready. ' : '';
  const toCheck = guesses > 0 ? `; ${counted(guesses, 'guess', 'guesses')} to check.` : '.';
  const lost = left.length > 0 ? ` Not saved: ${left.join(', ')}.` : '';
  const uncompared =
    unread > 0 ? ` Not compared yet with ${counted(unread, 'ingredient')} of the base.` : '';
  return `${ready}${summary.replace(/\.$/, toCheck)}${uncompared}${lost}`;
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
  /** What could not be had from the server, if anything: its proposal or its draft. */
  failed: 'changes' | 'draft' | null;
  /** How many of the cook's pairings no longer apply, until the cook has checked the proposal. */
  dropped: number;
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
      ? `${item.failed === 'draft' ? 'Its draft could not be loaded' : 'Its changes could not be worked out'}: untick it, or reload to try again.`
      : item.proposal === null
        ? 'Still working out its changes…'
        : !item.acknowledged && (item.dropped > 0 || item.proposal.problems.length > 0)
          ? leftText(item.proposal.problems, item.dropped)
          : key === ''
            ? 'Give it a name.'
            : seen.has(key)
              ? 'Another variation has this name.'
              : titleProblem(item.name) !== null
                ? `Its name is too long (at most ${MAX_TITLE} characters): shorten it under “Its changes”.`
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
