import { useId, useLayoutEffect, useRef } from 'react';
import { Link } from 'react-router';
import { useGetImportText } from '../api/generated/recipeasy';
import type { ImportJobOut } from '../api/generated/recipeasy.schemas';
import { findLine, type WrittenLine } from './originalLine';
import { PdfOriginal } from './PdfOriginal';
import { externalLink } from './review';

/**
 * The original beside the form: a page's readable text or typed text as plain text, a photo, or a
 * PDF a page at a time, as its text or its scans' pictures, to download too (#344). Never the
 * page's markup, nor the PDF itself, and nothing that would contact another site.
 */
export function Original({
  job,
  image,
  line = null,
  beside = false,
}: {
  job: ImportJobOut;
  image: ReturnType<typeof externalLink>;
  /** The ingredient line being looked at: marked in the text and scrolled to, else named above it. */
  line?: WrittenLine | null;
  /** Beside the form rather than in the sheet: hidden on a narrow screen. */
  beside?: boolean;
}) {
  const headingId = useId();
  const isPdf = job.media_type === 'application/pdf';
  const isText = !isPdf && !job.media_type.startsWith('image/');
  const text = useGetImportText(job.id, { query: { enabled: isText, staleTime: Infinity } });
  const readable = typeof text.data === 'string' ? text.data : '';
  const found = line && isText ? findLine(readable, line) : null;
  const mark = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    mark.current?.scrollIntoView?.({ block: 'center' });
  }, [found?.start]);
  const page = externalLink(job.final_url ?? job.source_url);
  return (
    <section className="original" aria-labelledby={headingId}>
      <h2 id={headingId}>Original</h2>
      {page && (
        <p>
          From{' '}
          <a href={page.href} target="_blank" rel="noopener noreferrer">
            {page.host}
          </a>
        </p>
      )}
      {job.original_name && (
        <p className="muted">
          <bdi>{job.original_name}</bdi>
        </p>
      )}
      {line && found === null && !isPdf && !(isText && text.isPending) && (
        <p>
          The line you are on: <mark dir="auto">{line.text}</mark>
        </p>
      )}
      {isText ? (
        text.isPending ? (
          <p role="status">Loading the original…</p>
        ) : text.isError ? (
          <p role="alert" className="error">
            Could not load the original’s text.
          </p>
        ) : readable.trim() !== '' ? (
          // Focusable, so the keyboard can scroll a long original (WCAG 2.1.1), as the flow chart; a
          // region, so a screen reader says its name (a <pre>'s own aria-label is ignored).
          <pre
            className="original-text"
            dir="auto"
            // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
            tabIndex={0}
            role="region"
            aria-label="The original’s text"
          >
            {found === null ? (
              readable
            ) : (
              <>
                {readable.slice(0, found.start)}
                <mark ref={mark}>{readable.slice(found.start, found.end)}</mark>
                {readable.slice(found.end)}
              </>
            )}
          </pre>
        ) : (
          // A page with no body text (#241); never anything but a string inside the <pre>.
          <p className="muted">No readable text on this page.</p>
        )
      ) : isPdf ? (
        <PdfOriginal job={job} line={line} beside={beside} />
      ) : (
        <img className="original-photo" src={job.original_url} alt="The original" />
      )}
      {image && (
        <p className="muted small">
          The page’s picture is at{' '}
          <a href={image.href} target="_blank" rel="noopener noreferrer">
            {image.host}
          </a>
          .{' '}
          {job.suggested_photo_url
            ? 'Recipeasy fetched it once, when the page was imported, and offers it under Photo; your browser never contacts that site.'
            : 'It is not shown here, so reviewing never contacts that site.'}
        </p>
      )}
    </section>
  );
}

/** Other imports of the same original or page: flagged, never refused. */
export function Duplicates({ job }: { job: ImportJobOut }) {
  if (job.duplicates.length === 0) return null;
  return (
    <div className="notice notice-warning">
      <p>Also imported as:</p>
      <ul>
        {job.duplicates.map((other) => (
          <li key={other.id}>
            {other.status === 'saved' && other.recipe_id ? (
              <Link to={`/recipes/${other.recipe_id}`}>the recipe it was saved as</Link>
            ) : (
              <Link to={`/imports/${other.id}`}>another import waiting for review</Link>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
