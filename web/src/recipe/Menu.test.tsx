import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { describe, expect, it, vi } from 'vitest';
import { MenuButton } from './Menu';

function setup() {
  const pick = vi.fn<(choice: string) => void>();
  const refused = vi.fn<() => void>();
  render(
    <MemoryRouter>
      <MenuButton
        label="Size: small"
        items={[
          { key: 'big', label: 'Big', checked: false, onSelect: () => pick('big') },
          { key: 'small', label: 'Small', checked: true, onSelect: () => pick('small') },
          { key: 'edit', label: 'Edit', to: '/edit' },
          {
            key: 'off',
            label: 'New',
            disabled: true,
            hint: 'Needs a connection',
            onSelect: refused,
          },
        ]}
      >
        Small
      </MenuButton>
      <button type="button">Elsewhere</button>
    </MemoryRouter>,
  );
  const button = screen.getByRole('button', { name: 'Size: small' });
  const key = (name: string) => fireEvent.keyDown(document.activeElement!, { key: name });
  return { button, key, pick, refused };
}

describe('MenuButton', () => {
  it('opens on the choice in use, moves with the arrow keys, and wraps', () => {
    const { button, key } = setup();
    expect(button).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(button);
    expect(button).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('menuitemradio', { name: 'Small' })).toHaveFocus();
    expect(screen.getByRole('menuitemradio', { name: 'Small' })).toBeChecked();
    key('ArrowDown');
    expect(screen.getByRole('menuitem', { name: 'Edit' })).toHaveFocus();
    key('End');
    expect(screen.getByRole('menuitem', { name: /New/ })).toHaveFocus();
    key('ArrowDown');
    expect(screen.getByRole('menuitemradio', { name: 'Big' })).toHaveFocus();
    key('ArrowUp');
    expect(screen.getByRole('menuitem', { name: /New/ })).toHaveFocus();
    key('Home');
    expect(screen.getByRole('menuitemradio', { name: 'Big' })).toHaveFocus();
  });

  it('opens from the button with the arrow keys: down on the choice, up on the last', () => {
    const { button, key } = setup();
    button.focus();
    key('ArrowUp');
    expect(screen.getByRole('menuitem', { name: /New/ })).toHaveFocus();
    key('Escape');
    expect(screen.queryByRole('menu')).toBeNull();
    expect(button).toHaveFocus();
    key('ArrowDown');
    expect(screen.getByRole('menuitemradio', { name: 'Small' })).toHaveFocus();
  });

  it('makes a choice once, closes, and gives focus back to the button', () => {
    const { button, pick } = setup();
    fireEvent.click(button);
    fireEvent.click(screen.getByRole('menuitemradio', { name: 'Big' }));
    expect(pick.mock.calls).toEqual([['big']]);
    expect(screen.queryByRole('menu')).toBeNull();
    expect(button).toHaveFocus();
  });

  it('does nothing for a disabled line, and says why it is', () => {
    const { button, refused } = setup();
    fireEvent.click(button);
    const line = screen.getByRole('menuitem', { name: /New/ });
    expect(line).toHaveAttribute('aria-disabled', 'true');
    expect(line).toHaveTextContent('Needs a connection');
    fireEvent.click(line);
    expect(refused).not.toHaveBeenCalled();
    expect(screen.getByRole('menu')).toBeVisible();
  });

  it('closes on a tap elsewhere, leaving focus where it went, and on Tab', () => {
    const { button, key } = setup();
    fireEvent.click(button);
    fireEvent.pointerDown(screen.getByRole('button', { name: 'Elsewhere' }));
    expect(screen.queryByRole('menu')).toBeNull();
    fireEvent.click(button);
    key('Tab');
    expect(screen.queryByRole('menu')).toBeNull();
    expect(button).toHaveFocus();
  });
});
