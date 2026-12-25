import type { ReactNode } from 'react';

// The main places' icons, drawn above their names in a phone's tab bar (#382) and hidden on a wider
// screen. Plain strokes in the text's colour, so the current place's colour reaches its icon too.

function Icon({ children }: { children: ReactNode }) {
  return (
    <svg
      className="tab-icon"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {children}
    </svg>
  );
}

export const RecipesIcon = () => (
  <Icon>
    <path d="M5 4.5A1.5 1.5 0 0 1 6.5 3H19v15H6.5A1.5 1.5 0 0 0 5 19.5z" />
    <path d="M5 19.5A1.5 1.5 0 0 0 6.5 21H19v-3" />
  </Icon>
);

export const SearchIcon = () => (
  <Icon>
    <circle cx="11" cy="11" r="6.5" />
    <path d="m20 20-4.4-4.4" />
  </Icon>
);

export const ImportIcon = () => (
  <Icon>
    <path d="M12 3v12" />
    <path d="m7 10 5 5 5-5" />
    <path d="M5 20h14" />
  </Icon>
);

export const ShoppingIcon = () => (
  <Icon>
    <path d="M3.5 9h17l-1.8 11H5.3z" />
    <path d="m8.5 9 3.5-5.5L15.5 9" />
  </Icon>
);

export const DraftsIcon = () => (
  <Icon>
    <path d="M14 3H6.5v18h11V6.5z" />
    <path d="M14 3v3.5h3.5" />
    <path d="M9.5 12.5h5M9.5 16.5h3" />
  </Icon>
);
