import { listed, plural } from '../text';
import type { RecipeDraft } from './draft';
import { unusedInputs } from './usage';

/**
 * What no step uses yet (#484): the ingredients, and the steps but the last whose result nothing
 * uses, named for the cook to settle before saving. Not a live region: it changes with every tick,
 * and is read where it stands. Nothing when every one is used.
 */
export function UnusedInputs({
  draft,
  lineLabel,
}: {
  draft: Pick<RecipeDraft, 'lines' | 'steps'>;
  /** A line by its key, as the steps' "Uses" lists name it. */
  lineLabel: (lineKey: string) => string;
}) {
  const unused = unusedInputs(draft);
  if (unused.lines.length + unused.steps.length === 0) return null;
  const numbers = unused.steps.map((key) =>
    String(draft.steps.findIndex((s) => s.key === key) + 1),
  );
  return (
    <div className="unused-inputs">
      {unused.lines.length > 0 && (
        <p>
          <strong>{plural(unused.lines.length, 'ingredient')} no step uses yet:</strong>{' '}
          {unused.lines.map((key, i) => (
            <span key={key}>
              {i > 0 && (i === unused.lines.length - 1 ? ' and ' : ', ')}
              <bdi>{lineLabel(key)}</bdi>
            </span>
          ))}
        </p>
      )}
      {numbers.length > 0 && (
        <p>
          <strong>
            {numbers.length === 1
              ? `No later step uses step ${numbers[0]}.`
              : `No later step uses steps ${listed(numbers)}.`}
          </strong>
        </p>
      )}
    </div>
  );
}
