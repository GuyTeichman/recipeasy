import { type ReactNode, useId } from 'react';
import type { FieldChange } from './conflict';

/** A value as shown in a conflict: empty text and a missing line or step say so in words. */
function Value({ value, changed }: { value: string | null; changed: boolean }) {
  const text = value === null ? 'Not there' : value === '' ? 'Empty' : value;
  const muted = value === null || value === '';
  return (
    <dd
      dir="auto"
      className={[changed && 'conflict-changed', muted && 'muted'].filter(Boolean).join(' ')}
    >
      {text}
      {changed && <span className="sr-only"> (changed)</span>}
    </dd>
  );
}

/**
 * Three versions of a recipe side by side, field by field: what it was when the edit began, the
 * edit, and what the server has now. Only fields changed on some side are listed. Nothing is merged:
 * the cook picks one of the actions below it.
 */
export function ConflictView({
  title,
  intro,
  changes,
  namesFailed,
  mineLabel = 'Your edit',
  busy,
  error,
  onKeepServer,
  onUseMine,
  onEditOnTop,
}: {
  title: string;
  intro: string;
  changes: FieldChange[];
  /** Sub-recipes could not be named (`useItemNames`). */
  namesFailed: boolean;
  mineLabel?: string;
  busy: boolean;
  error: ReactNode;
  onKeepServer: () => void;
  onUseMine: () => void;
  onEditOnTop: () => void;
}) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId}>
      <h1 id={headingId} dir="auto">
        {title}
      </h1>
      <p role="alert" className="conflict-intro notice notice-warning">
        {intro}
      </p>
      {namesFailed && (
        <p role="note">
          The names of your recipes and variants could not be loaded, so an ingredient that is
          another recipe may show without its name.
        </p>
      )}
      {changes.length === 0 ? (
        <p className="muted">
          No field differs: the other save changed only photos, or nothing the form shows.
        </p>
      ) : (
        <ul className="conflict-fields">
          {changes.map((change) => (
            <li key={change.key} className="conflict-field">
              <h2>{change.label}</h2>
              <dl>
                <dt>When you started</dt>
                <Value value={change.base} changed={false} />
                <dt>{mineLabel}</dt>
                <Value value={change.mine} changed={change.mineChanged} />
                <dt>Saved meanwhile</dt>
                <Value value={change.current} changed={change.currentChanged} />
              </dl>
            </li>
          ))}
        </ul>
      )}
      {error !== null && (
        <p role="alert" className="notice notice-error">
          {error}
        </p>
      )}
      <div className="conflict-actions">
        <button type="button" className="button primary" disabled={busy} onClick={onEditOnTop}>
          Edit on top of the other version
        </button>
        <button className="button" type="button" disabled={busy} onClick={onUseMine}>
          {busy ? 'Saving…' : 'Save mine over it'}
        </button>
        <button className="button" type="button" disabled={busy} onClick={onKeepServer}>
          Keep the other version
        </button>
      </div>
      <ul className="muted conflict-help">
        <li>
          <strong>Edit on top</strong> opens the other version, with your changes listed above the
          form to copy in by hand.
        </li>
        <li>
          <strong>Save mine over it</strong> replaces the other version with yours, including what
          changed in it: a step it has and yours does not is deleted, with its photos.
        </li>
        <li>
          <strong>Keep the other version</strong> drops your changes.
        </li>
      </ul>
    </section>
  );
}

/** Above a form opened on the server's version: the cook's own changes, to copy in by hand. */
export function YourChangesNote({ changes }: { changes: FieldChange[] }) {
  const headingId = useId();
  if (changes.length === 0) return null;
  return (
    <aside className="your-changes notice notice-warning" aria-labelledby={headingId}>
      <h2 id={headingId}>Your changes, to copy in</h2>
      <p className="muted">This form shows the other version. These are what you had changed:</p>
      <dl>
        {changes.map((change) => (
          <div key={change.key}>
            <dt>{change.label}</dt>
            <dd dir="auto">
              {change.mine === null ? 'Removed' : change.mine === '' ? 'Emptied' : change.mine}
            </dd>
          </div>
        ))}
      </dl>
    </aside>
  );
}
