import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { StepPhotoOut } from '../api/generated/recipeasy.schemas';
import { StepPhotos } from './StepPhotos';

/** Invented photos of a meringue step; the URLs are never fetched in jsdom. */
const PHOTOS: StepPhotoOut[] = [
  { id: 'p1', url: '/api/recipes/r/steps/s/photos/p1?v=a', caption: 'Soft peaks' },
  { id: 'p2', url: '/api/recipes/r/steps/s/photos/p2?v=b', caption: null },
];

function renderPhotos(photos = PHOTOS) {
  return render(
    <>
      <button type="button">Before</button>
      <StepPhotos photos={photos} stepNumber={2} />
    </>,
  );
}

describe('step photos in the recipe view', () => {
  it('shows nothing for a step without photos', () => {
    const { container } = render(<StepPhotos photos={[]} stepNumber={1} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('shows a thumbnail button per photo, with its caption beside it', () => {
    renderPhotos();

    const list = screen.getByRole('list', { name: 'Photos for step 2' });
    const [first, second, ...rest] = within(list).getAllByRole('listitem');
    expect(rest).toEqual([]);
    const button = within(first!).getByRole('button', {
      name: 'Enlarge photo 1 of step 2: Soft peaks',
    });
    expect(button.querySelector('img')).toHaveAttribute('src', PHOTOS[0]!.url);
    expect(within(first!).getByText('Soft peaks')).toBeInTheDocument();
    expect(
      within(second!).getByRole('button', { name: 'Enlarge photo 2 of step 2' }),
    ).toBeInTheDocument();
  });

  it('opens the photo large in a modal dialog with its caption, focused on Close', () => {
    renderPhotos();

    fireEvent.click(screen.getByRole('button', { name: /Enlarge photo 1/ }));

    const dialog = screen.getByRole('dialog', { name: 'Step 2, photo 1: Soft peaks' });
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    expect(within(dialog).getByRole('img', { name: 'Soft peaks' })).toHaveAttribute(
      'src',
      PHOTOS[0]!.url,
    );
    expect(within(dialog).getByRole('button', { name: 'Close' })).toHaveFocus();
  });

  it('names an uncaptioned photo by its place', () => {
    renderPhotos();
    fireEvent.click(screen.getByRole('button', { name: 'Enlarge photo 2 of step 2' }));
    const dialog = screen.getByRole('dialog', { name: 'Step 2, photo 2' });
    expect(within(dialog).getByRole('img', { name: 'Step 2, photo 2' })).toBeInTheDocument();
  });

  it('closes on Escape and returns focus to the thumbnail that opened it', () => {
    renderPhotos();
    const thumbnail = screen.getByRole('button', { name: 'Enlarge photo 2 of step 2' });
    thumbnail.focus();
    fireEvent.click(thumbnail);

    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });

    expect(screen.queryByRole('dialog')).toBeNull();
    expect(thumbnail).toHaveFocus();
  });

  it('closes with the Close button or a tap outside the photo, returning focus', () => {
    renderPhotos();
    const thumbnail = screen.getByRole('button', { name: /Enlarge photo 1/ });

    fireEvent.click(thumbnail);
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(thumbnail).toHaveFocus();

    fireEvent.click(thumbnail);
    fireEvent.pointerDown(screen.getByTestId('lightbox-backdrop'));
    fireEvent.click(screen.getByTestId('lightbox-backdrop'));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(thumbnail).toHaveFocus();
  });

  it('stays open after a drag from the photo out onto the backdrop', () => {
    renderPhotos();
    fireEvent.click(screen.getByRole('button', { name: /Enlarge photo 1/ }));
    fireEvent.pointerDown(within(screen.getByRole('dialog')).getByRole('img'));
    // The browser sends the click to what holds both ends: the backdrop.
    fireEvent.click(screen.getByTestId('lightbox-backdrop'));
    expect(screen.getByRole('dialog')).toBeInTheDocument();
  });

  it('stays open when the photo itself is tapped', () => {
    renderPhotos();
    fireEvent.click(screen.getByRole('button', { name: /Enlarge photo 1/ }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('img'));
    expect(screen.getByRole('dialog')).toBeInTheDocument();
  });

  it('makes the page behind inert while open', () => {
    const root = document.createElement('div');
    root.id = 'root';
    document.body.append(root);
    render(<StepPhotos photos={PHOTOS} stepNumber={2} />, { container: root });

    fireEvent.click(screen.getByRole('button', { name: /Enlarge photo 1/ }));
    expect(root.inert).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(root.inert).toBe(false);
    root.remove();
  });

  it('keeps Tab inside the dialog', () => {
    renderPhotos();
    fireEvent.click(screen.getByRole('button', { name: /Enlarge photo 1/ }));
    const close = screen.getByRole('button', { name: 'Close' });

    // jsdom never moves focus on Tab itself; what matters is that the browser's move is cancelled.
    expect(fireEvent.keyDown(close, { key: 'Tab' })).toBe(false);
    expect(fireEvent.keyDown(close, { key: 'Tab', shiftKey: true })).toBe(false);
    expect(close).toHaveFocus();
  });

  it('closes on Escape and traps Tab even when focus has left the dialog', () => {
    renderPhotos();
    const thumbnail = screen.getByRole('button', { name: /Enlarge photo 1/ });
    fireEvent.click(thumbnail);
    const close = screen.getByRole('button', { name: 'Close' });
    // Tapping the photo itself sends focus to the body in a browser.
    close.blur();
    expect(document.body).toHaveFocus();

    expect(fireEvent.keyDown(document.body, { key: 'Tab' })).toBe(false);
    expect(close).toHaveFocus();
    close.blur();
    fireEvent.keyDown(document.body, { key: 'Escape' });

    expect(screen.queryByRole('dialog')).toBeNull();
    expect(thumbnail).toHaveFocus();
  });

  it('follows the open photo by id when the photos are reordered', () => {
    const { rerender } = render(<StepPhotos photos={PHOTOS} stepNumber={2} />);
    fireEvent.click(screen.getByRole('button', { name: 'Enlarge photo 2 of step 2' }));

    rerender(<StepPhotos photos={[PHOTOS[1]!, PHOTOS[0]!]} stepNumber={2} />);

    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByRole('img')).toHaveAttribute('src', PHOTOS[1]!.url);
  });

  it('closes when the open photo disappears, moves focus to a remaining thumbnail, and never reopens', () => {
    const { rerender } = render(<StepPhotos photos={PHOTOS} stepNumber={2} />);
    fireEvent.click(screen.getByRole('button', { name: /Enlarge photo 1/ }));

    rerender(<StepPhotos photos={[PHOTOS[1]!]} stepNumber={2} />);

    expect(screen.queryByRole('dialog')).toBeNull();
    expect(screen.getByRole('button', { name: 'Enlarge photo 1 of step 2' })).toHaveFocus();

    rerender(<StepPhotos photos={PHOTOS} stepNumber={2} />);
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});
