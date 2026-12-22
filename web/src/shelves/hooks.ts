import { useState } from 'react';
import { useSearchParams } from 'react-router';
import type { TagNodeOut } from '../api/generated/recipeasy.schemas';
import { type Tagged, tagsInUse } from '../matrix/matrix';
import { drawLucky, rememberPick, type ShelfEntry } from './shelves';
import { readRecentPicks, saveRecentPicks } from './storage';

/** The address's chosen tags (`?tag=<id>`), shared by every view so a filter carries across. */
export function useTagFilter(items: readonly Tagged[], allTags: readonly TagNodeOut[]) {
  const [searchParams, setSearchParams] = useSearchParams();
  // A tag nothing is under (deleted, or a stale bookmark) is ignored, as on the matrix: kept, it
  // would empty the page with no ticked box to explain why.
  const known = new Set(tagsInUse(items, allTags).map((tag) => tag.id));
  const chosen = searchParams.getAll('tag').filter((id) => known.has(id));

  function setChosen(ids: readonly string[]) {
    const next = new URLSearchParams(searchParams);
    next.delete('tag');
    for (const id of ids) next.append('tag', id);
    setSearchParams(next, { replace: true });
  }
  return {
    chosen,
    toggle: (id: string, on: boolean) =>
      setChosen(on ? [...chosen.filter((tag) => tag !== id), id] : chosen.filter((t) => t !== id)),
    clear: () => setChosen([]),
  };
}

/** `?tag=…` for each chosen tag, to carry the filter onto another view or shelf. */
export function filterQuery(chosen: readonly string[], extra: Record<string, string> = {}) {
  const params = new URLSearchParams(extra);
  for (const id of chosen) params.append('tag', id);
  const query = params.toString();
  return query ? `?${query}` : '';
}

/** A lucky draw's scope: what it picks from, and what to call it. */
export interface LuckyScope {
  name: string;
  pool: readonly ShelfEntry[];
}

/**
 * The 🎲 draws: a pick from a scope, avoiding the recent picks this device remembers, and another
 * from the same scope on "Try another". `scopeFor` turns a scope id into what it holds now, so a
 * change of filter between draws is taken into account.
 */
export function useLuckyDraw(scopeFor: (id: string) => LuckyScope) {
  const [drawn, setDrawn] = useState<{ scope: string; pick: ShelfEntry | null } | null>(null);
  function draw(scope: string) {
    const { pool } = scopeFor(scope);
    const recent = readRecentPicks();
    const pick = drawLucky(pool, recent);
    if (pick !== null) saveRecentPicks(rememberPick(recent, pick.key));
    setDrawn({ scope, pick });
  }
  return {
    drawn: drawn === null ? null : { ...drawn, name: scopeFor(drawn.scope).name },
    draw,
    close: () => setDrawn(null),
  };
}
