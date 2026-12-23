import { useEffect, useRef, useState } from 'react';
import {
  GRAMS_PER,
  isValidScale,
  MAX_FACTOR,
  parseAmount,
  type Scale,
  type WeightUnit,
  weightBase,
} from './scale';

/** The factors offered in one tap. */
export const PRESETS = [0.5, 1, 2, 3];
/** How long typing must pause before a typed value is sent, so "36" does not first ask for "3". */
export const TYPING_DELAY_MS = 300;

export interface ScaleControlProps {
  /** The factor the shown recipe is scaled by. */
  factor: number;
  /** The shown (scaled) yield, and its unit; null when the recipe has no yield to scale to. */
  yieldQuantity: number | null;
  yieldUnit: string | null;
  /** The shown (scaled) extra yields (#257), each a target the recipe can be scaled to as well. */
  extraYields?: readonly { quantity: number; unit: string }[];
  /** The extra yield's unit a target yield the page opened with is in; none for the main yield. */
  initialYieldUnit?: string;
  /** What the shown (scaled) recipe weighs; null when it was never weighed (#175). */
  measuredWeightG: number | null;
  /** Whether the backend takes a target weight against that measured weight (`targets_measured_weight`). */
  targetsMeasuredWeight: boolean;
  /** How the page was scaled when it opened (from the URL). */
  initialKind?: Scale['kind'];
  /** The unit of a target weight the page opened with. */
  initialWeightUnit?: WeightUnit;
  onChange: (scale: Scale | null) => void;
}

function trimmed(value: number): string {
  return String(Number(value.toFixed(2)));
}

/** A yield unit as the backend compares one: case and spacing aside. */
const unitKey = (unit: string) => unit.trim().split(/\s+/).join(' ').toLowerCase();

/** The unit a weight reads best in: kilograms from 1 kg up, else grams. */
const naturalUnit = (grams: number): WeightUnit => (grams >= 1000 ? 'kg' : 'g');

/**
 * What is typed to scale a recipe by a factor, to a target yield, or to a target weight (through its
 * measured weight), for the two controls that take it (ScaleControl, ScalePicker). Only valid values
 * are passed on.
 */
