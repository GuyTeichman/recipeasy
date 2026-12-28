import { type KeyboardEvent, type ReactNode, useEffect, useId, useRef, useState } from 'react';
import { Link } from 'react-router';

/** One line of a menu: a link (`to`) or an action (`onSelect`). */
export interface MenuItem {
  key: string;
  label: ReactNode;
  to?: string;
  onSelect?: () => void;
  /** Given for one of several choices: whether it is the one in use. */
  checked?: boolean;
  /** Shown greyed, reachable, doing nothing; `hint` says why. */
  disabled?: boolean;
  hint?: string;
  /** For a line the page's own styles show only at some widths. */
  className?: string;
}

/**
 * A button that opens a small menu under it. Arrow keys, Home and End move in the menu, Escape and
 * a tap elsewhere close it, and focus goes back to the button, unless the choice takes it elsewhere.
 */
export function MenuButton({
  label,
  items,
  disabled,
  className,
  children,
}: {
  /** What a screen reader calls the button and its menu; it starts with what the button shows. */
  label: string;
  items: MenuItem[];
  disabled?: boolean;
  className?: string;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  // Where focus goes once the menu is drawn: the choice in use (else the first), or the last item.
  const [startAt, setStartAt] = useState<'current' | 'last'>('current');
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const menuId = useId();
  const shown = open && !disabled;

  // Those shown: a line may be hidden at this width. Without checkVisibility (Safari before 17.4), at least
  // a line its own styles hide.
  const entries = () =>
    [...(root.current?.querySelectorAll<HTMLElement>('[role^="menuitem"]') ?? [])].filter(
      (entry) => entry.checkVisibility?.() ?? getComputedStyle(entry).display !== 'none',
    );

  useEffect(() => {
    if (!shown) return;
    // All of it, not only the line focused; absent in jsdom. Only when some of it is out of sight: in a
    // bar that sticks to the screen's foot the page would be scrolled to where the bar would be unstuck.
    const menu = root.current?.querySelector('[role="menu"]');
    const box = menu?.getBoundingClientRect();
    if (box && (box.top < 0 || box.bottom > window.innerHeight))
      menu?.scrollIntoView?.({ block: 'nearest' });
    const all = entries();
    const current = all.find((entry) => entry.getAttribute('aria-checked') === 'true');
    (startAt === 'last' ? all.at(-1) : (current ?? all[0]))?.focus({ preventScroll: true });
  }, [shown, startAt]);

  useEffect(() => {
    if (!shown) return;
    const elsewhere = (event: Event) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener('pointerdown', elsewhere);
    document.addEventListener('focusin', elsewhere);
    return () => {
      document.removeEventListener('pointerdown', elsewhere);
      document.removeEventListener('focusin', elsewhere);
    };
  }, [shown]);

  const show = (at: 'current' | 'last') => {
    setStartAt(at);
    setOpen(true);
  };
  const close = () => {
    setOpen(false);
    // In sight when it was opened: a bar stuck to the screen's foot is not scrolled to.
    button.current?.focus({ preventScroll: true });
  };

  const onKeyDown = (event: KeyboardEvent) => {
    if (!shown) {
      if (event.key === 'ArrowDown') show('current');
      else if (event.key === 'ArrowUp') show('last');
      else return;
      event.preventDefault();
      return;
    }
    const all = entries();
    const at = all.indexOf(document.activeElement as HTMLElement);
    // The menu is in sight already: a bar stuck to the screen's foot is not scrolled to.
    const go = (index: number) =>
      all[(index + all.length) % all.length]?.focus({ preventScroll: true });
    switch (event.key) {
      case 'ArrowDown':
        go(at + 1);
        break;
      case 'ArrowUp':
        go(at === -1 ? -1 : at - 1);
        break;
      case 'Home':
        go(0);
        break;
      case 'End':
        go(-1);
        break;
      case 'Escape':
        close();
        break;
      case ' ':
        // A link is opened by Enter alone; in a menu Space chooses too.
        all[at]?.click();
        break;
      case 'Tab':
        // On to what follows the button, as if the menu were not there.
        close();
        return;
      default:
        return;
    }
    event.preventDefault();
  };

  return (
    // The arrow keys of the button and its items, caught as they bubble up: the div only listens.
    // oxlint-disable-next-line jsx-a11y/no-static-element-interactions
    <div className="menu" ref={root} onKeyDown={onKeyDown}>
      <button
        ref={button}
        type="button"
        className={['menu-button', className].filter(Boolean).join(' ')}
        aria-label={label}
        aria-haspopup="menu"
        aria-expanded={shown}
        aria-controls={shown ? menuId : undefined}
        disabled={disabled}
        onClick={() => (shown ? close() : show('current'))}
      >
        {children}
      </button>
      {shown && (
        <div role="menu" id={menuId} aria-label={label} className="menu-list">
          {items.map((item) => (
            <Entry key={item.key} item={item} onChosen={close} />
          ))}
        </div>
      )}
    </div>
  );
}

function Entry({ item, onChosen }: { item: MenuItem; onChosen: () => void }) {
  const radio = item.checked !== undefined;
  const text = (
    <>
      <span>
        {item.label}
        {item.checked && <span aria-hidden="true"> ✓</span>}
      </span>
      {item.hint !== undefined && <span className="menu-hint">{item.hint}</span>}
    </>
  );
  if (item.to !== undefined && !item.disabled) {
    return (
      <Link
        role="menuitem"
        tabIndex={-1}
        className={['menu-item', item.className].filter(Boolean).join(' ')}
        to={item.to}
        onClick={onChosen}
      >
        {text}
      </Link>
    );
  }
  return (
    <button
      type="button"
      role={radio ? 'menuitemradio' : 'menuitem'}
      aria-checked={radio ? item.checked : undefined}
      aria-disabled={item.disabled}
      tabIndex={-1}
      className={['menu-item', item.className].filter(Boolean).join(' ')}
      onClick={() => {
        if (item.disabled) return;
        // Focus first goes back to the button; an action that opens something then takes it there.
        onChosen();
        item.onSelect?.();
      }}
    >
      {text}
    </button>
  );
}
