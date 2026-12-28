import { useEffect, useId, useMemo, useState } from 'react';
import { Link } from 'react-router';
import { checkServer } from '../api/errors';
import { useListAllVariants, useListRecipes } from '../api/generated/recipeasy';
import { EditLink } from '../offline/OfflineParts';
import { savedAgo } from '../offline/policy';
import {
  openedEntries,
  pruneOpened,
  readOpened,
  recentlyChanged,
  type RecentEntry,
} from './recent';

/**
 * What search shows before anything is typed or filtered (#392): the recipes opened on this device,
 * then those changed last. Read from the recipe and variant lists, which the offline copy keeps, so it
 * shows offline too.
 */
export function SearchStart() {
  const recipes = useListRecipes();
  const variants = useListAllVariants();
  const loaded = recipes.isSuccess && variants.isSuccess;
  // Read once per visit: what this page shows is what was opened before it.
  const keys = useMemo(() => readOpened(), []);
  // When the page opened: how long ago each was changed is said from then, without ticking.
  const [now] = useState(Date.now);
  // Only lists fetched since the page opened, and not being fetched again, say what is gone: a list
  // cached from before a variant was made would forget it.
  const fresh =
    loaded &&
    !recipes.isFetching &&
    !variants.isFetching &&
    recipes.dataUpdatedAt >= now &&
    variants.dataUpdatedAt >= now;
  useEffect(() => {
    if (fresh) pruneOpened(recipes.data, variants.data);
  }, [fresh, recipes.data, variants.data]);

  if (recipes.isError || variants.isError) {
    return (
      <p role="alert" className="notice notice-error">
        {checkServer('Could not load the recent recipes')}
      </p>
    );
  }
  if (!loaded) return <p role="status">Loading…</p>;
  if (recipes.data.length === 0) {
    return (
      <p role="status">
        No recipes yet.{' '}
        <EditLink to="/recipes/new" draftable>
          Add one
        </EditLink>
        .
      </p>
    );
  }
  const opened = openedEntries(keys, recipes.data, variants.data);
  const changed = recentlyChanged(recipes.data, variants.data);
  return (
    <div className="search-start">
      {opened.length > 0 && <RecentList title="Recently opened" entries={opened} />}
      <RecentList
        title="Recently changed"
        entries={changed}
        when={(entry) => savedAgo(Date.parse(entry.updatedAt), now)}
      />
    </div>
  );
}

function RecentList({
  title,
  entries,
  when,
}: {
  title: string;
  entries: RecentEntry[];
  when?: (entry: RecentEntry) => string;
}) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className="search-recent">
      <h2 id={headingId}>{title}</h2>
      <ul className="recent-list">
        {entries.map((entry) => (
          <li key={entry.key}>
            <Link to={entry.href} dir="auto">
              {entry.title}
            </Link>
            {entry.variantOf !== null && (
              <span className="muted">
                {' '}
                · Variant of <bdi>{entry.variantOf}</bdi>
              </span>
            )}
            {when !== undefined && <span className="muted"> · {when(entry)}</span>}
          </li>
        ))}
      </ul>
    </section>
  );
}
