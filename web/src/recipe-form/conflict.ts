/**
 * An edit that started from an older revision of a recipe than the server now has (#106): what
 * changed where, field by field, and the request that overwrites the server's version on purpose.
 * Pure: the page fetches and shows. Nothing is merged on its own; the cook chooses.
 */
import { apiError } from '../api/errors';
import type { RecipeOut, RecipeReplace } from '../api/generated/recipeasy.schemas';
import { REGION_LABELS } from '../recipe/format';
import {
  type LineDraft,
  type LineItem,
  type RecipeDraft,
  type StepDraft,
  maybeTwoAmounts,
  textUnchanged,
  toRequest,
} from './draft';
import { SIZE_LABELS } from './lineLabel';

/**
 * One field that differs between the three versions: what it was when the edit began (`base`), the
 * edit (`mine`), and the server's version now (`current`). A line or step one of them does not
 * have is null there. Empty text is ''.
 */
export interface FieldChange {
  /** "title", "lines.<id or form key>", "lines.order", "steps.<id or form key>", "steps.order", "tags". */
  key: string;
  label: string;
  base: string | null;
  mine: string | null;
  current: string | null;
  /** Whether the edit, and the server's version, differ from `base` in what a save sends. */
  mineChanged: boolean;
  currentChanged: boolean;
}

type Side = 'base' | 'mine' | 'current';
type Versions<T> = Record<Side, T>;
const each = <T>(read: (side: Side) => T): Versions<T> => ({
  base: read('base'),
  mine: read('mine'),
  current: read('current'),
});

/** The draft's fields one by one, but for the yield's and servings' parts, each shown as one. */
type FieldKey =
  | Exclude<
      keyof RecipeDraft,
      | 'yieldQuantity'
      | 'yieldUnit'
      | 'yieldLabel'
      | 'servingsLow'
      | 'servingsHigh'
      | 'regionInferred' // says how the region was found, not what it is
      | 'lines'
      | 'steps'
      | 'tags' // these three are compared item by item, below
    >
  | 'yield'
  | 'servings';

const trimmed = (value: string) => value.trim();

/**
 * The recipe's own fields, in the form's order; one missing is a type error. Each has its words, and
 * the parts of the request it is saved as, which are what is compared.
 */
const FIELDS: Record<
  FieldKey,
  [label: string, read: (draft: RecipeDraft) => string, ...sent: (keyof RecipeReplace)[]]
> = {
  title: ['Title', (d) => trimmed(d.title), 'title'],
  description: ['Description', (d) => trimmed(d.description), 'description'],
  yield: [
    'Yield',
    (d) =>
      [trimmed(d.yieldQuantity), trimmed(d.yieldUnit), trimmed(d.yieldLabel)]
        .filter(Boolean)
        .join(' '),
    'yield_quantity',
    'yield_unit',
    'yield_label',
  ],
  extraYields: [
    'Other yields',
    (d) =>
      (d.extraYields ?? [])
        .map((e) =>
          [
            [trimmed(e.quantity), trimmed(e.unit)].filter(Boolean).join(' '),
            [trimmed(e.note), trimmed(e.tin)].filter(Boolean).join(', '),
          ]
            .filter(Boolean)
            .join(' — '),
        )
        .join('; '),
    'extra_yields',
  ],
  aliases: [
    'Also known as',
    (d) =>
      (d.aliases ?? [])
        .map((alias) => trimmed(alias.name))
        .filter(Boolean)
        .join(', '),
    'aliases',
  ],
  workTime: ['Work time (min)', (d) => trimmed(d.workTime), 'work_time_s'],
  totalTime: ['Total time (min)', (d) => trimmed(d.totalTime), 'total_time_s'],
  complexity: ['Complexity (1–10)', (d) => trimmed(d.complexity), 'complexity'],
  tinSize: ['Tin size', (d) => trimmed(d.tinSize), 'tin_size'],
  servings: [
    'Serves',
    (d) => [trimmed(d.servingsLow), trimmed(d.servingsHigh)].filter(Boolean).join('–'),
    'servings_low',
    'servings_high',
  ],
  measuredWeight: ['Weighs (g)', (d) => trimmed(d.measuredWeight), 'measured_weight_g'],
  source: ['Source', (d) => trimmed(d.source), 'source'],
  notes: ['Notes', (d) => trimmed(d.notes), 'notes'],
  region: ['Region', (d) => (d.region === null ? 'Unknown' : REGION_LABELS[d.region]), 'region'],
};

const NO_ITEM = '(none picked)';

