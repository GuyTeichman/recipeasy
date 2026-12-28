import { useLayoutEffect, useRef, useState } from 'react';
import type { PastedLineOut, UnitOut } from '../api/generated/recipeasy.schemas';
import { describeError } from '../api/errors';
import { type FormTools, inputId } from './formTools';
import { lineParts, SIZE_LABELS } from './lineLabel';
import { addPasted, type PastedLine, previewLines } from './pastedLines';

/** The server's reading of pasted text, a line for each non-blank line, as an import reads them. */
export type ReadLines = (text: string) => Promise<PastedLineOut[]>;

/** As the server takes it (`MAX_PASTED_CHARS`). */
const MAX_TEXT = 20_000;
const BOX = 'paste-lines-text';

type Stage = 'closed' | 'text' | 'preview';

/**
 * "Paste lines" under the ingredients (#426): plain lines read as an import reads them, shown ticked
 * for the cook to check, and only the ticked ones added, as ordinary lines, when they say so. A line
 * matched to no ingredient joins with none, for the cook to choose or create: nothing is guessed.
 */
export function PasteLines({
  form,
  units,
  readLines,
  onProposed,
}: {
  form: FormTools;
  units: readonly UnitOut[];
  readLines: ReadLines;
  /**
   * Told the name proposed for each added line matched to no ingredient, by line key, for its
   * ingredient box to start with, as the import review offers it.
   */
  onProposed: (names: ReadonlyMap<string, string>) => void;
}) {
  const [stage, setStage] = useState<Stage>('closed');
  const [text, setText] = useState('');
  const [items, setItems] = useState<PastedLine[]>([]);
  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set());
  const [reading, setReading] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [added, setAdded] = useState('');
  // A reading still out when the cook goes on (Cancel, or reading again) is not shown.
  const asked = useRef(0);
  // The box takes the focus when it opens: only this part is drawn anew, so the form's own focusNext
  // (run when the form's draft changes) would not see it.
  const focusBox = useRef(false);
  useLayoutEffect(() => {
    if (!focusBox.current) return;
    focusBox.current = false;
    document.getElementById(BOX)?.focus();
  });

  const open = () => {
    setAdded('');
    setStage('text');
    focusBox.current = true;
  };
  const close = () => {
    asked.current += 1;
    setReading(false);
    setProblem(null);
    setStage('closed');
  };
  const read = async () => {
    const ask = ++asked.current;
    setReading(true);
    setProblem(null);
    let found: PastedLineOut[];
    try {
      found = await readLines(text);
    } catch (error) {
      if (ask !== asked.current) return;
      setReading(false);
      setProblem(describeError(error, { action: 'read the lines' }));
      return;
    }
    if (ask !== asked.current) return;
    setReading(false);
    if (found.length === 0) {
      setProblem('There are no lines to read: paste one ingredient to a line.');
      return;
    }
    const preview = previewLines(found);
    setItems(preview);
    setTicked(new Set(preview.flatMap((item) => (item.line === null ? [] : [item.key]))));
    setStage('preview');
  };
  const add = () => {
    const next = addPasted(form.latest(), items, ticked);
    const start = form.latest().lines.length;
    const joined = next.lines.slice(start);
    const unmatched = joined.flatMap((line, index) => {
      const name = items.find((item) => item.key === line.key)?.unmatched;
      return name ? [{ key: line.key, number: start + index + 1, name }] : [];
    });
    const first = unmatched[0];
    form.focusNext(
      first === undefined
        ? inputId(`lines.${joined[0]?.key}.quantity_text`)
        : inputId(`lines.${first.key}.item`),
    );
    onProposed(
      new Map(
        joined.flatMap((line) => {
          const proposed = items.find((item) => item.key === line.key)?.proposed;
          return proposed ? [[line.key, proposed] as const] : [];
        }),
      ),
    );
    form.update(next);
    setAdded(
      [
        joined.length === 1 ? 'Added 1 line.' : `Added ${joined.length} lines.`,
        ...unmatched.map(
          ({ number, name }) =>
            `Line ${number} is not in the catalogue yet: choose or create “${name}”.`,
        ),
      ].join(' '),
    );
    setText('');
    setItems([]);
    setStage('closed');
  };

  const count = items.filter((item) => item.line !== null && ticked.has(item.key)).length;
  return (
    <div className="paste-lines">
      {stage === 'closed' && (
        <>
          <button className="button" type="button" onClick={open}>
            Paste lines
          </button>
          <p role="status" className="field-hint">
            {added}
          </p>
        </>
      )}
      {stage === 'text' && (
        <>
          <div className="field">
            <label htmlFor={BOX}>Paste lines</label>
            <span id={`${BOX}-hint`} className="field-hint">
              One ingredient to a line, as “250 g flour” or “2 eggs, beaten”. Nothing joins the
              recipe until you’ve checked what was read.
            </span>
            <textarea
              id={BOX}
              dir="auto"
              rows={6}
              maxLength={MAX_TEXT}
              value={text}
              aria-describedby={`${BOX}-hint`}
              onChange={(event) => setText(event.target.value)}
            />
          </div>
          {problem !== null && (
            <p role="alert" className="notice notice-error">
              {problem}
            </p>
          )}
          <div className="add-buttons">
            <button type="button" className="button primary" disabled={reading} onClick={read}>
              {reading ? 'Reading…' : 'Read lines'}
            </button>
            <button className="button" type="button" aria-label="Cancel pasting" onClick={close}>
              Cancel
            </button>
          </div>
        </>
      )}
      {stage === 'preview' && (
        <>
          <h3 id="paste-lines-read">Read from what you pasted</h3>
          <ul className="paste-preview" aria-labelledby="paste-lines-read">
            {items.map((item) => (
              <PreviewLine
                key={item.key}
                item={item}
                units={units}
                ticked={ticked.has(item.key)}
                onTick={(now) =>
                  setTicked((current) => {
                    const next = new Set(current);
                    if (now) next.add(item.key);
                    else next.delete(item.key);
                    return next;
                  })
                }
              />
            ))}
          </ul>
          <div className="add-buttons">
            <button type="button" className="button primary" disabled={count === 0} onClick={add}>
              {count === 1
                ? 'Add this line'
                : count === 0
                  ? 'Add these lines'
                  : `Add these ${count} lines`}
            </button>
            <button
              className="button"
              type="button"
              onClick={() => {
                setStage('text');
                focusBox.current = true;
              }}
            >
              Back to the text
            </button>
          </div>
        </>
      )}
    </div>
  );
}

