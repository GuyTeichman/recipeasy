import { useQueryClient } from '@tanstack/react-query';
import { useRef, useState } from 'react';
import { useSearchParams } from 'react-router';
import {
  getGetShelfLayoutSettingQueryKey,
  putShelfLayoutSetting,
} from '../api/generated/recipeasy';
import type { ShelfLayoutSetting, TagNodeOut } from '../api/generated/recipeasy.schemas';
import { useCanWrite } from '../auth/session';
import { type Tagged, tagsInUse } from '../matrix/matrix';
import { useOffline } from '../offline/connection';
import {
  drawLucky,
  moveShelf,
  rememberPick,
  type ShelfEntry,
  shelfOrder,
  topTags,
} from './shelves';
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

/**
 * The cook's order and visibility of the front page's shelves, arranged on the shelves themselves
 * (#388): up and down buttons and a Show box per shelf, which work alike with a finger, a mouse or a
 * keyboard (no drag). Saved at once, on the server, so every device shows the same. Owners only
 * (`writable`), and only online.
 */
export function useShelfArranging(tags: readonly TagNodeOut[], layout: ShelfLayoutSetting) {
  const writable = useCanWrite();
  const offline = useOffline();
  const queryClient = useQueryClient();
  const [failed, setFailed] = useState(false);
  // Saves one at a time, so the server ends on the last tap: each tap shows at once, and a save
  // still waiting when a newer tap comes is skipped for it. The chain outlives the page, so a
  // tap made just before leaving it is still saved.
  const latest = useRef<ShelfLayoutSetting | null>(null);
  const saving = useRef<Promise<void>>(Promise.resolve());

  const key = getGetShelfLayoutSettingQueryKey();
  const save = (next: ShelfLayoutSetting) => {
    // A refetch still on its way would put the old layout back over this tap.
    void queryClient.cancelQueries({ queryKey: key });
    queryClient.setQueryData(key, next);
    latest.current = next;
    saving.current = saving.current.then(async () => {
      if (latest.current !== next) return;
      try {
        const saved = await putShelfLayoutSetting(next);
        if (latest.current === next) {
          latest.current = null;
          queryClient.setQueryData(key, saved);
        }
        setFailed(false);
      } catch {
        if (latest.current === next) latest.current = null;
        setFailed(true);
        // Show what the server holds after all.
        await queryClient.invalidateQueries({ queryKey: key });
      }
    });
  };

  // Each tap builds on the one before, even if the page has not shown that one yet.
  // While a save is on its way, the last tap is the truth, whatever a refetch put in the cache.
  const current = () =>
    latest.current ?? queryClient.getQueryData<ShelfLayoutSetting>(key) ?? layout;
  return {
    writable,
    offline,
    failed,
    /** Every shelf there can be, in the order shown, hidden or empty ones too. */
    order: shelfOrder(tags, layout),
    hidden: new Set(layout.hidden),
    names: new Map(topTags(tags).map((tag) => [tag.id, tag.name])),
    /** Whether the cook has changed anything from the default. */
    changed: layout.order.length > 0 || layout.hidden.length > 0,
    /** Move a shelf one place; false when it is at that end already. */
    move(id: string, by: -1 | 1): boolean {
      const before = current();
      const next = moveShelf(tags, before, id, by);
      if (next === null) return false;
      save({ order: next, hidden: before.hidden });
      return true;
    },
    show(id: string, on: boolean) {
      const { order: kept, hidden: before } = current();
      save({ order: kept, hidden: on ? before.filter((h) => h !== id) : [...before, id] });
    },
    reset: () => save({ order: [], hidden: [] }),
  };
}

export type ShelfArranging = ReturnType<typeof useShelfArranging>;