/** Names of recipes and of their variants by id: a line holds only their ids. */
export type ItemNames = ReadonlyMap<string, string>;

const itemName = (item: LineItem, names: ItemNames) => names.get(item.id) ?? item.name;

/** What a line uses: "flour", "egg (size large)", "Pound cake (variant Lime)". */
function itemText({ item, itemSize }: LineDraft, names: ItemNames): string {
  if (item === null) return NO_ITEM;
  const name = itemName(item, names);
  if (item.kind === 'ingredient') {
    return itemSize === null ? name : `${name} (size ${SIZE_LABELS[itemSize]})`;
  }
  if (item.variantId === undefined) return name;
  const variant = names.get(item.variantId);
  return `${name} (${variant === undefined ? 'a variant' : `variant ${variant}`})`;
}

/** The number known to go with a line's amount; null when the server is to read it from the text. */
const knownNumber = (line: LineDraft) =>
  textUnchanged(line) ? (line.known?.quantity ?? null) : null;

/** A line in words: "200 g flour, sifted (optional)". */
function lineText(line: LineDraft, names: ItemNames): string {
  // A line saved without text shows its number.
  const amount = line.quantityText.trim() || String(knownNumber(line) ?? '');
  // Text that names its unit ("200 g", "a pinch") is not given it twice.
  const unit = line.unit !== null && !/\p{L}/u.test(amount) ? line.unit : '';
  const words = [amount, unit, itemText(line, names)].filter(Boolean).join(' ');
  const note = line.prepNote.trim();
  const group = line.groupLabel.trim();
  return `${group ? `${group}: ` : ''}${words}${note ? `, ${note}` : ''}${
    line.optional ? ' (optional)' : ''
  }`;
}

/** What an amount's text can hide, as far as known: "number 2, unit uk cup". */
function amountDetails(line: LineDraft): string {
  const number = knownNumber(line);
  return [
    number !== null && `number ${number}`,
    line.unit === null ? 'no unit picked' : `unit ${line.unit}`,
  ]
    .filter(Boolean)
    .join(', ');
}

/** A step in words: "Bake. (45 min, 180 °C) Uses: 200 g flour; ½ of step 1 (Mix.)". */
function stepText(step: StepDraft, draft: RecipeDraft, names: ItemNames): string {
  const extras = [
    step.duration.trim() && `${step.duration.trim()} min`,
    step.temperature.trim() && `${step.temperature.trim()} °${step.temperatureUnit}`,
  ].filter(Boolean);
  const portion = (key: string) => {
    const text = step.portions[key]?.trim();
    return text ? `${text} of ` : '';
  };
  const uses = [
    ...draft.lines
      .filter((line) => step.inputLineKeys.includes(line.key))
      .map((line) => portion(line.key) + lineText(line, names)),
    ...draft.steps.flatMap(({ key, text }, index) =>
      step.inputStepKeys.includes(key)
        ? [`${portion(key)}step ${index + 1} (${short(text.trim())})`]
        : [],
    ),
  ];
  return [
    step.text.trim(),
    extras.length > 0 && `(${extras.join(', ')})`,
    uses.length > 0 && `Uses: ${uses.join('; ')}`,
  ]
    .filter(Boolean)
    .join(' ');
}

/** Which lines a step uses, by their place in the list: two lines can read the same. */
const usedLines = (step: StepDraft, draft: RecipeDraft) =>
  draft.lines
    .flatMap(({ key }, index) =>
      step.inputLineKeys.includes(key) ? [`ingredient ${index + 1}`] : [],
    )
    .join(', ') || 'no ingredient';

const tagsText = (draft: RecipeDraft) =>
  draft.tags
    .map((tag) => tag.name.trim())
    .filter(Boolean)
    .sort((a, b) => a.localeCompare(b))
    .join(', ');

/** An item's stored id, or its form key when not saved yet. */
const idOf = (item: { key: string; id?: string }) => item.id ?? item.key;

/** Items by id. */
const byId = <T extends { key: string; id?: string }>(items: readonly T[]) =>
  new Map(items.map((item) => [idOf(item), item]));

const UNREADABLE = 'unreadable number';

/** A sent value as text to compare. A number that cannot be read is not the same as none. */
const comparable = (value: unknown) =>
  JSON.stringify(value, (_, part: unknown) => (Number.isNaN(part) ? UNREADABLE : part));

