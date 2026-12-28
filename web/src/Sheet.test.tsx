import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { Sheet } from './Sheet';

function renderSheet() {
  const onClose = vi.fn<() => void>();
  render(
    <Sheet label="Invented sheet" onClose={onClose}>
      <p>Some text to select</p>
    </Sheet>,
  );
  const backdrop = screen.getByRole('dialog').parentElement!;
  return { onClose, backdrop };
}

describe('a tap outside the sheet', () => {
  it('closes it when the press starts and ends outside', () => {
    const { onClose, backdrop } = renderSheet();
    fireEvent.pointerDown(backdrop);
    fireEvent.click(backdrop);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('leaves it open after a drag from inside out, as in selecting text', () => {
    const { onClose, backdrop } = renderSheet();
    fireEvent.pointerDown(screen.getByText('Some text to select'));
    // The browser sends the click to what holds both ends: the backdrop.
    fireEvent.click(backdrop);
    expect(onClose).not.toHaveBeenCalled();
  });
});
