import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { ComboOption } from './combo';
import { Combobox } from './Combobox';

const TAGS: ComboOption[] = [
  { id: 'bread', label: 'Bread' },
  { id: 'cake', label: 'Cake' },
  { id: 'cookies', label: 'Cookies' },
  { id: 'soup', label: 'Soup', names: ['potage'] },
];

function renderCombo(options: ComboOption[] = TAGS) {
  const onPick = vi.fn<(option: ComboOption) => void>();
  const onCancel = vi.fn<() => void>();
  render(
    <Combobox
      label="Tagged"
      options={options}
      emptyReason="No recipe has a tag yet."
      onPick={onPick}
      onCancel={onCancel}
    />,
  );
  return { onPick, onCancel, box: screen.getByRole('combobox', { name: 'Tagged' }) };
}

const options = () =>
  within(screen.getByRole('listbox', { hidden: true }))
    .queryAllByRole('option')
    .map((option) => option.textContent);

describe('Combobox', () => {
  it('takes focus and opens as it appears, labelled and controlling its list', () => {
    const { box } = renderCombo();
    expect(box).toHaveFocus();
    expect(box).toHaveAttribute('aria-expanded', 'true');
    expect(box).toHaveAttribute('aria-autocomplete', 'list');
    const list = screen.getByRole('listbox', { name: 'Tagged' });
    expect(box).toHaveAttribute('aria-controls', list.id);
    expect(options()).toEqual(['Bread', 'Cake', 'Cookies', 'Soup']);
  });

  it('filters as you type, by name or another name', () => {
    const { box } = renderCombo();
    fireEvent.change(box, { target: { value: 'co' } });
    expect(options()).toEqual(['Cookies']);
    fireEvent.change(box, { target: { value: 'pot' } });
    // Found through another name, which the option shows.
    expect(options()).toEqual(['Soup (potage)']);
    fireEvent.change(box, { target: { value: 'zz' } });
    expect(screen.getByRole('status')).toHaveTextContent('Nothing matches.');
    expect(box).toHaveAttribute('aria-expanded', 'false');
  });

  it('moves through the options with the arrows and picks with Enter', () => {
    const { box, onPick } = renderCombo();
    const active = () => document.getElementById(box.getAttribute('aria-activedescendant')!);
    expect(active()).toHaveTextContent('Bread');
    fireEvent.keyDown(box, { key: 'ArrowDown' });
    expect(active()).toHaveTextContent('Cake');
    expect(active()).toHaveAttribute('aria-selected', 'true');
    fireEvent.keyDown(box, { key: 'ArrowUp' });
    fireEvent.keyDown(box, { key: 'ArrowUp' });
    // Up from the first wraps to the last.
    expect(active()).toHaveTextContent('Soup');
    fireEvent.keyDown(box, { key: 'Enter' });
    expect(onPick.mock.calls).toEqual([[TAGS[3]]]);
  });

  it('picks an option by click or tap', () => {
    const { onPick } = renderCombo();
    fireEvent.click(screen.getByRole('option', { name: 'Cookies' }));
    expect(onPick.mock.calls).toEqual([[TAGS[2]]]);
  });

  it('closes with Escape, then clears the text, then gives up', () => {
    const { box, onCancel } = renderCombo();
    fireEvent.change(box, { target: { value: 'c' } });
    fireEvent.keyDown(box, { key: 'Escape' });
    expect(box).toHaveAttribute('aria-expanded', 'false');
    expect(box).toHaveValue('c');
    fireEvent.keyDown(box, { key: 'Escape' });
    expect(box).toHaveValue('');
    expect(onCancel).not.toHaveBeenCalled();
    fireEvent.keyDown(box, { key: 'Escape' });
    expect(onCancel).toHaveBeenCalledOnce();
  });

  it('does nothing on Enter with the list closed', () => {
    const { box, onPick } = renderCombo();
    fireEvent.keyDown(box, { key: 'Escape' });
    fireEvent.keyDown(box, { key: 'Enter' });
    expect(onPick).not.toHaveBeenCalled();
  });

  it('keeps the list open when its own background or scrollbar is pressed', () => {
    renderCombo();
    // A prevented mousedown leaves focus in the input, so the list doesn't blur shut.
    expect(fireEvent.mouseDown(screen.getByRole('listbox'))).toBe(false);
  });

  it('scrolls the active option into view as the arrows move it', () => {
    const scrolled: string[] = [];
    const original = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = function (this: Element) {
      scrolled.push(this.textContent ?? '');
    };
    try {
      const { box } = renderCombo();
      fireEvent.keyDown(box, { key: 'ArrowUp' });
      expect(scrolled.at(-1)).toBe('Soup');
      fireEvent.keyDown(box, { key: 'ArrowDown' });
      expect(scrolled.at(-1)).toBe('Bread');
    } finally {
      Element.prototype.scrollIntoView = original;
    }
  });

  it('reopens on a tap after Escape closed it', () => {
    const { box } = renderCombo();
    fireEvent.keyDown(box, { key: 'Escape' });
    fireEvent.click(box);
    expect(box).toHaveAttribute('aria-expanded', 'true');
  });

  it('says why there is nothing to choose, as a status a screen reader hears', () => {
    renderCombo([]);
    expect(screen.getByRole('status')).toHaveTextContent('No recipe has a tag yet.');
  });
});
