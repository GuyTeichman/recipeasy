import type { ReactNode, Ref } from 'react';

/**
 * One group of Settings (#389): a card with a heading and a row per setting. Rows use
 * `SettingsRow`; a group that needs server-side steps ends with `ServerDetails`.
 */
export function SettingsGroup({
  id,
  title,
  className,
  children,
}: {
  id: string;
  title: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <section
      aria-labelledby={`${id}-heading`}
      className={['settings-group', className].filter(Boolean).join(' ')}
    >
      <h2 id={`${id}-heading`}>{title}</h2>
      {children}
    </section>
  );
}

/**
 * One setting: its name, a short line saying what it does or how it stands, and its control
 * (beside the text on a wide screen, under it on a phone). `children` go under both, full width.
 * `choices` gives the control half the row, for radio buttons whose explanations must stay visible.
 * A plain element under its heading, not a region: the groups are the page's landmarks, and a
 * region per row would add some fifteen more for a screen reader to wade through.
 */
export function SettingsRow({
  headingId,
  name,
  line,
  control,
  choices = false,
  id,
  sectionRef,
  headingRef,
  children,
}: {
  headingId: string;
  name: string;
  line?: ReactNode;
  control?: ReactNode;
  choices?: boolean;
  id?: string;
  sectionRef?: Ref<HTMLDivElement>;
  headingRef?: Ref<HTMLHeadingElement>;
  children?: ReactNode;
}) {
  return (
    <div ref={sectionRef} id={id} className={choices ? 'settings-row choices' : 'settings-row'}>
      <div className="settings-row-text">
        <h3 id={headingId} ref={headingRef} tabIndex={headingRef === undefined ? undefined : -1}>
          {name}
        </h3>
        {line !== undefined && <div className="settings-line">{line}</div>}
      </div>
      {control !== undefined && <div className="settings-row-control">{control}</div>}
      {children !== undefined && <div className="settings-row-more">{children}</div>}
    </div>
  );
}

/** The exact names and steps for whoever runs the server, folded away from the plain words above. */
export function ServerDetails({ children }: { children: ReactNode }) {
  return (
    <details className="server-details">
      <summary>Details for whoever runs the server</summary>
      {children}
    </details>
  );
}
