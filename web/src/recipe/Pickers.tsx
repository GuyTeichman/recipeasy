import { type KeyboardEvent, useEffect, useRef, useState } from 'react';
import { DisplayPreference } from '../api/generated/recipeasy.schemas';
import { formatFactor, scaleLabel, UNIT_LABELS } from './format';
import { MenuButton, type MenuItem } from './Menu';
import { ScaleAmount } from './ScaleAmount';
import type { Scale } from './scale';
import { PRESETS, type ScaleControlProps, useScaleInput } from './useScaleInput';

const PANEL_LABELS: Record<Scale['kind'], string> = {
  factor: 'Scale by a factor',
  yield: 'Scale to a yield',
  weight: 'Scale to a weight',
};

/**
 * The recipe page's scale, closed to one button that says the scale in use. Its menu has the usual
 * factors; any other factor, a target yield and a target weight are typed in a small panel under it.
 */
export function ScalePicker({ scale, ...props }: ScaleControlProps & { scale: Scale | null }) {
  const input = useScaleInput(props);
  // Each opening of the panel is counted, so choosing again what is open already takes focus there.
  const [opened, setOpened] = useState(0);
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const field = useRef<HTMLInputElement>(null);
  const done = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (opened === 0) return;
    (field.current ?? done.current)?.focus();
    field.current?.select();
  }, [opened]);

  const openPanel = (kind: Scale['kind']) => {
    input.choose(kind);
    setOpen(true);
    setOpened((count) => count + 1);
  };
  const closePanel = () => {
    setOpen(false);
    root.current?.querySelector<HTMLElement>('.menu-button')?.focus();
  };
  /** Puts the number typed to use. One that cannot be used stays, with what it needs, to be put right. */
  const finish = () => {
    if (field.current !== null && !input.valid) {
      field.current.focus();
      return;
    }
    input.flush();
    closePanel();
  };
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === 'Escape') {
      input.drop();
      closePanel();
    } else if (event.key === 'Enter' && event.target === field.current) {
      finish();
    } else {
      return;
    }
    event.preventDefault();
  };

  const factor = scale === null ? 1 : scale.kind === 'factor' ? scale.value : null;
  const items: MenuItem[] = [
    ...PRESETS.map((value) => ({
      key: String(value),
      label: value === 0.5 ? '½×' : formatFactor(value),
      checked: factor === value,
      onSelect: () => {
        input.preset(value);
        setOpen(false);
      },
    })),
    {
      key: 'other',
      label: 'Other…',
      checked: factor !== null && !PRESETS.includes(factor),
      onSelect: () => openPanel('factor'),
    },
    ...(input.canTargetYield
      ? [
          {
            key: 'yield',
            label: 'To a yield…',
            checked: scale?.kind === 'yield',
            onSelect: () => openPanel('yield'),
          },
        ]
      : []),
    {
      key: 'weight',
      label: 'To a weight…',
      checked: scale?.kind === 'weight',
      onSelect: () => openPanel('weight'),
    },
  ];
  const label = scaleLabel(scale, props.yieldUnit);

  return (
    <div className="scale-picker" ref={root}>
      <MenuButton label={`Scale: ${label}`} items={items} className="picker">
        <span className="picker-value">{label}</span>
      </MenuButton>
      {open && (
        // The keys of the fields inside, caught as they bubble up: the group only listens.
        // oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
        <div
          className="scale-panel"
          role="group"
          aria-label={PANEL_LABELS[input.kind]}
          onKeyDown={onKeyDown}
        >
          {input.kind === 'weight' && !input.canTargetWeight ? (
            <p className="field-hint">{input.noWeightReason}</p>
          ) : (
            <ScaleAmount input={input} inputRef={field} />
          )}
          <button ref={done} type="button" className="button-link" onClick={finish}>
            Done
          </button>
        </div>
      )}
    </div>
  );
}

/** The recipe page's units, closed to one button that says the ones in use. */
export function UnitsPicker({
  units,
  disabled,
  onChange,
}: {
  units: DisplayPreference;
  disabled: boolean;
  onChange: (units: DisplayPreference) => void;
}) {
  return (
    <MenuButton
      label={`Units: ${UNIT_LABELS[units]}`}
      disabled={disabled}
      className="picker"
      items={Object.values(DisplayPreference).map((preference) => ({
        key: preference,
        label: UNIT_LABELS[preference],
        checked: units === preference,
        onSelect: () => onChange(preference),
      }))}
    >
      <span className="picker-value">{UNIT_LABELS[units]}</span>
    </MenuButton>
  );
}
