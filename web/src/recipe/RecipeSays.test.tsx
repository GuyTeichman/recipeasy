import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { LineView } from '../api/generated/recipeasy.schemas';
import { lineView } from '../test/builders';
import { asWritten, useRecipeSays } from './RecipeSays';

/** Three US large eggs (150 g), as the backend sends them translated: three of the kitchen's medium. */
const usEggs = lineView({
  id: 'egg',
  name: 'Egg',
  text: '3',
  weight_text: '150 g',
  item_size: 'l',
  region_tag: 'us',
  display_name: 'eggs',
  translation: {
    count: 3,
    count_text: '3',
    item_size: 'm',
    display_name: 'eggs',
    weight_text: '150 g',
  },
});

function Harness({ line }: { line: LineView }) {
  const says = useRecipeSays(line);
  return (
    <div data-testid="line">
      {says ? says.amount : 'not translated'}
      {says?.note}
    </div>
  );
}

describe('what the recipe says of a translated line (#345)', () => {
  it('writes the line as the recipe has it: its count, size, region and name', () => {
    expect(asWritten(usEggs)).toBe('3 large (US) eggs');
    // Typed in grams: the amount and the name alone.
    expect(asWritten(lineView({ name: 'Egg', text: '300 g', display_name: 'egg' }))).toBe(
      '300 g egg',
    );
  });

  it("says the recipe's amount at the scale shown, in its own sizes and region", () => {
    // The same three US large eggs at 2×: the backend sends 6 (300 g), given as five of the
    // kitchen's large (5 x 60 g = 300 g); the recipe says six of its own large, not three.
    const doubled = lineView({
      ...usEggs,
      text: '6',
      weight_text: '300 g',
      translation: { ...usEggs.translation!, count: 5, count_text: '5', item_size: 'l' },
    });
    expect(asWritten(doubled)).toBe('6 large (US) eggs');
    render(<Harness line={doubled} />);
    const amount = screen.getByRole('button', { name: '≈ 5 large' });
    expect(amount).toHaveAccessibleDescription('Recipe says: 6 large (US) eggs');
    fireEvent.click(amount);
    expect(screen.getByTestId('line')).toHaveTextContent('Recipe says: 6 large (US) eggs');
  });

  it('is a button that shows and hides it, named for the amount and described by it', () => {
    render(<Harness line={usEggs} />);
    const line = screen.getByTestId('line');
    const amount = screen.getByRole('button', { name: '≈ 3 medium' });
    // Read out with the button, and shown on hover, before it is ever opened.
    expect(amount).toHaveAccessibleDescription('Recipe says: 3 large (US) eggs');
    expect(amount).toHaveAttribute('title', 'Recipe says: 3 large (US) eggs');
    expect(amount).toHaveAttribute('aria-expanded', 'false');
    expect(line).not.toHaveTextContent('Recipe says');

    // A tap (or Enter or Space, which a button turns into a click).
    fireEvent.click(amount);
    expect(amount).toHaveAttribute('aria-expanded', 'true');
    const note = screen.getByText(/^Recipe says:/);
    expect(note).toHaveTextContent('Recipe says: 3 large (US) eggs');
    expect(amount).toHaveAttribute('aria-controls', note.id);

    fireEvent.click(amount);
    expect(amount).toHaveAttribute('aria-expanded', 'false');
    expect(line).not.toHaveTextContent('Recipe says');
  });

  it('is nothing for a line that is not translated', () => {
    render(
      <Harness line={lineView({ name: 'Egg', text: '2', item_size: 'xl', region_tag: 'us' })} />,
    );
    expect(screen.getByTestId('line')).toHaveTextContent('not translated');
    expect(screen.queryByRole('button')).toBeNull();
  });
});
