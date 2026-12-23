import { fireEvent, render, screen, within } from '@testing-library/react';
import { useState } from 'react';
import { MemoryRouter } from 'react-router';
import { describe, expect, it, vi } from 'vitest';
import type { DisplayPreference } from '../api/generated/recipeasy.schemas';
import { ScalePicker, UnitsPicker } from './Pickers';
import type { Scale } from './scale';
import type { ScaleControlProps } from './useScaleInput';

/** 24 cookies or 2 trays, weighing 600 g; the page's part (the scale in the URL) is a state here. */
function setup(props: Partial<ScaleControlProps> = {}, start: Scale | null = null) {
  const sent = vi.fn<(scale: Scale | null) => void>();
  function Page() {
    const [scale, setScale] = useState<Scale | null>(start);
    return (
      <ScalePicker
        scale={scale}
        factor={scale?.kind === 'factor' ? scale.value : 1}
        yieldQuantity={24}
        yieldUnit="cookies"
        extraYields={[{ quantity: 2, unit: 'trays' }]}
        measuredWeightG={600}
        targetsMeasuredWeight
        {...props}
        onChange={(next) => {
          sent(next);
          setScale(next);
        }}
      />
    );
  }
  render(
    <MemoryRouter>
      <Page />
    </MemoryRouter>,
  );
  return sent;
}

const button = () => screen.getByRole('button', { name: /^Scale: / });
function choose(name: string) {
  fireEvent.click(button());
  fireEvent.click(screen.getByRole('menuitemradio', { name }));
}