/** One line read: ticked to add, with its note; a heading; or why it cannot be added. */
function PreviewLine({
  item,
  units,
  ticked,
  onTick,
}: {
  item: PastedLine;
  units: readonly UnitOut[];
  ticked: boolean;
  onTick: (ticked: boolean) => void;
}) {
  const { line } = item;
  if (item.heading !== null)
    return (
      <li className="paste-heading">
        <h4 dir="auto">{item.heading}</h4>
      </li>
    );
  if (line === null)
    return (
      <li className="paste-unread">
        <span dir="auto">{item.text}</span>
        <span className="paste-flag">
          Could not read this line: fix it in the text and read again.
        </span>
      </li>
    );
  const { amount } = lineParts(line, units);
  const size = line.itemSize === null ? null : SIZE_LABELS[line.itemSize];
  const name = line.item?.name ?? item.unmatched ?? '';
  return (
    <li>
      <label className="check">
        <input
          type="checkbox"
          checked={ticked}
          aria-label={[amount, size, name].filter(Boolean).join(' ')}
          onChange={(event) => onTick(event.target.checked)}
        />
        <span dir="auto">
          {[amount, size].filter(Boolean).join(' ')}{' '}
          {line.item === null ? <strong>{name}</strong> : name}
          {line.optional && <span className="muted"> (optional)</span>}
        </span>
      </label>
      {line.prepNote !== '' && (
        <span className="muted paste-note" dir="auto">
          note: {line.prepNote}
        </span>
      )}
      {line.item === null && (
        <span className="paste-flag">
          Not in the catalogue: you’ll choose or create it after adding
        </span>
      )}
    </li>
  );
}
