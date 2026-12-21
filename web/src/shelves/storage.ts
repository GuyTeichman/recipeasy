// What the Recipes page remembers on this device (#285): the view last used, and the recent lucky
// picks. Storage can throw (disabled, private mode); then nothing is remembered, and the page
// still works with its defaults.

export type RecipesView = 'shelves' | 'list';

export const VIEW_KEY = 'recipeasy.recipesView';
export const RECENT_PICKS_KEY = 'recipeasy.luckyRecent';

/** The view last used here; Shelves when none is stored. */
export function readView(): RecipesView {
  try {
    return localStorage.getItem(VIEW_KEY) === 'list' ? 'list' : 'shelves';
  } catch {
    return 'shelves';
  }
}

export function saveView(view: RecipesView) {
  try {
    localStorage.setItem(VIEW_KEY, view);
  } catch {
    // Not remembered; still shown for this visit.
  }
}

/** The recent lucky picks, most recent first; none when nothing readable is stored. */
export function readRecentPicks(): string[] {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(RECENT_PICKS_KEY) ?? '[]');
    return Array.isArray(stored) ? stored.filter((key) => typeof key === 'string') : [];
  } catch {
    return [];
  }
}

export function saveRecentPicks(keys: readonly string[]) {
  try {
    localStorage.setItem(RECENT_PICKS_KEY, JSON.stringify(keys));
  } catch {
    // Not remembered: the next draw may repeat one.
  }
}
