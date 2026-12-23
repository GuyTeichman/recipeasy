import type { Mark } from './changes';

const MARK_LABELS: Record<Mark, string> = {
  changed: 'Changed',
  added: 'Added',
  removed: 'Removed',
};

/** A word saying how an item differs from the base: the colour is a second cue, never the only one. */
export function MarkBadge({ mark }: { mark: Mark | undefined }) {
  if (mark === undefined) return null;
  return <span className={`mark-badge mark-badge-${mark}`}>{MARK_LABELS[mark]}</span>;
}
