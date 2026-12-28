import { useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react';
import { useListImportPages } from '../api/generated/recipeasy';
import type { ImportJobOut, ImportPageOut } from '../api/generated/recipeasy.schemas';
import { findLineOnPages, type WrittenLine } from './originalLine';

/**
 * A PDF original, a page at a time (#344): a page with text as the text the server's PDF worker
 * read from it, a scanned page as the picture it is, re-encoded by the server. The PDF itself is
 * never shown here, only offered to download; nothing is drawn from it in the browser.
 */
export function PdfOriginal({
  job,
  line,
  beside = false,
}: {
  job: ImportJobOut;
  line: WrittenLine | null;
  /** Shown beside the form, which hides it on a narrow screen: there it fetches no picture. */
  beside?: boolean;
}) {
  const wide = useWide();
  const listed = useListImportPages(job.id, { query: { staleTime: Infinity } });
  const pages = listed.data?.pages ?? [];
  const problem = listed.data?.problem ?? null;
  const found = line ? findLineOnPages(texts(pages), line) : null;
  // Opened at the line's page; the arrows then move freely.
  const [chosen, setChosen] = useState<number | null>(null);
  const index = Math.min(chosen ?? found?.page ?? 0, Math.max(pages.length - 1, 0));
  const shown = pages[index];
  const download = (
    <p>
      <a href={job.original_url} download>
        Download the PDF
      </a>
    </p>
  );
  if (listed.isPending) {
    return (
      <>
        <p role="status">Loading the original…</p>
        {download}
      </>
    );
  }
  if (listed.isError) {
    return (
      <>
        <p role="alert" className="error">
          Could not load the PDF’s pages.
        </p>
        {download}
      </>
    );
  }
  return (
    <>
      {line && found === null && (
        <p>
          The line you are on: <mark dir="auto">{line.text}</mark>
        </p>
      )}
      {problem !== null || shown === undefined ? (
        <p className="muted">
          Its pages cannot be shown here{problem !== null && ` (${problem})`}: download the PDF to
          see it.
        </p>
      ) : (
        <>
          <Page
            key={shown.number}
            page={shown}
            mark={found?.page === index ? found : null}
            picture={!beside || wide}
            pdf={job.original_url}
          />
          {pages.length > 1 && (
            // Both arrows stay put, disabled where there is nowhere to go, so the focus is never lost. Each
            // name holds the words it shows (WCAG 2.5.3), the arrow sign aside.
            <nav className="original-pager" aria-label="Pages of the original">
              <button
                className="button"
                type="button"
                aria-label={index > 0 ? `Page ${index}, previous page` : 'Previous page'}
                disabled={index === 0}
                onClick={() => setChosen(index - 1)}
              >
                <span aria-hidden="true">‹</span>
                {index > 0 ? `Page ${index}` : 'Previous'}
              </button>
              <span className="muted" aria-live="polite">
                Page {shown.number} of {pages.length}
              </span>
              <button
                className="button"
                type="button"
                aria-label={index < pages.length - 1 ? `Page ${index + 2}, next page` : 'Next page'}
                disabled={index === pages.length - 1}
                onClick={() => setChosen(index + 1)}
              >
                {index < pages.length - 1 ? `Page ${index + 2}` : 'Next'}
                <span aria-hidden="true">›</span>
              </button>
            </nav>
          )}
        </>
      )}
      {download}
    </>
  );
}

/** Each page's text, empty for one shown otherwise: where the line is looked for. */
function texts(pages: readonly ImportPageOut[]): string[] {
  return pages.map((page) => (page.kind === 'text' ? page.text : ''));
}

/** One page, as its text (the line being reviewed marked and scrolled to) or as its picture. */
function Page({
  page,
  mark,
  picture,
  pdf,
}: {
  page: ImportPageOut;
  mark: { start: number; end: number } | null;
  /** Whether a scan's picture may be fetched: not where it would not be seen. */
  picture: boolean;
  /** Where to download the PDF itself. */
  pdf: string;
}) {
  const marked = useRef<HTMLElement>(null);
  const [broken, setBroken] = useState(false);
  useLayoutEffect(() => {
    marked.current?.scrollIntoView?.({ block: 'center' });
  }, [mark?.start]);
  if (page.kind === 'scan' && !picture) return null;
  if (page.kind === 'scan' && page.picture_url !== null && !broken) {
    return (
      <img
        className="original-photo original-page-picture"
        src={page.picture_url}
        alt={`Page ${page.number}, a scanned page`}
        onError={() => setBroken(true)}
      />
    );
  }
  if (page.kind === 'scan') {
    return (
      <p className="muted">
        The picture of page {page.number} could not be shown: download the PDF to see it.
      </p>
    );
  }
  if (page.kind === 'blank') return <p className="muted">Page {page.number} is blank.</p>;
  if (page.kind === 'unread' || page.text.trim() === '') {
    return (
      <p className="muted">
        Nothing on page {page.number} could be read as text or as a picture: download the PDF to see
        it.
      </p>
    );
  }
  const { text } = page;
  return (
    <>
      {/* Apart from the text, whose own first letters give `dir="auto"` its direction (a Hebrew page reads RTL). */}
      {page.right_to_left && (
        // As read from a PDF, a number in such a line may stand at its other end: never a reason to "fix" the draft.
        <p className="muted small">
          Numbers in right-to-left text may be out of place here: check them against{' '}
          <a href={pdf} download>
            the PDF
          </a>
          .
        </p>
      )}
      <p className="page-mark">Page {page.number}</p>
      {/* As a web page's text (Original): focusable, so the keyboard can scroll it, and a named region. */}
      <pre
        className="original-text"
        dir="auto"
        // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={0}
        role="region"
        aria-label="The original’s text"
      >
        {mark === null ? (
          text
        ) : (
          <>
            {text.slice(0, mark.start)}
            <mark ref={marked}>{text.slice(mark.start, mark.end)}</mark>
            {text.slice(mark.end)}
          </>
        )}
      </pre>
    </>
  );
}

const WIDE = '(min-width: 64rem)'; // where the Original stands beside the form (import.css)

/** Whether the screen is wide enough for the Original beside the form; true where it cannot be told. */
function useWide(): boolean {
  return useSyncExternalStore(
    (changed) => {
      const query = window.matchMedia?.(WIDE);
      query?.addEventListener('change', changed);
      return () => query?.removeEventListener('change', changed);
    },
    () => window.matchMedia?.(WIDE).matches ?? true,
  );
}
