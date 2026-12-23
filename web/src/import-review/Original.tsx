import { Link } from 'react-router';
import { useGetImportText } from '../api/generated/recipeasy';
import type { ImportJobOut } from '../api/generated/recipeasy.schemas';
import { externalLink } from './review';

/**
 * The original beside the form: a page's readable text or typed text as plain text, a photo, or a
 * PDF to download. Never the page's markup, and nothing that would contact another site.
 */
export function Original({
  job,
  image,
}: {
  job: ImportJobOut;
  image: ReturnType<typeof externalLink>;
}) {
  const isText = job.media_type !== 'application/pdf' && !job.media_type.startsWith('image/');
  const text = useGetImportText(job.id, { query: { enabled: isText, staleTime: Infinity } });
  const page = externalLink(job.final_url ?? job.source_url);
  return (
    <section className="original" aria-labelledby="original-heading">
      <h2 id="original-heading">Original</h2>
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
      {isText ? (
        text.isPending ? (
          <p role="status">Loading the original…</p>
        ) : text.isError ? (
          <p role="alert" className="error">
            Could not load the original’s text.
          </p>
        ) : typeof text.data === 'string' && text.data.trim() !== '' ? (
          <pre className="original-text" dir="auto" tabIndex={0} aria-label="The original’s text">
            {text.data}
          </pre>
        ) : (
          // A page with no body text (#241); never anything but a string inside the <pre>.
          <p className="muted">No readable text on this page.</p>
        )
      ) : job.media_type === 'application/pdf' ? (
        <p>
          <a href={job.original_url} download>
            Download the PDF
          </a>
        </p>
      ) : (
        <img className="original-photo" src={job.original_url} alt="The original photo" />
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
    <div className="save-notice">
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
