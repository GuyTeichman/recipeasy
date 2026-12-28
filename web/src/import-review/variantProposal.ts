import { apiError, checkServer } from '../api/errors';
import type {
  Draft,
  DraftLine,
  ImportSummaryOut,
  LinePairIn,
  ProposalProblemOut,
  SaveAsVariantIn,
  SaveWithVariationsIn,
  StepPairIn,
  VariantProposalOut,
} from '../api/generated/recipeasy.schemas';
import { amountInWords, preciseMeasure } from '../recipe-form/amountText';
import { MAX_TITLE, minutes, sentence, titleProblem } from '../recipe-form/draft';
import { recipeWithVariant } from '../recipe-form/lineLabel';
import { isolated } from '../text';
import { nameKey, recipeNameKey } from '../recipe-form/names';

/**
 * Saving an import as a variant (#290): the server's proposal (#275) as the review shows it, the
 * cook's fixes to its pairings, and the checks before a base is saved with its variants. Nothing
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
  kept: ['kept', 'Kept from the original recipe'],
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
    : 'Still to check in the original recipe';

/** A draft line in a few words: its amount and what it names, as the cook has picked it. */
export function draftLineText(
  line: DraftLine,
  names: ReadonlyMap<string, string>,
  recipeTitles: ReadonlyMap<string, string>,
  variantNames: ReadonlyMap<string, string>,
): string {
  const title = line.sub_recipe_id ? recipeTitles.get(line.sub_recipe_id) : undefined;
  const what =
    (line.ingredient_id ? names.get(line.ingredient_id) : undefined) ??
    (title && recipeWithVariant(title, line.sub_recipe_variant_id, variantNames)) ??
    line.name ??
    null;
  if (what === null) return line.text;
  // As the server says the base's line, so that "Was" and "Now" compare.
  const precise = preciseMeasure(line);
  const typed = precise === null ? line.quantity_text : null;
  const amount = typed || (line.quantity == null ? '' : String(line.quantity));
  const said = amount && amountInWords(amount, line.unit, line.quantity);
  let text = [said, what].filter(Boolean).join(' ');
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
  variantNames: ReadonlyMap<string, string>,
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
    return line === undefined ? null : draftLineText(line, names, recipeTitles, variantNames);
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
 * Where each base line is, by its id ("in Icing", "in no group"), when the base has lines in more than
 * one group: a recipe used in two of them is otherwise two lines alike (#471). Empty with one group.
 */
function baseGroups(proposal: VariantProposalOut): Map<string, string> {
  // Groups compare as the server pairs them (`fold`): "Icing" and "ICING." are one.
  const keys = proposal.base_lines.map((line) => recipeNameKey(line.group_label ?? ''));
  if (new Set(keys).size < 2) return new Map();
  return new Map(
    proposal.base_lines.map((line, i) => {
      const label = line.group_label?.trim();
      return [line.id, keys[i] && label ? `in ${isolated(label)}` : 'in no group'];
    }),
  );
}

/**
 * What a draft line or step may be paired with: as proposed, nothing, or any base line or step. A
 * base line that could not be compared yet is listed in its place, but cannot be picked.
 */
export function pairChoices(proposal: VariantProposalOut, kind: 'line' | 'step'): PairChoice[] {
  const groups = baseGroups(proposal);
  const unreadAfter = (baseId: string | null): PairChoice[] =>
    proposal.base.unread_lines
      .filter((line) => line.after_line_id === baseId)
      .map((line) => ({
        value: `unread-${line.index}`,
        label: `${isolated(line.text)} (${unreadLabel(line).toLowerCase()})`,
        disabled: true,
      }));
  const base: PairChoice[] =
    kind === 'line'
      ? [
          ...unreadAfter(null),
          ...proposal.base_lines.flatMap((line) => [
            {
              value: line.id,
              label: groups.has(line.id)
                ? `${isolated(line.text)} (${groups.get(line.id)})`
                : line.text,
            },
            ...unreadAfter(line.id),
          ]),
        ]
      : proposal.base_steps.map((step, i) => ({
          value: step.id,
          label: `Step ${i + 1}: ${isolated(step.text)}`,
        }));
  return [
    { value: AS_PROPOSED, label: 'As proposed' },
    { value: PAIR_NONE, label: 'Nothing in the original recipe: a new one' },
    ...base,
  ];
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
 * The kept pairings with one more choice: `''` leaves the draft line or step to the proposal, `'none'`
 * pairs it with nothing, else the base id. A base line or step goes to one draft line only, so the one
 * that had it is left to the proposal again (the server refuses one paired twice). Any other stays, one
 * that no longer applies too: the cook has not answered for it.
 */
export function rePaired(
  stored: readonly StoredPair[],
  draft: Draft,
  proposal: VariantProposalOut,
  kind: 'line' | 'step',
  draftIndex: number,
  choice: string,
): StoredPair[] {
  const drafts = draftIdentities(draft, kind);
  const from = drafts[draftIndex];
  const base = choice === PAIR_NONE ? null : baseIdentity(proposal, kind, choice);
  if (from === undefined) return [...stored];
  const others = stored.filter(
    (pair) =>
      pair.kind !== kind ||
      (pair.draft !== from && (base == null || pair.base !== base || !drafts.includes(pair.draft))),
  );
  return base === undefined ? others : [...others, { kind, draft: from, base }];
}

/** The base line or step a draft's is kept paired with: null for none, undefined with no such pairing. */
export function pairedWith(
  stored: readonly StoredPair[],
  draft: Draft,
  proposal: VariantProposalOut,
  kind: 'line' | 'step',
  draftIndex: number,
): string | null | undefined {
  const drafts = draftIdentities(draft, kind);
  const from = drafts[draftIndex];
  const pair = stored.find((other) => other.kind === kind && other.draft === from);
  if (pair === undefined || pair.base === null) return pair?.base;
  // Its base line went to one paired later (`restoredPairs`).
  const last = stored.findLast(
    (other) => other.kind === kind && other.base === pair.base && drafts.includes(other.draft),
  );
  if (last !== pair) return undefined;
  const items = kind === 'line' ? proposal.base_lines : proposal.base_steps;
  return items[baseIdentities(proposal, kind).indexOf(pair.base)]?.id;
}

/** What a base line or step is kept by; undefined for an id the base does not have. */
export function baseIdentity(
  proposal: VariantProposalOut,
  kind: 'line' | 'step',
  id: string,
): string | undefined {
  const items = kind === 'line' ? proposal.base_lines : proposal.base_steps;
  return baseIdentities(proposal, kind)[items.findIndex((item) => item.id === id)];
}

/** A draft as stored, with the form's key of each of its lines and steps, in order. */
export interface KeyedDraft {
  draft: Draft;
  keys: Record<'lines' | 'steps', string[]>;
}

/**
 * The kept pairings once the form stored the draft again: an edit may move or reword the line one is kept
 * by, which the form's key still names. With those of base lines put in the draft since (`added`). One of a
 * line taken off goes with it; one the draft did not have already stays as it is, for the cook to be told.
 */
export function movedPairs(
  stored: readonly StoredPair[],
  was: KeyedDraft,
  now: KeyedDraft,
  added: ReadonlyMap<string, Pick<StoredPair, 'kind' | 'base'>>,
): StoredPair[] {
  const list = { line: 'lines', step: 'steps' } as const;
  const before = {
    line: draftIdentities(was.draft, 'line'),
    step: draftIdentities(was.draft, 'step'),
  };
  const after = {
    line: draftIdentities(now.draft, 'line'),
    step: draftIdentities(now.draft, 'step'),
  };
  const moved = stored.flatMap((pair) => {
    const index = before[pair.kind].indexOf(pair.draft);
    if (index < 0) return [pair];
    const key = was.keys[list[pair.kind]][index];
    const draft = after[pair.kind][now.keys[list[pair.kind]].indexOf(key ?? '')];
    return draft === undefined ? [] : [{ ...pair, draft }];
  });
  for (const [key, { kind, base }] of added) {
    const draft = after[kind][now.keys[list[kind]].indexOf(key)];
    if (draft !== undefined && !moved.some((pair) => pair.kind === kind && pair.draft === draft))
      moved.push({ kind, draft, base });
  }
  return moved;
}

/**
 * The kept pairings, for the draft and base as they are now. One whose line or step is gone from
 * either, or is no longer read, is left out: it is never given to another line. So is one whose base
 * line or step was paired with another since: each goes to one, and the pairings are kept oldest first.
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
    const found: [number, string | null][] = [];
    for (const pair of stored.toReversed()) {
      if (pair.kind !== kind) continue;
      const index = drafts.indexOf(pair.draft);
      const baseId = pair.base === null ? null : items[bases.indexOf(pair.base)]?.id;
      if (index < 0 || !read.has(index) || baseId === undefined) continue;
      if (found.some(([line, base]) => line === index || (base !== null && base === baseId)))
        continue;
      found.push([index, baseId]);
    }
    return new Map(found.reverse());
  };
  return { lines: restore('line'), steps: restore('step') };
}

/**
 * All that a proposal would do and leave out, to tell whether it is the one the cook checked. The ids
 * minted for added lines and steps differ each time it is made, so each is replaced by its place. A hash:
 * it is kept on the device, which is no place for the recipe's text.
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
    ...(proposal.new_tags.length > 0 ? [proposal.new_tags] : []),
  ]);
  operations.forEach((op, i) => {
    const minted = op.op === 'add_line' ? op.line.id : op.op === 'add_step' ? op.step.id : null;
    if (minted) text = text.replaceAll(JSON.stringify(minted), `"added ${i}"`);
  });
  return hash(text, 0) + hash(text, 1);
}

/** 53 bits of a text (cyrb53): to tell two apart, not to keep one secret. */
function hash(text: string, seed: number): string {
  let [a, b] = [0xdeadbeef ^ seed, 0x41c6ce57 ^ seed];
  for (let i = 0; i < text.length; i++) {
    const code = text.charCodeAt(i);
    a = Math.imul(a ^ code, 2654435761);
    b = Math.imul(b ^ code, 1597334677);
  }
  a = Math.imul(a ^ (a >>> 16), 2246822507) ^ Math.imul(b ^ (b >>> 13), 3266489909);
  b = Math.imul(b ^ (b >>> 16), 2246822507) ^ Math.imul(a ^ (a >>> 13), 3266489909);
  return (4294967296 * (2097151 & b) + (a >>> 0)).toString(36).padStart(11, '0');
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
    const what = text ? ` (“${isolated(text)}”)` : '';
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

/** The tags of a draft the cook asked to create (`Choices.tags`): one renamed or taken off since is not. */
export function tagsToCreate(asked: readonly string[], draft: Draft | null | undefined): string[] {
  const keys = new Set(asked.map(nameKey));
  return (draft?.tags ?? []).flatMap((tag) => (keys.has(nameKey(tag.name)) ? [tag.name] : []));
}

/** What the draft changes that a variant cannot store (#287): kept from the base. Null if nothing. */
export function notExpressedText(fields: readonly string[]): string | null {
  if (fields.length === 0) return null;
  const words = fields.map(fieldWords);
  const list =
    words.length === 1 ? words[0] : `${words.slice(0, -1).join(', ')} and ${words.at(-1)}`;
  return `Not saved on the variant: ${list}. A variant cannot change these yet; it keeps the original recipe’s.`;
}

/** The body to save an import as a variant of a saved recipe. */
export function saveAsVariantBody(proposal: VariantProposalOut, name: string): SaveAsVariantIn {
  // The operations go back as the server proposed them: what the cook saw is what is saved, and
  // only while the draft is as it was then (`updated_at`: a 409 otherwise).
  return {
    base_recipe_id: proposal.base.recipe_id,
    name: name.trim(),
    operations: proposal.operations as SaveAsVariantIn['operations'],
    updated_at: proposal.draft_updated_at,
    create_tags: proposal.new_tags,
  };
}

export const counted = (count: number, one: string, many = `${one}s`) =>
  `${count} ${count === 1 ? one : many}`;

/** Whether a pairing or a place in the proposal is a guess, for the cook to check. */
export const guessesIn = (proposal: VariantProposalOut): number =>
  [...proposal.lines, ...proposal.steps].filter((row) => !row.certain).length;

/** Pairings the cook chose whose lines are gone or changed, so that they are not dropped in silence. */
export const droppedText = (count: number): string =>
  count === 1
    ? 'A pairing you chose no longer applies'
    : `${count} pairings you chose no longer apply`;

/** A detail a variant sets of its own, in words: "Servings: 8". */
export interface DetailRow {
  key: string;
  text: string;
}

const seconds = (value: number | null | undefined) =>
  value == null ? 'none' : `${minutes(value)} min`;

/** Whether a line of a draft uses a variant of its sub-recipe, whose name is then needed to show it. */
export const usesVariants = (draft: Draft | null | undefined): boolean =>
  (draft?.lines ?? []).some((line) => line.sub_recipe_variant_id != null);

/** The times, servings, weight and tags the proposal sets, which its rows do not show. */
export function detailRows(proposal: VariantProposalOut, draft: Draft): DetailRow[] {
  const rows: DetailRow[] = [];
  for (const op of proposal.operations) {
    if (op.op !== 'set_meta') continue;
    if ('work_time_s' in op)
      rows.push({ key: 'work', text: `Work time: ${seconds(op.work_time_s)}` });
    if ('total_time_s' in op)
      rows.push({ key: 'total', text: `Total time: ${seconds(op.total_time_s)}` });
    if ('complexity' in op)
      rows.push({ key: 'complexity', text: `Complexity: ${op.complexity ?? 'none'}` });
    if ('servings_low' in op) {
      const servings = [op.servings_low, op.servings_high].filter((n) => n != null).join('–');
      rows.push({ key: 'servings', text: `Servings: ${servings || 'none'}` });
    }
    if ('measured_weight_g' in op)
      rows.push({
        key: 'weight',
        text: `Weight: ${op.measured_weight_g == null ? 'none' : `${op.measured_weight_g} g`}`,
      });
  }
  const added = proposal.operations.filter((op) => op.op === 'add_tag').length;
  if (added > 0) {
    // The operation has only the tag's id: the draft's tags name those it may be.
    const names = (draft.tags ?? [])
      .flatMap((tag) => (tag.name ? isolated(tag.name) : []))
      .join(', ');
    rows.push({ key: 'tags', text: `${counted(added, 'tag')} added, of: ${names}` });
  }
  const created = proposal.new_tags;
  if (created.length > 0)
    rows.push({
      key: 'new-tags',
      text: `${counted(created.length, 'new tag')}, created when this is saved: ${created.map(isolated).join(', ')}`,
    });
  return rows;
}

/**
 * Whether a draft line or step is instead of one of the base's, or as well (#378): asked only where the
 * server guessed that it is instead, so where both readings are open.
 */
export interface PairQuestion {
  kind: 'line' | 'step';
  draftIndex: number;
  baseId: string;
  /** What the base has, and what the variant lists, in words. */
  before: string;
  after: string;
  /** The base line's group ("in Icing", the name set apart), when the base has more than one (#471). */
  where: string | null;
  /** The base step's number. */
  stepNumber: number | null;
  answer: 'instead' | 'as-well' | null;
}

/**
 * The questions a proposal leaves open, and those the cook has answered, so that an answer can be
 * changed. `plain` is the proposal without the cook's pairings. A variant written out in full has none:
 * what it does not list is left out either way, so both readings are the same recipe.
 */
export function pairQuestions(
  plain: VariantProposalOut,
  proposal: VariantProposalOut,
  pairs: Pairs,
  draft: Draft,
  names: ReadonlyMap<string, string>,
  recipeTitles: ReadonlyMap<string, string>,
  variantNames: ReadonlyMap<string, string>,
): PairQuestion[] {
  if (proposal.draft_holds !== 'changes_only') return [];
  const groups = baseGroups(proposal);
  const guessed = new Map<string, { kind: 'line' | 'step'; row: ProposalRow }>();
  for (const from of [plain, proposal]) {
    const rows = proposalRows(from, draft, names, recipeTitles, variantNames);
    for (const kind of ['line', 'step'] as const) {
      for (const row of kind === 'line' ? rows.lines : rows.steps) {
        const answered = (kind === 'line' ? pairs.lines : pairs.steps).has(row.draftIndex ?? -1);
        // Without an answer, only what the proposal shown guesses is asked.
        if (row.guess && row.baseId !== null && row.draftIndex !== null)
          if (from === proposal || answered) guessed.set(row.key, { kind, row });
      }
    }
  }
  return [...guessed.values()].flatMap(({ kind, row }): PairQuestion[] => {
    const answer = (kind === 'line' ? pairs.lines : pairs.steps).get(row.draftIndex!);
    // Paired by hand with another of the base's: settled there.
    if (answer !== undefined && answer !== null && answer !== row.baseId) return [];
    const at = proposal.base_steps.findIndex((step) => step.id === row.baseId);
    return [
      {
        kind,
        draftIndex: row.draftIndex!,
        baseId: row.baseId!,
        before: row.before ?? '',
        after: row.after ?? '',
        where: kind === 'line' ? (groups.get(row.baseId!) ?? null) : null,
        stepNumber: kind === 'step' ? at + 1 : null,
        answer: answer === undefined ? null : answer === null ? 'as-well' : 'instead',
      },
    ];
  });
}

/** An import read beside this one as its variant. */
export interface FoundVariant {
  id: string;
  title: string;
}

/** The imports in review read as variants of `baseId`, in the order listed. */
export function variantsOf(imports: readonly ImportSummaryOut[], baseId: string): FoundVariant[] {
  return imports
    .filter((item) => item.variant_of_import === baseId && item.id !== baseId)
    .map((item) => ({ id: item.id, title: item.title ?? 'Untitled variant' }));
}

/** A variant on its base's page: ticked or not, its name, and its proposal once it is in. */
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
  /** Questions of `pairQuestions` not answered yet. */
  open: number;
  /** Being edited in place: what is to be checked is shown once that is done. */
  editing: boolean;
}

/** Whether the cook must say that they checked the proposal: it leaves something out, or lost a pairing. */
const mustCheck = (item: Pick<BatchItem, 'proposal' | 'dropped' | 'acknowledged'>): boolean =>
  !item.acknowledged && (item.dropped > 0 || (item.proposal?.problems.length ?? 0) > 0);

/**
 * What each ticked variant still needs before it can be saved, by its id; one that can go has none.
 * Its proposal must be in, its questions answered, its name its own, and what it leaves out checked.
 */
export function batchNeeds(items: readonly BatchItem[]): Record<string, string> {
  const needs: Record<string, string> = {};
  const seen = new Set<string>();
  for (const item of items) {
    if (!item.ticked) continue;
    const key = nameKey(item.name);
    const need = item.failed
      ? item.failed === 'draft'
        ? 'its draft could not be loaded: untick it, or reload'
        : 'its changes could not be worked out: untick it, or reload'
      : item.proposal === null
        ? 'working out its changes…'
        : item.open > 0
          ? `answer ${counted(item.open, 'question')}`
          : key === ''
            ? 'give it a name'
            : seen.has(key)
              ? 'another variant has this name'
              : titleProblem(item.name) !== null
                ? `shorten its name (at most ${MAX_TITLE} characters)`
                : mustCheck(item)
                  ? `${item.editing ? 'finish editing, then ' : ''}check ${counted(item.proposal.problems.length || item.dropped, 'point')}`
                  : null;
    if (key !== '') seen.add(key);
    if (need !== null) needs[item.id] = need;
  }
  return needs;
}

/** The batch save's body: each ticked variant with its name and the operations it showed. */
export function batchBody(items: readonly BatchItem[]): SaveWithVariationsIn {
  const ticked = items.filter((item) => item.ticked && item.proposal !== null);
  return {
    variations: ticked.map((item) => ({
      import_id: item.id,
      name: item.name.trim(),
      operations: item.proposal!.operations as SaveAsVariantIn['operations'],
      updated_at: item.proposal!.draft_updated_at,
      create_tags: item.proposal!.new_tags,
    })),
    base_updated_at: ticked[0]?.proposal?.base.import_updated_at ?? null,
  };
}

/** Why a save or a proposal was refused, in a sentence; `place` names a variant by its index. */
export function failureText(error: unknown, place: (index: number) => string = () => ''): string {
  const { reason, problems } = apiError(error);
  if (reason === null) return checkServer('Not saved');
  const loc = problems?.[0]?.loc ?? [];
  const at = loc.indexOf('variations');
  const index = loc[at + 1];
  const where =
    at >= 0 && typeof index === 'number'
      ? place(index)
      : loc.includes('base_import')
        ? 'The original recipe: '
        : '';
  return `${where}${sentence(reason)}`;
}
