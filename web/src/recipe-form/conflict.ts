/**
 * An edit that started from an older revision of a recipe than the server now has (#106): what
 * changed where, field by field, and the request that overwrites the server's version on purpose.
 * Pure: the page fetches and shows. Nothing is merged on its own; the cook chooses.
 */
import type { RecipeOut, RecipeReplace } from '../api/generated/recipeasy.schemas';
import { REGION_LABELS } from '../recipe/format';
import {
  type LineDraft,
  type LineItem,
  type RecipeDraft,
  type StepDraft,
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
  /** "title", "lines.<id or form key>", "steps.<id or form key>", "tags". */
  key: string;
  label: string;
  base: string | null;
  mine: string | null;
  current: string | null;
  /** Whether the edit, and the server's version, differ from `base` in what a save sends. */
  mineChanged: boolean;
  currentChanged: boolean;
}

type Versions<T> = Record<'base' | 'mine' | 'current', T>;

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

/** The recipe's own fields, in the form's order; one missing is a type error. */
const FIELDS: Record<FieldKey, [label: string, read: (draft: RecipeDraft) => string]> = {
  title: ['Title', (d) => trimmed(d.title)],
  description: ['Description', (d) => trimmed(d.description)],
  yield: [
    'Yield',
    (d) =>
      [trimmed(d.yieldQuantity), trimmed(d.yieldUnit), trimmed(d.yieldLabel)]
        .filter(Boolean)
        .join(' '),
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
  ],
  aliases: [
    'Also known as',
    (d) =>
      (d.aliases ?? [])
        .map((alias) => trimmed(alias.name))
        .filter(Boolean)
        .join(', '),
  ],
  workTime: ['Work time (min)', (d) => trimmed(d.workTime)],
  totalTime: ['Total time (min)', (d) => trimmed(d.totalTime)],
  complexity: ['Complexity (1–10)', (d) => trimmed(d.complexity)],
  tinSize: ['Tin size', (d) => trimmed(d.tinSize)],
  servings: [
    'Serves',
    (d) => [trimmed(d.servingsLow), trimmed(d.servingsHigh)].filter(Boolean).join('–'),
  ],
  measuredWeight: ['Weighs (g)', (d) => trimmed(d.measuredWeight)],
  source: ['Source', (d) => trimmed(d.source)],
  notes: ['Notes', (d) => trimmed(d.notes)],
  region: ['Region', (d) => (d.region === null ? 'Unknown' : REGION_LABELS[d.region])],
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

/**
 * A line in words: "200 g flour, sifted (optional)". `asSaved` adds the number and unit it is saved
 * with, which its amount's text can hide: "2 cups flour (saved as 2 uk cup)".
 */
function lineText(line: LineDraft, names: ItemNames, asSaved = false): string {
  const quantity = textUnchanged(line) ? (line.known?.quantity ?? null) : null;
  // A line saved without text shows its number.
  const amount = line.quantityText.trim() || String(quantity ?? '');
  // Text that names its unit ("200 g", "a pinch") is not given it twice.
  const unit = line.unit !== null && !/\p{L}/u.test(amount) ? line.unit : '';
  const words = [amount, unit, itemText(line, names)].filter(Boolean).join(' ');
  const note = line.prepNote.trim();
  const group = line.groupLabel.trim();
  const saved = [quantity, line.unit].filter((part) => part !== null).join(' ') || 'no number';
  return `${group ? `${group}: ` : ''}${words}${note ? `, ${note}` : ''}${
    line.optional ? ' (optional)' : ''
  }${asSaved ? ` (saved as ${saved})` : ''}`;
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

/**
 * What a save sends for each line and step, by id, as text to compare: every field, so none can be
 * left out here. A step's inputs are named by id, not by position, and in no order (they are a set).
 */
function sentItems(draft: RecipeDraft) {
  const body = toRequest({
    ...draft,
    // Spaces typed around an amount would also hide that its known number still goes with it.
    lines: draft.lines.map((line) => ({
      ...line,
      quantityText: line.quantityText.trim(),
      unit: line.unit?.trim() || null,
    })),
  });
  const lineIds = draft.lines.map(idOf);
  const stepIds = draft.steps.map(idOf);
  return {
    lines: new Map(body.lines.map((line, index) => [lineIds[index]!, JSON.stringify(line)])),
    steps: new Map(
      body.steps.map((step, index) => [
        stepIds[index]!,
        JSON.stringify({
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

/** Ids in the order to show them: the base's, then the edit's new ones, then the server's. */
function itemOrder(...sides: Map<string, unknown>[]): string[] {
  const seen = new Set<string>();
  for (const side of sides) for (const id of side.keys()) seen.add(id);
  return [...seen];
}

const short = (text: string) => (text.length > 40 ? `${text.slice(0, 40).trimEnd()}…` : text);

/**
 * Every field that differs between the three versions, changed on either side, in the form's
 * order: the recipe's own fields, its lines and steps (matched by stored id, so moving one is no
 * change), then its tags (as a set). A field the same in all three is left out. Lines and steps are
 * compared by what a save sends for them, not by the words shown (#304).
 */
export function changedFields(
  base: RecipeDraft,
  mine: RecipeDraft,
  current: RecipeDraft,
  names: ItemNames = new Map(),
): FieldChange[] {
  const changes: FieldChange[] = [];
  const add = (
    change: Pick<FieldChange, 'key' | 'label'> & Versions<string | null>,
    compared: Versions<string | null | undefined> = change,
  ) => {
    const mineChanged = compared.mine !== compared.base;
    const currentChanged = compared.current !== compared.base;
    if (mineChanged || currentChanged) changes.push({ ...change, mineChanged, currentChanged });
  };
  for (const [key, [label, read]] of Object.entries(FIELDS)) {
    // A draft from before extra yields leaves them to the server: saving it never changes them.
    if (key === 'extraYields' && mine.extraYields === undefined) continue;
    // Likewise a draft from before aliases (#268).
    if (key === 'aliases' && mine.aliases === undefined) continue;
    add({ key, label, base: read(base), mine: read(mine), current: read(current) });
  }
  const sides = <T extends { key: string; id?: string }>(pick: (d: RecipeDraft) => T[]) =>
    [byId(pick(base)), byId(pick(mine)), byId(pick(current))] as const;

  const [sentBase, sentMine, sentCurrent] = [sentItems(base), sentItems(mine), sentItems(current)];

  const lines = sides((d) => d.lines);
  for (const id of itemOrder(...lines)) {
    const [b, m, c] = lines.map((side) => side.get(id));
    const sent = {
      base: sentBase.lines.get(id),
      mine: sentMine.lines.get(id),
      current: sentCurrent.lines.get(id),
    };
    const words = (asSaved: boolean) => {
      const text = (line?: LineDraft) => (line ? lineText(line, names, asSaved) : null);
      return { base: text(b), mine: text(m), current: text(c) };
    };
    const plain = words(false);
    const looksSame =
      (sent.mine !== sent.base && plain.mine === plain.base) ||
      (sent.current !== sent.base && plain.current === plain.base);
    const item = (m ?? c ?? b)?.item ?? null;
    add(
      {
        key: `lines.${id}`,
        label: `Ingredient: ${item === null ? NO_ITEM : itemName(item, names)}`,
        ...(looksSame ? words(true) : plain),
      },
      sent,
    );
  }
  const steps = sides((d) => d.steps);
  for (const id of itemOrder(...steps)) {
    const [b, m, c] = steps.map((side) => side.get(id));
    const text = (step: StepDraft | undefined, draft: RecipeDraft) =>
      step === undefined ? null : stepText(step, draft, names);
    add(
      {
        key: `steps.${id}`,
        label: `Step: ${short((m ?? c ?? b)?.text.trim() ?? '')}`,
        base: text(b, base),
        mine: text(m, mine),
        current: text(c, current),
      },
      {
        base: sentBase.steps.get(id),
        mine: sentMine.steps.get(id),
        current: sentCurrent.steps.get(id),
      },
    );
  }
  add({
    key: 'tags',
    label: 'Tags',
    base: tagsText(base),
    mine: tagsText(mine),
    current: tagsText(current),
  });
  return changes;
}

/** The server's recipe from a 409 `revision_changed`; null for any other failure. */
export function revisionConflict(error: unknown): RecipeOut | null {
  const { status, info } = (error ?? {}) as {
    status?: number;
    info?: { code?: unknown; current?: RecipeOut };
  };
  if (status !== 409 || info?.code !== 'revision_changed' || info.current === undefined) {
    return null;
  }
  return info.current;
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
