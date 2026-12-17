import { useId, useRef, useState, type KeyboardEvent } from 'react';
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
}

/**
 * Pick several from a list by typing: the WAI-ARIA combobox pattern with a listbox popup. Chosen
 * items show as chips before the input, each with a remove button. Keys: Down/Up move through the
 * options (opening them), Enter picks, Escape closes (then clears the text), Backspace in an empty
 * box removes the last chip. Picking or removing is announced, since the list changes silently.
 */
export function MultiCombobox({ label, options, selected, onChange, nameOf }: MultiComboboxProps) {
  const id = useId();
  const inputId = `${id}-input`;
  const listId = `${id}-list`;
  const labelId = `${id}-label`;
  const input = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [announcement, setAnnouncement] = useState('');

  const matches = matchOptions(options, query, selected);
  const activeIndex = matches.length === 0 ? -1 : Math.min(active, matches.length - 1);
  const shown = open && matches.length > 0;
  const optionId = (index: number) => `${id}-option-${index}`;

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
    input.current?.focus();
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

  return (
    <div className="combo">
      <label id={labelId} htmlFor={inputId} className="filter-label">
        {label}
      </label>
      <div className="combo-field">
        {selected.length > 0 && (
          <ul className="chips" aria-label={`${label}, chosen`}>
            {selected.map((chosen) => (
              <li key={chosen}>
                {nameOf(chosen)}
                <button
                  type="button"
                  className="chip-remove"
                  aria-label={`Remove ${nameOf(chosen)} from ${label}`}
                  onClick={() => remove(chosen)}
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
      >
        {shown &&
          matches.map((option, index) => (
            <li
              key={option.id}
              id={optionId(index)}
              role="option"
              aria-selected={index === activeIndex}
              // Keep focus in the input, so the list stays open for the next pick.
              onMouseDown={(event) => event.preventDefault()}
              onClick={() => pick(option)}
            >
              {optionText(option, query)}
            </li>
          ))}
      </ul>
      {open && matches.length === 0 && (
        <p className="muted combo-empty">
          {query.trim() === '' ? 'Everything is already chosen.' : 'Nothing matches.'}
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
