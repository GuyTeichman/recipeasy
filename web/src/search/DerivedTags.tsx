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
  // How many ingredients each yes tag rests on (#234), for its mark; none for a no or unknown.
  const checked = new Map(
    derived.tags.map((tag) => [tag.key, tag.value === 'yes' ? (tag.check ?? []).length : 0]),
  );
  const anyChecked = badges.some((badge) => badge.value === 'yes' && checked.get(badge.key));
  const label = KOSHER_LABELS[derived.kosher_label] ?? 'unknown';
  const labelChecked = derived.kosher_label === 'unknown' ? [] : (derived.kosher_label_check ?? []);
  return (
    <>
      <ul className="derived-badges" aria-label="Diet and allergen tags">
        {badges.map((badge) => (
          <Badge
            key={badge.key}
            badge={badge}
            checks={badge.value === 'yes' ? (checked.get(badge.key) ?? 0) : 0}
          />
        ))}
      </ul>
      {/* The chips' symbols in words; a screen reader hears each chip's value instead. */}
      <p className="muted derived-legend" aria-hidden="true">
        ✓ yes{anyChecked && ' · ! yes if the product is suitable: check it'} · ✗ no · ? unknown
      </p>
      <p>
        Meat, dairy or parve: {label}
        {labelChecked.length > 0 && (
          <span className="muted">
            {' '}
            (check:{' '}
            {labelChecked.map((check, i) => (
              <span key={check.ingredient_id}>
                {i > 0 && ', '}
                <bdi>{check.name}</bdi>
              </span>
            ))}
            )
          </span>
        )}
      </p>
      {badges.some((badge) => badge.assumesSourcing) && (
        <p className="muted derived-note">* {guide.sourcing_note}</p>
      )}
    </>
  );
}

function Badge({ badge, checks }: { badge: DerivedBadge; checks: number }) {
  // Seen: symbol, colour and name (an optional-only no says so). Heard: the name and the value in
  // words. Never colour alone, and the legend gives the symbols in words.
  return (
    <li className={`derived-badge ${badge.value}`}>
      <span aria-hidden="true">{SYMBOLS[badge.value]} </span>
      {badge.label}
      {badge.assumesSourcing && '*'}
      {checks > 0 && (
        <span className="check-mark" aria-hidden="true">
          {' '}
          !
        </span>
      )}
      <span className="sr-only">
        : {valueWords(badge)}
        {checks > 0 && `, check ${checks === 1 ? '1 ingredient' : `${checks} ingredients`}`}
      </span>
      {badge.optionalOnly && <span aria-hidden="true"> (optional only)</span>}
    </li>
  );
}
