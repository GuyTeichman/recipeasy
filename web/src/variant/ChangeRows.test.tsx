import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ChangeCard, LeftOutRow, ReadRow } from './ChangeRows';

const row = { id: 'row-oats', label: 'Ingredient 1', words: '200 g Rolled oats' };
const item = () => within(screen.getByRole('listitem', { name: 'Ingredient 1' }));

describe('a row to read', () => {
  it('says the line, and can be changed or left out by buttons named for it', () => {
    const onChange = vi.fn<() => void>();
    const onRemove = vi.fn<() => void>();
    render(
      <ReadRow {...row} onChange={onChange} onRemove={onRemove}>
        200 g Rolled oats
      </ReadRow>,
    );
    expect(item().getByText('200 g Rolled oats')).toBeInTheDocument();
    expect(item().queryByText('Added')).toBeNull();
    fireEvent.click(item().getByRole('button', { name: 'Change 200 g Rolled oats' }));
    expect(onChange).toHaveBeenCalledOnce();
    fireEvent.click(item().getByRole('button', { name: 'Leave out 200 g Rolled oats' }));
    expect(onRemove).toHaveBeenCalledOnce();
  });

  it('is marked when the variant added it, and then removed rather than left out', () => {
    render(
      <ReadRow {...row} added onRemove={() => undefined}>
        200 g Rolled oats
      </ReadRow>,
    );
    expect(item().getByText('Added')).toBeInTheDocument();
    expect(item().getByRole('button', { name: 'Remove 200 g Rolled oats' })).toBeInTheDocument();
    expect(item().queryByRole('button', { name: /^Change/ })).toBeNull();
  });
});

describe('a card to edit', () => {
  it('says nothing is changed until something is, and can be closed', () => {
    const onClose = vi.fn<() => void>();
    render(
      <ChangeCard {...row} onClose={onClose}>
        <input aria-label="Amount" />
      </ChangeCard>,
    );
    expect(item().getByText('No change yet')).toBeInTheDocument();
    expect(item().queryByText('Changed')).toBeNull();
    expect(item().queryByText(/^Was/)).toBeNull();
    expect(item().getByLabelText('Amount')).toBeInTheDocument();
    fireEvent.click(item().getByRole('button', { name: 'Close 200 g Rolled oats' }));
    expect(onClose).toHaveBeenCalledOnce();
  });

  it('says it is changed, what it was, and undoes it', () => {
    const onUndo = vi.fn<() => void>();
    render(
      <ChangeCard {...row} mark="changed" was="110 g Butter, melted" onUndo={onUndo}>
        <input aria-label="Amount" />
      </ChangeCard>,
    );
    expect(item().getByText('Changed')).toBeInTheDocument();
    expect(item().getByText('110 g Butter, melted').parentElement).toHaveTextContent(
      'Was: 110 g Butter, melted',
    );
    fireEvent.click(item().getByRole('button', { name: 'Undo the change to 200 g Rolled oats' }));
    expect(onUndo).toHaveBeenCalledOnce();
  });
});

describe('a row left out', () => {
  it('is struck through, says so, and is restored', () => {
    const onRestore = vi.fn<() => void>();
    render(
      <LeftOutRow {...row} onRestore={onRestore}>
        200 g Rolled oats
      </LeftOutRow>,
    );
    expect(item().getByText('200 g Rolled oats').closest('del')).not.toBeNull();
    expect(item().getByText('Left out')).toBeInTheDocument();
    fireEvent.click(item().getByRole('button', { name: 'Restore 200 g Rolled oats' }));
    expect(onRestore).toHaveBeenCalledOnce();
  });
});
