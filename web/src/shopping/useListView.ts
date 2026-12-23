import { useState } from 'react';

/** How a shopping list is laid out: one list whose ticked rows move to the basket, or grouped by aisle. */
export type ListView = 'list' | 'aisles';

export const VIEW_KEY = 'recipeasy.shopping-view.v1';

function read(): ListView {
  try {
    return localStorage.getItem(VIEW_KEY) === 'aisles' ? 'aisles' : 'list';
  } catch {
    return 'list';
  }
}

/** The list's layout, remembered in this browser; the plain list until another is chosen. */
export function useListView(): [ListView, (next: ListView) => void] {
  const [view, setView] = useState(read);
  const choose = (next: ListView) => {
    setView(next);
    try {
      localStorage.setItem(VIEW_KEY, next);
    } catch {
      // Not remembered, but still applied for this visit.
    }
  };
  return [view, choose];
}
