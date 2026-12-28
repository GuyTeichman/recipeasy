import { type KeyboardEvent, useState } from 'react';
import { type AliasDraft, aliasProblem, MAX_ALIASES } from './draft';
import { isolated } from '../text';
import { recipeNameKey, type TakenNames } from './names';

/**
 * "Also known as" (#268): the recipe's other names as chips, each removable, and a box to add one.
 * A name that cannot be added (blank, the title, listed already, another recipe's) is refused
 * inline, saying why; the server checks again on save, and its refusal shows on the chip.
 * `suggestions` (#270) are names the import read: each a chip the cook taps to add, never added on
 * its own; one that could not be added says why instead.
 */
export function AliasField({
  aliases,
  title,
  taken,
  errors,
  suggestions = [],
  onAdd,
  onRemove,
}: {
  aliases: AliasDraft[];
  title: string;
  taken?: TakenNames;
  /** Errors by path: "aliases" on the list, "aliases.<key>" on one name. */
  errors: Readonly<Record<string, string>>;
  /** Other names the import read in the source, to offer (#270). */
  suggestions?: readonly string[];
  onAdd: (name: string) => void;
  onRemove: (key: string) => void;
}) {
  const [text, setText] = useState('');
  const [problem, setProblem] = useState<string | null>(null);
  const full = aliases.length >= MAX_ALIASES;

  const add = () => {
    const name = text.trim();
    if (name === '') return;
    const found = aliasProblem(
      name,
      title,
      aliases.map((alias) => alias.name),
      taken,
    );
    setProblem(found);
    if (found !== null) return;
    onAdd(name);
    setText('');
  };
  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key !== 'Enter') return;
    event.preventDefault(); // Enter adds the name; it never submits the form
    add();
  };
  const listError = errors.aliases;
  const names = aliases.map((alias) => alias.name);
  const listed = new Set(names.map(recipeNameKey));
  // One already listed is no longer offered; any other says whether it can be added, and why not.
  const offered = full
    ? []
    : suggestions
        .filter((name) => !listed.has(recipeNameKey(name)))
        .map((name) => ({ name, problem: aliasProblem(name, title, names, taken) }));

  return (
    <div className="field alias-field">
      <label htmlFor="f-aliases-new">Also known as</label>
      {aliases.length > 0 && (
        <ul className="chips" aria-label="Other names">
          {aliases.map((alias) => {
            const error = errors[`aliases.${alias.key}`];
            return (
              <li key={alias.key} className={error ? 'invalid' : undefined}>
                <span id={`f-aliases-${alias.key}`} dir="auto">
                  {alias.name}
                </span>
                <button
                  type="button"
                  className="button chip-remove"
                  aria-label={`Remove ${alias.name}`}
                  onClick={() => onRemove(alias.key)}
                >
                  ✕
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {aliases.map((alias) => {
        const error = errors[`aliases.${alias.key}`];
        return error ? (
          <span
            key={alias.key}
            id={`f-aliases-${alias.key}-error`}
            className="field-error item-error"
            tabIndex={-1}
          >
            {isolated(alias.name)}: {error}
          </span>
        ) : null;
      })}
      {!full && (
        <div className="alias-add">
          <input
            id="f-aliases-new"
            type="text"
            dir="auto"
            value={text}
            placeholder="Another name for it"
            aria-invalid={problem !== null || undefined}
            aria-describedby={problem !== null ? 'f-aliases-new-error' : 'f-aliases-hint'}
            onChange={(event) => {
              setText(event.target.value);
              setProblem(null);
            }}
            onKeyDown={onKeyDown}
          />
          <button className="button" type="button" id="add-alias" onClick={add}>
            Add name
          </button>
        </div>
      )}
      {offered.length > 0 && (
        <ul className="chips alias-suggestions" aria-label="Suggested by the import">
          {offered.map(({ name, problem: why }, index) => (
            <li key={`${index}-${name}`}>
              {why ? (
                <span className="field-hint">
                  {isolated(name)}: {why}
                </span>
              ) : (
                <button
                  className="button"
                  type="button"
                  aria-label={`Add ${name}`}
                  onClick={() => onAdd(name)}
                >
                  + <bdi>{name}</bdi>
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {problem !== null && (
        <span id="f-aliases-new-error" className="field-error">
          {problem}
        </span>
      )}
      {listError && (
        <span id="f-aliases-error" className="field-error item-error" tabIndex={-1}>
          {listError}
        </span>
      )}
      <span id="f-aliases-hint" className="field-hint">
        {full
          ? `At most ${MAX_ALIASES} other names.`
          : 'Other names it goes by, such as “Wacky cake”: search finds it by them.'}
      </span>
    </div>
  );
}
