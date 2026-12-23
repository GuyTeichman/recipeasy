import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { useState } from 'react';
import { describe, expect, it } from 'vitest';
import type { ComboOption } from './combo';
import { justAfter } from '../test/justAfter';
import { MultiCombobox } from './MultiCombobox';

const TAGS: ComboOption[] = [
  { id: 'bread', label: 'Bread' },
  { id: 'cake', label: 'Cake' },
  { id: 'cookies', label: 'Cookies' },
  { id: 'soup', label: 'Soup', names: ['potage'] },
];

/** The box with real state, as a filter holds it; `picked` reads what it was told. */
function renderCombo(
  initial: string[] = [],
  extra: { options?: ComboOption[]; loading?: boolean; max?: number } = {},
) {
  const picked: { current: string[] } = { current: initial };
  function Harness() {
    const [selected, setSelected] = useState(initial);
    return (
      <MultiCombobox
        label="Has tags"
        options={extra.options ?? TAGS}
        loading={extra.loading}
        max={extra.max}
        selected={selected}
        nameOf={(id) => TAGS.find((tag) => tag.id === id)?.label ?? 'A deleted tag'}
        onChange={(next) => {
          picked.current = next;
          setSelected(next);
        }}
      />
    );
  }
  render(<Harness />);
  return { picked, box: screen.getByRole('combobox', { name: 'Has tags' }) };
}

const options = () =>
  within(screen.getByRole('listbox', { hidden: true }))
    .queryAllByRole('option')
    .map((option) => option.textContent);

const chips = () =>
  screen.queryByRole('list', { name: 'Has tags, chosen' })
    ? within(screen.getByRole('list', { name: 'Has tags, chosen' }))
        .getAllByRole('listitem')
        .map((item) => item.firstChild?.textContent)
    : [];

