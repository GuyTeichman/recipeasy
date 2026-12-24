import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { RecipePhotoButton } from './RecipePhoto';

const URL = '/api/recipes/r1/photo?v=abc';
const thumbnail = () => screen.getByRole('button', { name: /^Enlarge/ });

describe('RecipePhotoButton', () => {
  it('shows a square of the photo, and the whole of it in a dialog once tapped', () => {
    render(<RecipePhotoButton url={URL} title="Rye crackers" />);
    expect(thumbnail()).toHaveAccessibleName('Enlarge: Photo of Rye crackers');
    // Fixed dimensions reserve its box before it loads.
    const small = thumbnail().querySelector('img')!;
    expect([small.getAttribute('width'), small.getAttribute('height')]).toEqual(['76', '76']);

    fireEvent.click(thumbnail());
    const dialog = screen.getByRole('dialog', { name: 'Photo of Rye crackers' });
    expect(within(dialog).getByRole('img', { name: 'Photo of Rye crackers' })).toHaveAttribute(
      'src',
      URL,
    );
    const close = within(dialog).getByRole('button', { name: 'Close' });
    expect(close).toHaveFocus();
    // Focus stays inside.
    fireEvent.keyDown(close, { key: 'Tab' });
    expect(close).toHaveFocus();
    fireEvent.click(close);
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(thumbnail()).toHaveFocus();
  });

  it('closes with Escape too, focus back on the thumbnail', () => {
    render(<RecipePhotoButton url={URL} title="Rye crackers" />);
    fireEvent.click(thumbnail());
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(thumbnail()).toHaveFocus();
  });

  it('says whose photo it is when it is the original recipe’s', () => {
    render(
      <RecipePhotoButton url={URL} title="Shortbread" caption="Photo of the original recipe" />,
    );
    expect(thumbnail()).toHaveAccessibleName(
      'Enlarge: Photo of Shortbread (Photo of the original recipe)',
    );
    fireEvent.click(thumbnail());
    expect(screen.getByRole('dialog')).toHaveTextContent('Photo of the original recipe');
  });

  it('shows nothing without a photo, or when it fails to load', () => {
    const { container, rerender } = render(<RecipePhotoButton url={null} title="Rye crackers" />);
    expect(container).toBeEmptyDOMElement();
    rerender(<RecipePhotoButton url={URL} title="Rye crackers" />);
    fireEvent.error(thumbnail().querySelector('img')!);
    expect(container).toBeEmptyDOMElement();
  });
});
