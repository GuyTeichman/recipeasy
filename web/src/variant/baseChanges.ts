/**
 * A variant's own details whose value on the base changed since it set them (#287 Q4): what the
 * variant says for each, the texts to compare, and its patch with one given back to the base. Pure.
 */
import type {
  BaseChangeOut,
  BaseChangeOutField,
  ExtraYieldWas,
  YieldWas,
} from '../api/generated/recipeasy.schemas';
import { yieldWithAside } from '../recipe/format';
import type { Operation } from './patch';

export type OwnDetail = BaseChangeOutField;
export type DetailValue = BaseChangeOut['base_now'];

/** Each detail as the banner names it. */
export const DETAIL_LABELS: Record<OwnDetail, string> = {
  description: 'Description',
  notes: 'Notes',
  tin_size: 'Tin size',
  main_yield: 'Yield',
  extra_yields: 'Other yields',
};

/** The set_meta fields each detail is stored in. */
const FIELDS: Record<OwnDetail, readonly string[]> = {
  description: ['description'],
  notes: ['notes'],
  tin_size: ['tin_size'],
  main_yield: ['yield_quantity', 'yield_unit', 'yield_label'],
  extra_yields: ['extra_yields'],
};

type MetaOp = Extract<Operation, { op: 'set_meta' }>;
const isMeta = (op: Operation): op is MetaOp => op.op === 'set_meta';
const sets = (op: MetaOp, detail: OwnDetail) => FIELDS[detail].some((field) => field in op);

/**
 * What the variant sets for itself for `detail`, from its stored operations (the last set_meta that
 * sets it wins, as resolution reads them): null for a value it clears, undefined if it sets none.
 */
export function ownValue(
  operations: readonly Operation[],
  detail: OwnDetail,
): DetailValue | undefined {
  const last = operations.filter(isMeta).findLast((op) => sets(op, detail));
  if (last === undefined) return undefined;
  switch (detail) {
    case 'main_yield':
      return {
        quantity: last.yield_quantity ?? null,
        unit: last.yield_unit ?? null,
        label: last.yield_label ?? null,
      };
    case 'extra_yields':
      return last.extra_yields ?? [];
    default:
      return last[detail] ?? null;
  }
}

/** "24", "2.5", "1.25": at most two decimals, as the backend writes a yield's amount. */
const amount = (value: number) => String(Math.round(value * 100) / 100);

/**
 * A detail's value as lines of text, as the recipe page words it: a text as it is, a main yield as
 * "24 cupcakes" (else its label), each extra yield with its note and tin beside it. None is [].
 */
export function detailTexts(value: DetailValue | undefined): string[] {
  if (value === null || value === undefined) return [];
  if (typeof value === 'string') return [value];
  if (Array.isArray(value)) {
    return value.map((extra: ExtraYieldWas) =>
      yieldWithAside(`${amount(extra.quantity)} ${extra.unit}`, extra.note, extra.tin),
    );
  }
  const main: YieldWas = value;
  if (main.quantity !== null && main.unit !== null)
    return [`${amount(main.quantity)} ${main.unit}`];
  return main.label === null ? [] : [main.label];
}

/**
 * The other detail giving `detail` back takes with it: a variant's own main yield needs its own extra
 * yields (patch format v2), so the yields go back together. Null when it goes back alone.
 */
export function alsoGivenBack(
  operations: readonly Operation[],
  detail: OwnDetail,
): OwnDetail | null {
  const metas = operations.filter(isMeta);
  const ownMain = metas.some((op) => sets(op, 'main_yield'));
  if (detail === 'main_yield' && metas.some((op) => sets(op, 'extra_yields')))
    return 'extra_yields';
  if (detail === 'extra_yields' && ownMain) return 'main_yield';
  return null;
}

/**
 * The variant's patch with `detail` given back to the base ("Use the original's"): the detail, and
 * what goes with it, taken out of every set_meta setting it, a set_meta left setting nothing dropped.
 * Every other operation and field is sent back exactly as stored, so nothing else changes. The record
 * of what the base said goes too; the server writes it anyway, ignoring one a client sends.
 */
export function givenBack(operations: readonly Operation[], detail: OwnDetail): Operation[] {
  const also = alsoGivenBack(operations, detail);
  const details = also === null ? [detail] : [detail, also];
  const fields = new Set(details.flatMap((d) => FIELDS[d]));
  return operations.flatMap((op) => {
    if (!isMeta(op) || !details.some((d) => sets(op, d))) return [op];
    const kept = Object.fromEntries(Object.entries(op).filter(([field]) => !fields.has(field)));
    const was = Object.fromEntries(
      Object.entries(op.base_was ?? {}).filter(([key]) => !details.includes(key as OwnDetail)),
    );
    delete kept.base_was;
    const left = Object.keys(kept).filter((field) => field !== 'op');
    if (left.length === 0) return [];
    return [(Object.keys(was).length > 0 ? { ...kept, base_was: was } : kept) as Operation];
  });
}