describe('ScalePicker', () => {
  it('offers the usual factors, any other, a yield and a weight, and says the scale in use', () => {
    const sent = setup();
    expect(button()).toHaveAccessibleName('Scale: 1×');
    fireEvent.click(button());
    expect(screen.getAllByRole('menuitemradio').map((item) => item.textContent)).toEqual([
      '½×',
      '1× ✓',
      '2×',
      '3×',
      'Other…',
      'To a yield…',
      'To a weight…',
    ]);
    fireEvent.click(screen.getByRole('menuitemradio', { name: '2×' }));
    expect(sent).toHaveBeenLastCalledWith({ kind: 'factor', value: 2 });
    expect(button()).toHaveAccessibleName('Scale: 2×');
    expect(button()).toHaveFocus();
    choose('1×');
    expect(sent).toHaveBeenLastCalledWith(null);
  });

  it('takes any other factor, checked as it is typed, and Enter puts it to use', () => {
    const sent = setup();
    choose('Other…');
    const field = screen.getByRole('textbox', { name: 'Factor' });
    expect(field).toHaveFocus();
    expect(field).toHaveValue('1');
    fireEvent.change(field, { target: { value: '0' } });
    expect(field).toHaveAccessibleDescription('Enter a number above 0, up to 1000.');
    fireEvent.change(field, { target: { value: '0.75' } });
    // Before the pause in typing: nothing is sent digit by digit.
    expect(sent).not.toHaveBeenCalled();
    fireEvent.keyDown(field, { key: 'Enter' });
    expect(sent.mock.calls).toEqual([[{ kind: 'factor', value: 0.75 }]]);
    expect(button()).toHaveAccessibleName('Scale: 0.75×');
    expect(button()).toHaveFocus();
    expect(screen.queryByRole('group')).toBeNull();
    fireEvent.click(button());
    expect(screen.getByRole('menuitemradio', { name: 'Other…' })).toBeChecked();
  });

  it('keeps the panel open on what it cannot use, until it is right or Escape gives it up', () => {
    const sent = setup();
    choose('Other…');
    const field = screen.getByRole('textbox', { name: 'Factor' });
    fireEvent.change(field, { target: { value: '1/3' } });
    fireEvent.keyDown(field, { key: 'Enter' });
    expect(field).toBeVisible();
    expect(field).toHaveFocus();
    expect(screen.getByText('Enter a number above 0, up to 1000.')).toBeVisible();
    const done = screen.getByRole('button', { name: 'Done' });
    done.focus();
    fireEvent.click(done);
    expect(field).toBeVisible();
    expect(field).toHaveFocus();

    fireEvent.keyDown(field, { key: 'Escape' });
    expect(screen.queryByRole('group')).toBeNull();
    expect(button()).toHaveFocus();
    expect(sent).not.toHaveBeenCalled();
  });

  it('drops a number just typed when Escape closes the panel', () => {
    vi.useFakeTimers();
    try {
      const sent = setup();
      choose('Other…');
      const field = screen.getByRole('textbox', { name: 'Factor' });
      fireEvent.change(field, { target: { value: '5' } });
      fireEvent.keyDown(field, { key: 'Escape' });
      vi.advanceTimersByTime(1000);
      expect(sent).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  it('scales to a target in any of the yields, starting from what is shown', () => {
    const sent = setup();
    choose('To a yield…');
    const panel = within(screen.getByRole('group', { name: 'Scale to a yield' }));
    const makes = panel.getByRole('textbox', { name: 'Makes' });
    expect(makes).toHaveValue('24');
    fireEvent.change(makes, { target: { value: '24001' } }); // 24 × 1000 is the most
    expect(panel.getByText('Enter an amount from 0.024 to 24000 cookies.')).toBeVisible();
    fireEvent.change(panel.getByRole('combobox', { name: 'Yield unit' }), {
      target: { value: '1' },
    });
    expect(makes).toHaveValue('2');
    fireEvent.change(makes, { target: { value: '3' } });
    fireEvent.click(panel.getByRole('button', { name: 'Done' }));
    expect(sent.mock.calls).toEqual([[{ kind: 'yield', value: 3, unit: 'trays' }]]);
    expect(button()).toHaveAccessibleName('Scale: to 3 trays');
  });

  it('scales to a target weight', () => {
    const sent = setup();
    choose('To a weight…');
    const panel = within(screen.getByRole('group', { name: 'Scale to a weight' }));
    fireEvent.change(panel.getByRole('combobox', { name: 'Weight unit' }), {
      target: { value: 'kg' },
    });
    const weighs = panel.getByRole('textbox', { name: 'Weighs' });
    expect(weighs).toHaveValue('0.6');
    fireEvent.change(weighs, { target: { value: '0.75' } });
    fireEvent.click(panel.getByRole('button', { name: 'Done' }));
    expect(sent.mock.calls).toEqual([[{ kind: 'weight', value: 0.75, unit: 'kg' }]]);
    expect(button()).toHaveAccessibleName('Scale: to 0.75 kg');
  });

  it('says why a recipe cannot be scaled to a weight, and offers no yield without one', () => {
    setup({
      yieldQuantity: null,
      yieldUnit: null,
      extraYields: [],
      measuredWeightG: null,
      targetsMeasuredWeight: false,
    });
    fireEvent.click(button());
    expect(screen.queryByRole('menuitemradio', { name: 'To a yield…' })).toBeNull();
    fireEvent.click(screen.getByRole('menuitemradio', { name: 'To a weight…' }));
    const panel = within(screen.getByRole('group', { name: 'Scale to a weight' }));
    expect(
      panel.getByText(
        'To scale to a weight, weigh the whole recipe and save it as its measured weight.',
      ),
    ).toBeVisible();
    expect(panel.queryByRole('textbox')).toBeNull();
    expect(panel.getByRole('button', { name: 'Done' })).toHaveFocus();
  });

  it('leaves the scale as it was when Escape closes a panel with nothing typed', () => {
    const sent = setup({}, { kind: 'factor', value: 2 });
    choose('Other…');
    fireEvent.keyDown(screen.getByRole('textbox', { name: 'Factor' }), { key: 'Escape' });
    expect(screen.queryByRole('group')).toBeNull();
    expect(button()).toHaveFocus();
    expect(sent).not.toHaveBeenCalled();
    expect(button()).toHaveAccessibleName('Scale: 2×');
  });
});

describe('UnitsPicker', () => {
  it('offers every way to show amounts and says the one in use', () => {
    const chosen = vi.fn<(units: DisplayPreference) => void>();
    render(<UnitsPicker units="metric_weight" disabled={false} onChange={chosen} />);
    const units = screen.getByRole('button', { name: 'Units: Metric' });
    fireEvent.click(units);
    expect(screen.getAllByRole('menuitemradio').map((item) => item.textContent)).toEqual([
      'As entered',
      'Metric ✓',
      'Metric volume',
      'Imperial',
    ]);
    fireEvent.click(screen.getByRole('menuitemradio', { name: 'Imperial' }));
    expect(chosen.mock.calls).toEqual([['imperial']]);
  });
});
