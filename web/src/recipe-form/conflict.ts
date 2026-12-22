/**
 * An edit that started from an older revision of a recipe than the server now has (#106): what
 * changed where, field by field, and the request that overwrites the server's version on purpose.
 * Pure: the page fetches and shows. Nothing is merged on its own; the cook chooses.
 */
import type { RecipeOut, RecipeReplace } from '../api/generated/recipeasy.schemas';
import { REGION_LABELS } from '../recipe/format';
import { type LineDraft, type RecipeDraft, type StepDraft, toRequest } from './draft';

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
}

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

/** A line in words: "200 g flour, sifted (optional)". */
export function lineText(line: LineDraft): string {
  const amount = line.quantityText.trim();
  // Text that names its unit ("200 g", "a pinch") is not given it twice.
  const unit = line.unit !== null && !/\p{L}/u.test(amount) ? line.unit : '';
  const words = [amount, unit, line.item?.name ?? NO_ITEM].filter(Boolean).join(' ');
  const note = line.prepNote.trim();
  const group = line.groupLabel.trim();
  return `${group ? `${group}: ` : ''}${words}${note ? `, ${note}` : ''}${
    line.optional ? ' (optional)' : ''
  }`;
}

/** A step in words: "Bake. (45 min, 180 °C)". */
export function stepText(step: StepDraft): string {
  const extras = [
    step.duration.trim() && `${step.duration.trim()} min`,
    step.temperature.trim() && `${step.temperature.trim()} °${step.temperatureUnit}`,
  ].filter(Boolean);
  const text = step.text.trim();
  return extras.length > 0 ? `${text} (${extras.join(', ')})` : text;
}

const tagsText = (draft: RecipeDraft) =>
  draft.tags
    .map((tag) => tag.name.trim())
    .filter(Boolean)
    .sort((a, b) => a.localeCompare(b))
    .join(', ');

/** Items by stored id, or by form key for one not saved yet. */
const byId = <T extends { key: string; id?: string }>(items: readonly T[]) =>
  new Map(items.map((item) => [item.id ?? item.key, item]));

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
 * change), then its tags (as a set). A field the same in all three is left out.
 */
export function changedFields(
  base: RecipeDraft,
  mine: RecipeDraft,
  current: RecipeDraft,
): FieldChange[] {
  const changes: FieldChange[] = [];
  const add = (change: FieldChange) => {
    if (change.mine !== change.base || change.current !== change.base) changes.push(change);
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

  const lines = sides((d) => d.lines);
  for (const id of itemOrder(...lines)) {
    const [b, m, c] = lines.map((side) => side.get(id));
    const name = (m ?? c ?? b)?.item?.name ?? NO_ITEM;
    const text = (line: LineDraft | undefined) => (line === undefined ? null : lineText(line));
    add({
      key: `lines.${id}`,
      label: `Ingredient: ${name}`,
      base: text(b),
      mine: text(m),
      current: text(c),
    });
  }
  const steps = sides((d) => d.steps);
  for (const id of itemOrder(...steps)) {
    const [b, m, c] = steps.map((side) => side.get(id));
    const text = (step: StepDraft | undefined) => (step === undefined ? null : stepText(step));
    add({
      key: `steps.${id}`,
      label: `Step: ${short((m ?? c ?? b)?.text.trim() ?? '')}`,
      base: text(b),
      mine: text(m),
      current: text(c),
    });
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