describe('MultiCombobox', () => {
  it('follows the combobox pattern: labelled, controlling its listbox, closed until used', () => {
    const { box } = renderCombo();
    expect(box).toHaveAttribute('aria-expanded', 'false');
    expect(box).toHaveAttribute('aria-autocomplete', 'list');
    const list = screen.getByRole('listbox', { hidden: true });
    expect(box).toHaveAttribute('aria-controls', list.id);
    expect(document.getElementById(list.getAttribute('aria-labelledby')!)).toHaveTextContent(
      'Has tags',
    );
    expect(list).not.toBeVisible();
  });

  it('opens on focus and filters as you type, by name or another name', () => {
    const { box } = renderCombo();
    fireEvent.focus(box);
    expect(box).toHaveAttribute('aria-expanded', 'true');
    expect(options()).toEqual(['Bread', 'Cake', 'Cookies', 'Soup']);
    fireEvent.change(box, { target: { value: 'co' } });
    expect(options()).toEqual(['Cookies']);
    fireEvent.change(box, { target: { value: 'pot' } });
    // Found through another name, which the option shows.
    expect(options()).toEqual(['Soup (potage)']);
    expect(screen.getByRole('option', { name: 'Soup (potage)' })).toBeInTheDocument();
    fireEvent.change(box, { target: { value: 'zz' } });
    expect(screen.getByText('Nothing matches.')).toBeInTheDocument();
    expect(box).toHaveAttribute('aria-expanded', 'false');
  });

  it('moves through the options with the arrows and picks with Enter, several in turn', () => {
    const { box, picked } = renderCombo();
    fireEvent.keyDown(box, { key: 'ArrowDown' });
    expect(box).toHaveAttribute('aria-expanded', 'true');
    const active = () => document.getElementById(box.getAttribute('aria-activedescendant')!);
    expect(active()).toHaveTextContent('Bread');
    expect(active()).toHaveAttribute('aria-selected', 'true');
    fireEvent.keyDown(box, { key: 'ArrowDown' });
    expect(active()).toHaveTextContent('Cake');
    fireEvent.keyDown(box, { key: 'ArrowUp' });
    fireEvent.keyDown(box, { key: 'ArrowUp' });
    // Up from the first wraps to the last.
    expect(active()).toHaveTextContent('Soup');

    fireEvent.keyDown(box, { key: 'Enter' });
    expect(picked.current).toEqual(['soup']);
    expect(chips()).toEqual(['Soup']);
    // A picked option is no longer offered; the list stays open for the next.
    expect(options()).toEqual(['Bread', 'Cake', 'Cookies']);

    fireEvent.change(box, { target: { value: 'ca' } });
    fireEvent.keyDown(box, { key: 'Enter' });
    expect(picked.current).toEqual(['soup', 'cake']);
    expect(box).toHaveValue('');
    expect(screen.getByText('Cake added to Has tags.')).toBeInTheDocument();
  });

  it('picks an option by click or tap', () => {
    const { box, picked } = renderCombo();
    fireEvent.focus(box);
    fireEvent.click(screen.getByRole('option', { name: 'Cookies' }));
    expect(picked.current).toEqual(['cookies']);
  });

  it('removes the last chip with Backspace in an empty box, and any chip with its button', () => {
    const { box, picked } = renderCombo(['bread', 'cake', 'soup']);
    fireEvent.change(box, { target: { value: 'x' } });
    fireEvent.keyDown(box, { key: 'Backspace' });
    // Text to delete first: the chips stay.
    expect(picked.current).toEqual(['bread', 'cake', 'soup']);

    fireEvent.change(box, { target: { value: '' } });
    fireEvent.keyDown(box, { key: 'Backspace' });
    expect(picked.current).toEqual(['bread', 'cake']);
    expect(screen.getByText('Soup removed from Has tags.')).toBeInTheDocument();

    // A chip's own button hands focus to the next chip, so removing several stays put.
    fireEvent.click(screen.getByRole('button', { name: 'Remove Bread from Has tags' }));
    expect(chips()).toEqual(['Cake']);
    expect(screen.getByRole('button', { name: 'Remove Cake from Has tags' })).toHaveFocus();
    fireEvent.click(screen.getByRole('button', { name: 'Remove Cake from Has tags' }));
    expect(chips()).toEqual([]);
    expect(box).toHaveFocus();
  });

  it('hands focus on from a chip removed the moment the box shows', async () => {
    let show = () => {};
    function Later() {
      const [selected, setSelected] = useState<string[] | null>(null);
      show = () => setSelected(['bread', 'cake']);
      if (selected === null) return null;
      return (
        <MultiCombobox
          label="Has tags"
          options={TAGS}
          selected={selected}
          nameOf={(id) => TAGS.find((tag) => tag.id === id)!.label}
          onChange={setSelected}
        />
      );
    }
    render(<Later />);
    setTimeout(show);
    const button = (name: string) =>
      screen.queryByRole('button', { name: `Remove ${name} from Has tags` });
    await justAfter(
      () => button('Bread') !== null,
      () => button('Bread')!.click(),
    );
    await waitFor(() => expect(chips()).toEqual(['Cake']));
    expect(button('Cake')).toHaveFocus();
  });

  it('closes with Escape, then clears the text with a second Escape', () => {
    const { box } = renderCombo();
    fireEvent.change(box, { target: { value: 'c' } });
    fireEvent.keyDown(box, { key: 'Escape' });
    expect(box).toHaveAttribute('aria-expanded', 'false');
    expect(box).toHaveValue('c');
    fireEvent.keyDown(box, { key: 'Escape' });
    expect(box).toHaveValue('');
  });

  it('does nothing on Enter with the list closed, so a form is not submitted by surprise', () => {
    const { box, picked } = renderCombo();
    fireEvent.keyDown(box, { key: 'Enter' });
    expect(picked.current).toEqual([]);
  });

  it('keeps the list open when its own background or scrollbar is pressed', () => {
    const { box } = renderCombo();
    fireEvent.focus(box);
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
    fireEvent.focus(box);
    fireEvent.keyDown(box, { key: 'Escape' });
    expect(box).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(box);
    expect(box).toHaveAttribute('aria-expanded', 'true');
  });

  it('says why the list is empty, as a status a screen reader hears', () => {
    renderCombo([], { options: [], loading: true });
    fireEvent.focus(screen.getByRole('combobox'));
    expect(screen.getByRole('status')).toHaveTextContent('Loading…');
  });

  it('says when nothing is left to choose', () => {
    renderCombo([], { options: [] });
    fireEvent.focus(screen.getByRole('combobox'));
    expect(screen.getByRole('status')).toHaveTextContent('Nothing left to choose.');
  });

  it('offers nothing more once the most allowed are chosen, and says so', () => {
    const { box } = renderCombo(['bread', 'cake'], { max: 2 });
    fireEvent.focus(box);
    expect(box).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByRole('status')).toHaveTextContent('At most 2 can be chosen.');
  });

  it('names a chosen id that is no longer an option', () => {
    renderCombo(['gone']);
    expect(chips()).toEqual(['A deleted tag']);
  });
});
