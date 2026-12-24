import type { DerivedTagGuideOut, DerivedTagsOut } from '../api/generated/recipeasy.schemas';
import { KOSHER_LABELS, valueWords, type DerivedBadge } from './results';

const SYMBOLS = { yes: '✓', no: '✗', unknown: '?' } as const;

/** The tags as chips, the kosher label and the sourcing note: the recipe page's full list. */
export function DerivedTagList({
  derived,
  badges,
  guide,
}: {
  derived: DerivedTagsOut;
  badges: DerivedBadge[];
  guide: DerivedTagGuideOut;
}) {
  return (
    <>
      <ul className="derived-badges" aria-label="Diet and allergen tags">
        {badges.map((badge) => (
          <Badge key={badge.key} badge={badge} />
        ))}
      </ul>
      {/* The chips' symbols in words; a screen reader hears each chip's value instead. */}
      <p className="muted derived-legend" aria-hidden="true">
        ✓ yes · ✗ no · ? unknown
      </p>
      <p className="derived-label">
        Meat, dairy or parve: {KOSHER_LABELS[derived.kosher_label] ?? 'unknown'}
      </p>
      {badges.some((badge) => badge.assumesSourcing) && (
        <p className="muted derived-note">* {guide.sourcing_note}</p>
      )}
    </>
  );
}

function Badge({ badge }: { badge: DerivedBadge }) {
  // Seen: symbol, colour and name (an optional-only no says so). Heard: the name and the value in
  // words. Never colour alone, and the legend gives the symbols in words.
  return (
    <li className={`derived-badge ${badge.value}`}>
      <span aria-hidden="true">{SYMBOLS[badge.value]} </span>
      {badge.label}
      {badge.assumesSourcing && '*'}
      <span className="sr-only">: {valueWords(badge)}</span>
      {badge.optionalOnly && <span aria-hidden="true"> (optional only)</span>}
    </li>
  );
}
