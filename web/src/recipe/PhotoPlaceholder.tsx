/** A neutral stand-in for a recipe photo; decorative, so hidden from screen readers. */
export function PhotoPlaceholder() {
  return (
    <span className="photo-placeholder" aria-hidden="true">
      <svg
        viewBox="0 0 24 24"
        width="32"
        height="32"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
      >
        {/* A plate and fork: says "food" without implying a real photo. */}
        <circle cx="13" cy="12" r="7" />
        <circle cx="13" cy="12" r="4" />
        <path d="M4 4v6M2.5 4v3.5a1.5 1.5 0 0 0 3 0V4M4 10v10" strokeLinecap="round" />
      </svg>
    </span>
  );
}
