import { type KeyboardEvent, useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { matchedAlias, matchOptions, type ComboOption } from './combo';

interface MultiComboboxProps {
  /** Names the box ("Has tags"); its chosen chips and options are labelled from it. */
  label: string;
  options: ComboOption[];
  /** The chosen ids, in the order picked. */
  selected: string[];
  onChange: (selected: string[]) => void;
  /** A chosen id's name, including one no longer among the options (deleted). */
  nameOf: (id: string) => string;
  /** The options are still loading, so an empty list means nothing yet. */
  loading?: boolean;
  /** Most that can be chosen (the API's limit); none is offered past it. */
  max?: number;
}

/**
 * Pick several from a list by typing: the WAI-ARIA combobox pattern with a listbox popup. Chosen
 * items show as chips before the input, each with a remove button. Keys: Down/Up move through the
 * options (opening them), Enter picks, Escape closes (then clears the text), Backspace in an empty
 * box removes the last chip. Picking or removing is announced, since the list changes silently.
 */
export function MultiCombobox({
  label,
  options,
  selected,
  onChange,
  nameOf,
  loading = false,
  max = Infinity,
}: MultiComboboxProps) {
  const id = useId();
  const inputId = `${id}-input`;
  const listId = `${id}-list`;
  const labelId = `${id}-label`;
  const input = useRef<HTMLInputElement>(null);
  const chipList = useRef<HTMLUListElement>(null);
  // After a chip's own button removes it, the chip to focus next (by position), once it re-renders.
  const focusChipAt = useRef<number | null>(null);
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [announcement, setAnnouncement] = useState('');

  const full = selected.length >= max;
  const matches = full ? [] : matchOptions(options, query, selected);
  const activeIndex = matches.length === 0 ? -1 : Math.min(active, matches.length - 1);
  const shown = open && matches.length > 0;
  const optionId = (index: number) => `${id}-option-${index}`;

  // aria-activedescendant moves the highlight but never scrolls: keep the active option in view.
  useEffect(() => {
    if (shown)
      document.getElementById(optionId(activeIndex))?.scrollIntoView?.({ block: 'nearest' });
  });

  // A chip removed by its own button hands focus to the next chip's button (or the last one), so
  // removing several in a row stays put; only with no chips left does focus go to the input.
  // A layout effect, so one left over from the render before cannot run with the chip still there.
  useLayoutEffect(() => {
    const at = focusChipAt.current;
    if (at === null) return;
    focusChipAt.current = null;
    const buttons = chipList.current?.querySelectorAll<HTMLButtonElement>('button') ?? [];
    const next = buttons[Math.min(at, buttons.length - 1)];
    if (next !== undefined) next.focus();
    else input.current?.focus();
  }, [selected]);

  function pick(option: ComboOption) {
    onChange([...selected, option.id]);
    setQuery('');
    setActive(0);
    setAnnouncement(`${option.label} added to ${label}.`);
    input.current?.focus();
  }

  function remove(removed: string) {
    onChange(selected.filter((other) => other !== removed));
    setAnnouncement(`${nameOf(removed)} removed from ${label}.`);
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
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
      case 'Enter': {
        const option = shown ? matches[activeIndex] : undefined;
        if (option !== undefined) {
          event.preventDefault();
          pick(option);
        }
        break;
      }
      case 'Escape':
        if (open) setOpen(false);
        else setQuery('');
        break;
      case 'Backspace': {
        const last = selected.at(-1);
        if (query === '' && last !== undefined) {
          event.preventDefault();
          remove(last);
        }
        break;
      }
    }
  }

  // Why the list is empty, said aloud as well as shown.
  const emptyReason = loading
    ? 'Loading…'
    : full
      ? `At most ${max} can be chosen.`
      : query.trim() !== ''
        ? 'Nothing matches.'
        : 'Nothing left to choose.';

  return (
    <div className="combo">
      <label id={labelId} htmlFor={inputId} className="filter-label">
        {label}
      </label>
      <div className="combo-field">
        {selected.length > 0 && (
          <ul ref={chipList} className="chips" aria-label={`${label}, chosen`}>
            {selected.map((chosen, index) => (
              <li key={chosen}>
                <bdi>{nameOf(chosen)}</bdi>
                <button
                  type="button"
                  className="chip-remove"
                  aria-label={`Remove ${nameOf(chosen)} from ${label}`}
                  onClick={() => {
                    focusChipAt.current = index;
                    remove(chosen);
                  }}
                >
                  ×
                </button>
              </li>
            ))}
          </ul>
        )}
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
          autoComplete="off"
          enterKeyHint="done"
          placeholder="Type to find…"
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
      </div>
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
            <li
              key={option.id}
              id={optionId(index)}
              role="option"
              aria-selected={index === activeIndex}
              onClick={() => pick(option)}
            >
              <bdi>{optionText(option, query)}</bdi>
            </li>
          ))}
      </ul>
      {open && matches.length === 0 && (
        <p role="status" className="muted combo-empty">
          {emptyReason}
        </p>
      )}
      <p className="sr-only" aria-live="polite">
        {announcement}
      </p>
    </div>
  );
}

/** An option's name, with "(wholemeal)" after one found only through another name. */
function optionText(option: ComboOption, query: string): string {
  const alias = matchedAlias(option, query);
  return alias === null ? option.label : `${option.label} (${alias})`;
}
