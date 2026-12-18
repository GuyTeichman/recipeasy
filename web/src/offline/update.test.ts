import { describe, expect, it, vi } from 'vitest';
import { editorOpened, reloadWhenSafe } from './update';

describe('reloadWhenSafe', () => {
  it('reloads at once when no editor is open', () => {
    const reload = vi.fn<() => void>();
    reloadWhenSafe(reload);
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('waits for the last open editor to close, then reloads once', () => {
    const reload = vi.fn<() => void>();
    const closeFirst = editorOpened();
    const closeSecond = editorOpened();
    reloadWhenSafe(reload);
    expect(reload).not.toHaveBeenCalled();
    closeFirst();
    closeFirst(); // closing twice counts once
    expect(reload).not.toHaveBeenCalled();
    closeSecond();
    expect(reload).toHaveBeenCalledTimes(1);
    editorOpened()();
    expect(reload).toHaveBeenCalledTimes(1);
  });
});
