import { inputId } from '../recipe-form/formTools';
import { listed, plural } from '../text';
import { focusInput } from './focusInput';
import type { Things } from './questions';

/** Go to a field or a line by its form path, and leave the focus on it. */
function jumpTo(path: string) {
  const element =
    document.getElementById(inputId(path)) ?? document.getElementById(`${inputId(path)}-note`);
  if (element === null) return;
  element.scrollIntoView?.({ block: 'center' });
  // A line is focused whole: its question is read out, and its answers come next.
  const isLine = path.split('.').length === 2;
  if (!isLine) focusInput(path);
  if (isLine || !element.contains(document.activeElement)) {
    if (!element.matches('input, select, textarea, button')) element.tabIndex = -1;
    element.focus({ preventScroll: true });
  }
}

const MEASURE: Record<string, string> = {
  us_cup: 'cup',
  us_pint: 'pint',
  us_quart: 'quart',
  us_gallon: 'gallon',
  us_fl_oz: 'fl oz',
};

/** What needs the cook, each thing a link to where it is, and what can be said of everything else (#376). */
export function ReviewSummary({
  things,
  byModel,
  guesses,
  measures,
  unchecked,
}: {
  things: readonly Things[];
  /** A model read it: nothing vouches for the rest. */
  byModel: boolean;
  /** Whether anything carries a dot. */
  guesses: boolean;
  /** The US measures a bare "cup" or "pint" was read as. */
  measures: readonly string[];
  /** The amounts that could not be checked against the flour, and why. */
  unchecked: string | null;
}) {
  const count = things.reduce((sum, { count: some }) => sum + some, 0);
  return (
    <section className="review-summary" aria-label="What needs you">
      <p role="status">
        <strong>
          {count === 0
            ? 'Nothing needs you'
            : `${plural(count, 'thing')} ${count === 1 ? 'needs' : 'need'} you`}
        </strong>
      </p>
      {things.length > 0 && (
        <ul>
          {things.map(({ what, count: some, items }) => {
            const [noun = '', ...rest] = what.split(' ');
            const group = `${plural(some, noun)} ${rest.join(' ')}: `;
            return (
              <li key={what}>
                {items.length > 1 && <span>{group}</span>}
                {items.map(({ path, name }) => (
                  <a
                    key={path}
                    href={`#${inputId(path)}`}
                    onClick={(event) => {
                      // Not followed: a new address would ask about what is unsaved.
                      event.preventDefault();
                      jumpTo(path);
                    }}
                  >
                    <span>
                      {items.length === 1 && group}
                      <bdi>{name}</bdi>
                    </span>
                  </a>
                ))}
              </li>
            );
          })}
        </ul>
      )}
      <p className="muted">
        {byModel
          ? 'A model read this: compare the rest with the original.'
          : guesses
            ? 'Everything else was read as written; a dot marks a small guess.'
            : 'Everything else was read as written.'}
        {measures.length > 0 &&
          ` Each ${listed(measures.map((unit) => MEASURE[unit] ?? unit))} is taken as the US one: the original does not say.`}
        {unchecked !== null && ` ${unchecked}`}
      </p>
    </section>
  );
}
