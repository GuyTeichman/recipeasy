import { Fragment, type ReactNode } from 'react';
import type { ReadByOut } from '../api/generated/recipeasy.schemas';
import { inputId } from '../recipe-form/formTools';
import { listed, plural } from '../text';
import { focusInput } from './focusInput';
import type { ReadBy, Things } from './questions';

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

/** What can be said of the parts no question is on: beside open questions, and once there is none. */
const THE_REST: Record<ReadBy, (open: boolean, by: ReadByOut | null) => ReactNode> = {
  // Not known by whom: a reading from before it was recorded, or a draft kept over a newer one, which may be
  // typed by hand (#465). So nothing is said of it.
  model: (open, by) =>
    by === null ? (
      sentence(compare(open))
    ) : (
      <>
        {reader(by)}: {compare(open)}
      </>
    ),
  before: (open, by) => (
    <>
      The last reading by a model failed, so this is what was there before it
      {by !== null && <>. {reader(by)}</>}: {compare(open)}
    </>
  ),
  rules: (open) => `Read from the text by rules: ${compare(open)}`,
  // Not "as written": a site's own metric amounts may stand in for the ones in its lines.
  data: (open) =>
    open
      ? 'Everything else is as the page’s recipe data gives it.'
      : 'Everything is as the page’s recipe data gives it, or as you answered.',
};
const compare = (open: boolean) =>
  open ? 'compare the rest with the original.' : 'compare it with the original before you save.';

const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** "Read by qwen2.5vl:7b on this PC" (#462): the names are text from outside, each kept to itself. */
function reader({ provider, model, translated_by }: ReadByOut): ReactNode {
  const read = <bdi>{model}</bdi>;
  if (provider === 'anthropic') return <>Read by Claude ({read})</>;
  // One that did both is named once.
  const translators = translated_by.filter((name) => name !== model);
  if (translators.length === 0) return <>Read by {read} on this PC</>;
  return (
    <>
      Read by {read} and translated by{' '}
      {translators.map((name, i) => (
        <Fragment key={name}>
          {i > 0 && ' and '}
          <bdi>{name}</bdi>
        </Fragment>
      ))}
      , both on this PC
    </>
  );
}

/** What needs the cook, each thing a link to where it is, and what can be said of everything else (#376). */
export function ReviewSummary({
  things,
  readBy,
  by,
  guesses,
  measures,
  unchecked,
}: {
  things: readonly Things[];
  /** Null when nothing was read: the cook fills it in. */
  readBy: ReadBy | null;
  /** The model that read it; null if none did, or it is not known which. */
  by: ReadByOut | null;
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
            ? 'Nothing left to answer'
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
        {readBy !== null && THE_REST[readBy](count > 0, by)}
        {guesses && ' A dot marks a small guess.'}
        {measures.length > 0 &&
          ` Each ${listed(measures.map((unit) => MEASURE[unit] ?? unit))} is taken as the US one: the original does not say.`}
        {unchecked !== null && ` ${unchecked}`}
      </p>
    </section>
  );
}