export function useScaleInput({
  factor,
  yieldQuantity,
  yieldUnit,
  extraYields = [],
  initialYieldUnit,
  measuredWeightG,
  targetsMeasuredWeight,
  initialKind = 'factor',
  initialWeightUnit,
  onChange,
}: ScaleControlProps) {
  // Every yield a target can be in: the main one (sent with no unit), then the extra ones (#257).
  const yields = [
    ...(yieldQuantity !== null && yieldUnit !== null
      ? [{ quantity: yieldQuantity, unit: yieldUnit, main: true }]
      : []),
    ...extraYields.map((extra) => ({ ...extra, main: false })),
  ];
  const canTargetYield = yields.length > 0;
  const opened =
    initialYieldUnit === undefined
      ? yields.findIndex((option) => option.main)
      : yields.findIndex(
          (option) => !option.main && unitKey(option.unit) === unitKey(initialYieldUnit),
        );
  const [yieldIndex, setYieldIndex] = useState(() => Math.max(opened, 0));
  const chosenYield = yields[yieldIndex] ?? yields[0];
  // The unscaled yield and weight: a target is checked through the factor it implies.
  const baseYield = chosenYield !== undefined ? chosenYield.quantity / factor : null;
  const baseWeight = weightBase(measuredWeightG, targetsMeasuredWeight, factor);
  const canTargetWeight = baseWeight !== null;
  // The weight shown now, in grams.
  const shownWeight = baseWeight === null ? null : baseWeight * factor;
  // A target in a yield this page does not offer (an extra yield's unit on a list without them) shows as a factor.
  const startKind =
    (initialKind === 'yield' && (!canTargetYield || opened < 0)) ||
    (initialKind === 'weight' && !canTargetWeight)
      ? 'factor'
      : initialKind;
  const [kind, setKind] = useState<Scale['kind']>(startKind);
  const [unit, setUnit] = useState<WeightUnit>(
    () => initialWeightUnit ?? naturalUnit(shownWeight ?? 0),
  );
  const shownIn = (next: Scale['kind'], inUnit: WeightUnit) =>
    trimmed(
      next === 'yield'
        ? (chosenYield?.quantity ?? 1)
        : next === 'weight'
          ? (shownWeight ?? 0) / GRAMS_PER[inUnit]
          : factor,
    );
  const [text, setText] = useState(() => shownIn(startKind, unit));
  const base = kind === 'weight' ? baseWeight : baseYield;
  const valid = isValidScale(kind, parseAmount(text), base, unit);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  // The typed value waiting for the pause in typing, if any.
  const pending = useRef<(() => void) | null>(null);
  useEffect(() => () => clearTimeout(timer.current), []);

  /** Forget a typed value not sent yet. */
  const drop = () => {
    clearTimeout(timer.current);
    pending.current = null;
  };
  /** Send a typed value now rather than after the pause. */
  const flush = () => {
    const send = pending.current;
    drop();
    send?.();
  };

  const choose = (next: Scale['kind']) => {
    drop();
    setKind(next);
    // Start from what is shown now, so switching changes nothing until the number is edited.
    setText(shownIn(next, unit));
  };

  const scaleOf = (amount: number, inUnit: WeightUnit): Scale | null => {
    if (kind === 'factor') return amount === 1 ? null : { kind, value: amount };
    if (kind === 'weight') return { kind, value: amount, unit: inUnit };
    return chosenYield === undefined || chosenYield.main
      ? { kind, value: amount }
      : { kind, value: amount, unit: chosenYield.unit };
  };

  const chooseYield = (index: number) => {
    drop();
    setYieldIndex(index);
    // The same batch in the other yield's terms: nothing changes until the number is edited.
    setText(trimmed(yields[index]?.quantity ?? 1));
  };

  const edit = (value: string) => {
    setText(value);
    drop();
    const amount = parseAmount(value);
    if (!isValidScale(kind, amount, base, unit)) return;
    const scale = scaleOf(amount, unit);
    pending.current = () => onChange(scale);
    timer.current = setTimeout(flush, TYPING_DELAY_MS);
  };

  const chooseUnit = (next: WeightUnit) => {
    drop();
    setUnit(next);
    // The same weight in the new unit: nothing changes until the number is edited.
    setText(shownIn('weight', next));
  };

  const preset = (value: number) => {
    setKind('factor');
    setText(trimmed(value));
    drop();
    onChange(value === 1 ? null : { kind: 'factor', value });
  };

  let hint = `Enter a number above 0, up to ${MAX_FACTOR}.`;
  if (kind !== 'factor' && base !== null) {
    // Three significant figures: 0.024 must not show as 0.02, which would be refused.
    const per = kind === 'weight' ? GRAMS_PER[unit] : 1;
    const low = String(Number((base / MAX_FACTOR / per).toPrecision(3)));
    const high = String(Number(((base * MAX_FACTOR) / per).toPrecision(3)));
    const label = kind === 'weight' ? unit : (chosenYield?.unit ?? '');
    hint = `Enter an amount from ${low} to ${high} ${label}.`.replace(' .', '.');
  }

  return {
    kind,
    text,
    valid,
    hint,
    yields,
    yieldIndex,
    unit,
    canTargetYield,
    canTargetWeight,
    /** Why it cannot be scaled to a weight, for when it cannot. */
    noWeightReason:
      measuredWeightG !== null
        ? 'Its yield is a weight already: scale it to yield.'
        : 'To scale to a weight, weigh the whole recipe and save it as its measured weight.',
    choose,
    chooseYield,
    chooseUnit,
    edit,
    preset,
    flush,
    drop,
  };
}

export type ScaleInput = ReturnType<typeof useScaleInput>;