/**
 * What a save sends, to compare: every field, so none can be left out here. Lines and steps are by
 * id. A step's inputs are named by id, not by position, and in no order (they are a set).
 *
 * The number of an amount just typed is not sent: the server reads it from the text. It counts as
 * the one `stored` has for the same line, text and unit, so the same edit made twice is the same. Not
 * for the text the line had all along, where it may hold two amounts: typed again, it can be read as
 * another number than the one stored with it (`typedAmount`).
 */
function sentBody(draft: RecipeDraft, stored: RecipeDraft[] = []) {
  const storedLines = stored.flatMap((other) => other.lines);
  const body = toRequest({
    ...draft,
    lines: draft.lines.map((typed) => {
      const line = {
        ...typed,
        quantityText: typed.quantityText.trim(),
        unit: typed.unit?.trim() || null,
      };
      if (textUnchanged(line) || !/\p{N}/u.test(line.quantityText)) return line;
      const same = storedLines.find(
        (other) =>
          idOf(other) === idOf(line) &&
          other.quantityText === line.quantityText &&
          other.unit === line.unit,
      );
      const readAgain =
        maybeTwoAmounts(line.quantityText) &&
        stored
          .at(-1)
          ?.lines.some((o) => idOf(o) === idOf(line) && o.quantityText === line.quantityText);
      return same === undefined || readAgain ? line : { ...line, known: same.known };
    }),
  });
  const lineIds = draft.lines.map(idOf);
  const stepIds = draft.steps.map(idOf);
  return {
    body,
    lines: new Map(body.lines.map((line, index) => [lineIds[index]!, comparable(line)])),
    steps: new Map(
      body.steps.map((step, index) => [
        stepIds[index]!,
        comparable({
          ...step,
          input_lines: step.input_lines.map((i) => lineIds[i]).sort(),
          input_steps: step.input_steps.map((i) => stepIds[i]).sort(),
          portions: step.portions
            .map((p) => [p.line != null ? lineIds[p.line] : stepIds[p.step!], p.text].join(' '))
            .sort(),
        }),
      ]),
    ),
  };
}

/** Whether the items two versions both have are in the same order; one added or removed is no move. */
function sameOrder(one: string[], other: string[]): boolean {
  const shared = other.filter((id) => one.includes(id));
  return one.filter((id) => other.includes(id)).every((id, index) => id === shared[index]);
}

/** Ids in the order to show them: the base's, then the edit's new ones, then the server's. */
const allIds = (sides: Versions<Map<string, unknown>>) => [
  ...new Set([...sides.base.keys(), ...sides.mine.keys(), ...sides.current.keys()]),
];

const short = (text: string) => (text.length > 40 ? `${text.slice(0, 40).trimEnd()}…` : text);

/**
 * Every field that differs between the three versions, changed on either side, in the form's
 * order: the recipe's own fields, its lines, its steps, then its tags (as a set). Lines and steps
 * are matched by stored id; a changed order is one entry for the whole list (#313). A field the same
 * in all three is left out.
 *
 * Versions are compared by what a save sends, not by the words shown (#304), and two that differ
 * never read the same (`toldApart`).
 */
