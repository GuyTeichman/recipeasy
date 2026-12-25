import { useId } from 'react';
import { modelNames, type Reader } from './readers';

/** Which reader does the next work: one radio each, and why one cannot be used. */
export function ReaderChoice({
  legend,
  readers,
  chosen,
  disabled = false,
  onChoose,
}: {
  legend: string;
  readers: readonly Reader[];
  chosen: Reader['provider'];
  disabled?: boolean;
  onChoose: (provider: Reader['provider']) => void;
}) {
  const name = useId();
  return (
    <fieldset className="reader-choice" disabled={disabled}>
      <legend>{legend}</legend>
      {readers.map((reader) => (
        <div key={reader.provider}>
          <label className="settings-choice">
            <input
              type="radio"
              name={name}
              checked={reader.provider === chosen}
              onChange={() => onChoose(reader.provider)}
            />{' '}
            {reader.local ? 'A model on this PC' : 'Claude'}{' '}
            <span className="muted">{modelNames(reader)}</span>
          </label>
          {reader.problem !== null ? (
            <p className="reader-problem">Not usable now: {reader.problem}.</p>
          ) : (
            <>
              {reader.picture_problem !== null && (
                <p className="reader-problem">Text only for now: {reader.picture_problem}.</p>
              )}
              {reader.note !== null && <p className="muted reader-problem">{reader.note}.</p>}
            </>
          )}
        </div>
      ))}
    </fieldset>
  );
}
