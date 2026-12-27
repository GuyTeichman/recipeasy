import { type ReactNode, type RefObject, useEffect, useRef } from 'react';
import { Link, useLocation } from 'react-router';
import type { OutlineNode } from './outlineModel';

// The folded outline both tabs of the Categories and tags page show (#499), and the frame of a
// tag's or category's own page.

interface OutlineProps {
  nodes: OutlineNode[];
  label: string;
  /** The open page's tag or category: its rows are marked. */
  current: string | null;
  isOpen: (node: OutlineNode) => boolean;
  onToggle: (node: OutlineNode) => void;
  /** The disclosure button's name: "Tags inside Frostings". */
  insideLabel: (name: string) => string;
}

/**
 * Nested lists of links, only the top level shown until a row is opened with its ▸ button (a
 * disclosure, with aria-expanded): the rows carry no other buttons, a row's actions are on its page.
 */
export function OutlineList(props: OutlineProps) {
  const { nodes, label, current, isOpen, onToggle, insideLabel } = props;
  return (
    <ul className="outline-list" aria-label={label}>
      {nodes.map((node) => {
        const open = node.children.length > 0 && isOpen(node);
        return (
          <li key={node.key}>
            <div className="outline-row">
              {node.children.length > 0 ? (
                <button
                  type="button"
                  className="outline-toggle"
                  aria-expanded={open}
                  aria-label={insideLabel(node.name)}
                  onClick={() => onToggle(node)}
                >
                  <span aria-hidden="true">{open ? '▾' : '▸'}</span>
                </button>
              ) : (
                <span className="outline-toggle" aria-hidden="true" />
              )}
              {/* Name and counts wrap within this, never under the ▸, with large text on a phone. */}
              <span className="outline-main">
                <span className="outline-text">
                  <Link
                    to={node.href}
                    className="outline-link"
                    dir="auto"
                    data-outline-id={node.id}
                    aria-current={node.id === current ? 'page' : undefined}
                  >
                    {node.name}
                  </Link>
                  {node.note !== '' && <span className="outline-note muted">{node.note}</span>}
                </span>
                <span className="outline-counts muted">{node.counts}</span>
              </span>
            </div>
            {open && <OutlineList {...props} nodes={node.children} label={`Inside ${node.name}`} />}
          </li>
        );
      })}
    </ul>
  );
}

/**
 * A tag's or category's page: its breadcrumb, whose first link is the way back to the outline on a
 * phone (where the page stands in for it), and its heading, which takes focus when the page is
 * opened from a link.
 */
export function DetailFrame({
  crumbs,
  name,
  children,
}: {
  crumbs: { to: string; label: string }[];
  name: string;
  children: ReactNode;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  useFocusOnOpen(heading);
  return (
    <section className="catalogue-detail-page" aria-labelledby="catalogue-detail-heading">
      <nav aria-label="Breadcrumb">
        <ol className="crumbs">
          {crumbs.map((crumb) => (
            <li key={crumb.to}>
              <Link to={crumb.to} dir="auto">
                {crumb.label}
              </Link>
            </li>
          ))}
        </ol>
      </nav>
      <h2 id="catalogue-detail-heading" ref={heading} tabIndex={-1} dir="auto">
        {name}
      </h2>
      {children}
    </section>
  );
}

/** Focus the heading when the page is opened from a link, not when the app starts on it. */
function useFocusOnOpen(heading: RefObject<HTMLElement | null>) {
  const { key } = useLocation();
  useEffect(() => {
    if (key !== 'default') heading.current?.focus();
    // Once per page opened: a save on it leaves focus where the cook is.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
}