export function changedFields(
  base: RecipeDraft,
  mine: RecipeDraft,
  current: RecipeDraft,
  names: ItemNames = new Map(),
): FieldChange[] {
  const drafts = { base, mine, current };
  const sent = {
    base: sentBody(base),
    mine: sentBody(mine, [current, base]),
    current: sentBody(current),
  };
  const changes: FieldChange[] = [];
  /** `saved` is what each side sends, `details` what to add if the words alone read the same. */
  const add = (
    key: string,
    label: string,
    words: Versions<string | null>,
    saved: Versions<string | undefined | null> = words,
    details?: Versions<string>,
  ) => {
    // Numbers that cannot be read all compare alike, so there the words decide too.
    const compared = each((side) =>
      saved[side]?.includes(UNREADABLE) ? `${saved[side]} ${words[side]}` : saved[side],
    );
    const mineChanged = compared.mine !== compared.base;
    const currentChanged = compared.current !== compared.base;
    if (!mineChanged && !currentChanged) return;
    const shown = toldApart(words, compared, details);
    changes.push({ key, label, ...shown, mineChanged, currentChanged });
  };
  const addOrder = (key: string, label: string, ids: Versions<string[]>) => {
    const unchanged = 'As it was';
    const mineMoved = !sameOrder(ids.base, ids.mine);
    const how = !mineMoved
      ? ''
      : sameOrder(ids.mine, ids.current)
        ? ', in the same way'
        : ', in another way';
    add(key, label, {
      base: unchanged,
      mine: mineMoved ? 'Changed' : unchanged,
      current: sameOrder(ids.base, ids.current) ? unchanged : `Changed${how}`,
    });
  };

  for (const [key, [label, read, ...parts]] of Object.entries(FIELDS)) {
    // A draft from before extra yields leaves them to the server: saving it never changes them.
    if (key === 'extraYields' && mine.extraYields === undefined) continue;
    // Likewise a draft from before aliases (#268).
    if (key === 'aliases' && mine.aliases === undefined) continue;
    add(
      key,
      label,
      each((side) => read(drafts[side])),
      each((side) => comparable(parts.map((part) => sent[side].body[part]))),
    );
  }

  const lines = each((side) => byId(drafts[side].lines));
  for (const id of allIds(lines)) {
    const line = each((side) => lines[side].get(id));
    const item = (line.mine ?? line.current ?? line.base)?.item ?? null;
    add(
      `lines.${id}`,
      `Ingredient: ${item === null ? NO_ITEM : itemName(item, names)}`,
      each((side) => (line[side] ? lineText(line[side], names) : null)),
      each((side) => sent[side].lines.get(id)),
      each((side) => (line[side] ? amountDetails(line[side]) : '')),
    );
  }
  addOrder(
    'lines.order',
    'Order of the ingredients',
    each((side) => [...lines[side].keys()]),
  );

  const steps = each((side) => byId(drafts[side].steps));
  for (const id of allIds(steps)) {
    const step = each((side) => steps[side].get(id));
    add(
      `steps.${id}`,
      `Step: ${short((step.mine ?? step.current ?? step.base)?.text.trim() ?? '')}`,
      each((side) => (step[side] ? stepText(step[side], drafts[side], names) : null)),
      each((side) => sent[side].steps.get(id)),
      each((side) => (step[side] ? usedLines(step[side], drafts[side]) : '')),
    );
  }
  addOrder(
    'steps.order',
    'Order of the steps',
    each((side) => [...steps[side].keys()]),
  );

  add(
    'tags',
    'Tags',
    each((side) => tagsText(drafts[side])),
  );
  return changes;
}

/**
 * The words of each version, with more said where two that differ would read the same: first the
 * `details`, then, if that is not enough, only that they are saved differently ("A", "B").
 */
function toldApart(
  words: Versions<string | null>,
  compared: Versions<string | undefined | null>,
  details?: Versions<string>,
): Versions<string | null> {
  const versions = [...new Set([compared.base, compared.mine, compared.current])];
  const letters = each((side) => `saved differently: ${'ABC'[versions.indexOf(compared[side])]}`);
  let shown = words;
  for (const more of [details, letters]) {
    const alike = (one: Side, other: Side) =>
      shown[one] === shown[other] && compared[one] !== compared[other];
    if (!alike('base', 'mine') && !alike('base', 'current') && !alike('mine', 'current')) break;
    if (more === undefined) continue;
    const before = shown;
    shown = each((side) =>
      before[side] === null ? null : `${before[side]} (${more[side]})`.trim(),
    );
  }
  return shown;
}

/** The server's recipe from a 409 `revision_changed`; null for any other failure. */
export function revisionConflict(error: unknown): RecipeOut | null {
  const { status, code, info } = apiError(error);
  if (status !== 409 || code !== 'revision_changed') return null;
  return (info as { current?: RecipeOut }).current ?? null;
}

/** How many step photos the server's version has on steps the edit leaves out: saving it deletes them. */
export function droppedPhotos(mine: RecipeDraft, current: RecipeOut): number {
  const kept = new Set(mine.steps.flatMap((step) => (step.id === undefined ? [] : [step.id])));
  return current.steps
    .filter((step) => !kept.has(step.id))
    .reduce((count, step) => count + step.photos.length, 0);
}

/**
 * The PUT that saves the edit over the server's version, chosen by the cook: it expects the
 * server's revision now, so a save made after the conflict was shown is still caught. A line or
 * step the server has since removed goes as a new one (its old id names nothing any more).
 */
export function overwriteRequest(mine: RecipeDraft, current: RecipeOut): RecipeReplace {
  const body = toRequest(mine);
  const lineIds = new Set(current.lines.map((line) => line.id));
  const stepIds = new Set(current.steps.map((step) => step.id));
  return {
    ...body,
    lines: body.lines.map(({ id, ...line }) =>
      typeof id === 'string' && lineIds.has(id) ? { id, ...line } : line,
    ),
    steps: body.steps.map(({ id, ...step }) =>
      typeof id === 'string' && stepIds.has(id) ? { id, ...step } : step,
    ),
    expected_revision: current.revision,
  };
}
