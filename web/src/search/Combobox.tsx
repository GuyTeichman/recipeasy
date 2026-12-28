import { type KeyboardEvent, useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { matchedAlias, matchOptions, type ComboOption } from './combo';

interface ComboboxProps {
  /** Names the box and its list ("With ingredient"). */
  label: string;
  options: ComboOption[];
  /** Why there are no options at all: still loading, could not load, none exist. */
  emptyReason: string;
  /** Said under the box, and read out with it. */
  hint?: string;
  /** A short list to scroll rather than type in: a phone's keyboard stays down. */
  short?: boolean;
  onPick: (option: ComboOption) => void;
  /** Stops choosing; omitted where the box stays (a form's own Cancel does that), with no button. */
  onCancel?: () => void;
}

/**
 * Pick one from a list by typing: the WAI-ARIA combobox pattern with a listbox popup. It appears when
 * asked for, so it takes focus and opens at once. Keys: Down/Up move through the options (opening
 * them), Home/End go to the first and last while no text is typed, Enter picks, Escape closes them, then clears the text, then cancels.
 */
export function Combobox({
  label,
  options,
  emptyReason,
  hint,
  short = false,
  onPick,
  onCancel,
}: ComboboxProps) {
  const id = useId();
  const inputId = `${id}-input`;
  const listId = `${id}-list`;
  const labelId = `${id}-label`;
  const hintId = `${id}-hint`;
  const statusId = `${id}-status`;
  const input = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(true);
  const [active, setActive] = useState(0);

  const matches = matchOptions(options, query, []);
  const activeIndex = matches.length === 0 ? -1 : Math.min(active, matches.length - 1);
  const shown = open && matches.length > 0;
  const nothing = options.length === 0 ? emptyReason : 'Nothing matches.';
  const status = open && matches.length === 0 ? nothing : '';
  const describedBy = [hint && hintId, status && statusId].filter(Boolean).join(' ');
  const optionId = (index: number) => `${id}-option-${index}`;

  // Before the paint: a key typed right after the choice that opened this lands in the box.
  useLayoutEffect(() => input.current?.focus(), []);

  // aria-activedescendant moves the highlight but never scrolls: keep the active option in view.
  useEffect(() => {
    if (shown)
      document.getElementById(optionId(activeIndex))?.scrollIntoView?.({ block: 'nearest' });
  });

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    // An input method is composing: its keys choose a word, not an option. (Safari ends the
    // composition before the Enter that did it, which only the old key code still tells.)
    if (event.nativeEvent.isComposing || event.keyCode === 229) return;
    switch (event.key) {
      case 'ArrowDown':
      case 'ArrowUp': {
        event.preventDefault();
        if (!open) {
          setOpen(true);
          setActive(event.key === 'ArrowDown' ? 0 : Math.max(matches.length - 1, 0));
        } else if (matches.length > 0) {
          const step = event.key === 'ArrowDown' ? 1 : -1;
          setActive((activeIndex + step + matches.length) % matches.length);
        }
        break;
      }
      case 'Home':
      case 'End':
        // With text typed they move the caret, as in any box.
        if (shown && query === '') {
          event.preventDefault();
          setActive(event.key === 'Home' ? 0 : matches.length - 1);
        }
        break;
      case 'Enter': {
        // Never on to a form around it: Enter picks, or does nothing (#388).
        event.preventDefault();
        const option = shown ? matches[activeIndex] : undefined;
        if (option !== undefined) onPick(option);
        break;
      }
      case 'Escape':
        if (open) setOpen(false);
        else if (query !== '') setQuery('');
        else onCancel?.();
        break;
    }
  }

  return (
    <div className="combo">
      <label id={labelId} htmlFor={inputId} className="combo-label">
        {label}
      </label>
      <div className="combo-row">
        <input
          ref={input}
          id={inputId}
          type="text"
          dir="auto"
          role="combobox"
          className="combo-input"
          aria-autocomplete="list"
          aria-expanded={shown}
          aria-controls={listId}
          aria-activedescendant={shown ? optionId(activeIndex) : undefined}
          // The status too: when the box opens with nothing to choose, it is heard as focus lands.
          aria-describedby={describedBy === '' ? undefined : describedBy}
          autoComplete="off"
          inputMode={short ? 'none' : undefined}
          enterKeyHint="done"
          placeholder={short ? 'Choose…' : 'Type to find…'}
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setActive(0);
            setOpen(true);
          }}
          onFocus={() => setOpen(true)}
          // A tap reopens it after Escape; a phone has no arrow keys.
          onClick={() => setOpen(true)}
          onBlur={() => setOpen(false)}
          onKeyDown={onKeyDown}
        />
        {onCancel !== undefined && (
          <button type="button" className="button-link" onClick={onCancel}>
            Cancel
          </button>
        )}
      </div>
      {hint !== undefined && (
        <p id={hintId} className="muted combo-hint">
          {hint}
        </p>
      )}
      <ul
        role="listbox"
        id={listId}
        aria-labelledby={labelId}
        className="combo-list"
        hidden={!shown}
        // Keep focus in the input, so the list stays open: for a pick, and for its scrollbar too.
        onMouseDown={(event) => event.preventDefault()}
      >
        {shown &&
          matches.map((option, index) => (
            // The keys work from the box (aria-activedescendant), where the focus stays: an option is only clicked.
            // oxlint-disable-next-line jsx-a11y/click-events-have-key-events
            <li
              key={option.id}
              id={optionId(index)}
              role="option"
              aria-selected={index === activeIndex}
              onClick={() => onPick(option)}
            >
              <bdi>{optionText(option, query)}</bdi>
            </li>
          ))}
      </ul>
      {/* Why the list is empty, said aloud as well as shown. Always there, and only its text changes:
          many screen readers skip a region that appears already filled. */}
      <p role="status" id={statusId} className="muted combo-hint">
        {status}
      </p>
    </div>
  );
}

/** An option's name, with "(wholemeal)" after one found only through another name. */
function optionText(option: ComboOption, query: string): string {
  const alias = matchedAlias(option, query);
  const named = alias === null ? option.label : `${option.label} (${alias})`;
  return option.detail === undefined ? named : `${named} · ${option.detail}`;
}
