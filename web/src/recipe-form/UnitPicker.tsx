import { useLayoutEffect, useRef, useState } from 'react';
import type { UnitOut } from '../api/generated/recipeasy.schemas';
import { findUnit, groupUnits, isMultiple, MULTIPLE } from './units';

const OTHER = '__other__';
interface UnitPickerProps {
  id: string;
  /** Names the line in the typed unit's label: "line 2". */
  lineLabel: string;
  units: readonly UnitOut[];
  /** The line's unit as stored: a canonical name, an alias, free text, or null for none. */
  value: string | null;
  onChange: (unit: string | null) => void;
  /** Offer "× the recipe", for a sub-recipe line. */
  allowMultiple?: boolean;
  invalid?: boolean;
  describedBy?: string;
}

/**
 * Choose a line's unit from the backend's list, or type one. US and UK cups, pints and fluid ounces
 * are separate options labelled with their system; an unqualified "cup" already stored shows as the
 * US cup, as the backend reads it. Only a choice the user makes changes the stored value.
 */
export function UnitPicker({
  id,
  lineLabel,
  units,
  value,
  onChange,
  allowMultiple = false,
  invalid = false,
  describedBy,
}: UnitPickerProps) {
  const known = value === null ? null : findUnit(units, value);
  // Only a sub-recipe line offers the multiple; on any other line it is just typed text.
  const multiple = allowMultiple && value !== null && isMultiple(value);
  const freeText = value !== null && known === null && !multiple;
  const [typing, setTyping] = useState(freeText);
  // Set from outside (by the amount's text): show that unit, not a box opened for typing another.
  const [shown, setShown] = useState(value);
  if (value !== shown) {
    setShown(value);
    setTyping(freeText);
  }
  const change = (unit: string | null) => {
    setShown(unit);
    onChange(unit);
  };
  // Choosing "Other" goes on to typing it.
  const typedInput = useRef<HTMLInputElement>(null);
  const focusTyped = useRef(false);
  useLayoutEffect(() => {
    if (focusTyped.current) typedInput.current?.focus();
    focusTyped.current = false;
  });
  const selected = typing
    ? OTHER
    : value === null
      ? ''
      : multiple
        ? MULTIPLE
        : (known?.name ?? OTHER);

  return (
    <span className="unit-picker">
      <select
        id={id}
        value={selected}
        aria-invalid={invalid || undefined}
        aria-describedby={describedBy}
        onChange={(event) => {
          const next = event.target.value;
          if (next === OTHER) {
            // Start the typed unit empty rather than with the canonical name just left.
            setTyping(true);
            focusTyped.current = true;
            change(null);
            return;
          }
          setTyping(false);
          change(next === '' ? null : next);
        }}
      >
        <option value="">No unit</option>
        {allowMultiple && <option value={MULTIPLE}>× the recipe</option>}
        {groupUnits(units).map((group) => (
          <optgroup key={group.label} label={group.label}>
            {group.units.map((unit) => (
              <option key={unit.name} value={unit.name}>
                {unit.label}
              </option>
            ))}
          </optgroup>
        ))}
        <option value={OTHER}>Other (type it)…</option>
      </select>
      {typing && (
        <input
          ref={typedInput}
          type="text"
          dir="auto"
          aria-label={`Unit of ${lineLabel}, typed`}
          value={value ?? ''}
          placeholder="e.g. jar"
          onChange={(event) => change(event.target.value === '' ? null : event.target.value)}
        />
      )}
    </span>
  );
}
