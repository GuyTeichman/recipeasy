import { Link, useParams, useSearchParams } from 'react-router';
import { LoadError } from '../api/LoadError';
import { useListAllVariants, useListRecipes, useListTags } from '../api/generated/recipeasy';
import type { TagNodeOut } from '../api/generated/recipeasy.schemas';
import { LuckyPick, ShelfRow, TagFilterBar } from '../shelves/ShelfParts';
import { filterQuery, useLuckyDraw, useTagFilter } from '../shelves/hooks';
import {
  childShelves,
  filterEntries,
  luckyPool,
  readVariants,
  shelfEntries,
} from '../shelves/shelves';

const NO_TAGS: TagNodeOut[] = [];

/**
 * A tag's page, opened from its shelf's title (#285): a sub-shelf for each tag directly under it
 * (Cakes → Cheesecakes, Layer cakes, …), within the chosen tags, each with its own 🎲, and a 🎲 for
 * everything under the tag. A shelf hidden on the front page still has its page.
 */
export function ShelfPage() {
  const { tagId = '' } = useParams();
  const recipes = useListRecipes();
  const variants = useListAllVariants();
  const tagList = useListTags();
  const [searchParams] = useSearchParams();
  const allTags = Array.isArray(tagList.data) ? tagList.data : NO_TAGS;
  const variantList = readVariants(variants.data);
  const entries = shelfEntries(recipes.data ?? [], variantList);
  const filter = useTagFilter(entries, allTags);
  const tag = allTags.find((t) => t.id === tagId);
  const shown = filterEntries(entries, filter.chosen, allTags);
  const shelves = childShelves(tagId, shown, allTags);
  const lucky = useLuckyDraw((scope) => {
    if (scope === 'all') return { name: tag?.name ?? 'this tag', pool: luckyPool(shelves) };
    const shelf = shelves.find((s) => s.id === scope);
    return { name: shelf?.name ?? 'this shelf', pool: shelf?.entries ?? [] };
  });
  const filtered = searchParams.getAll('tag');
  const back = `/${filterQuery(filtered)}`;
  // Named for where it goes (#391): the Recipes page keeps the filter carried here.
  const backName = filtered.length > 0 ? 'Recipes with the chosen tags' : 'All recipes';

  if (recipes.isPending || tagList.isPending) return <p role="status">Loading recipes…</p>;
  if (recipes.isError || tagList.isError) {
    return <LoadError what="recipes" />;
  }
  if (tag === undefined) {
    return (
      <>
        <h1>No such shelf</h1>
        <p>
          The tag may have been deleted. <Link to={back}>{backName}</Link>
        </p>
      </>
    );
  }
  return (
    <>
      <p className="breadcrumb">
        <Link to={back}>{backName}</Link>
      </p>
      <div className="page-heading">
        <h1 dir="auto">{tag.name}</h1>
        {luckyPool(shelves).length > 1 && (
          <button type="button" className="lucky-button" onClick={() => lucky.draw('all')}>
            <span aria-hidden="true">🎲</span> I'm feeling lucky
          </button>
        )}
      </div>
      {variants.isError && (
        <p role="alert" className="error">
          Could not load the variants: only recipes are shelved. Reload to try again.
        </p>
      )}
      {/* The same Filter as on the Recipes page (#388). */}
      <div className="recipes-toolbar">
        <TagFilterBar items={entries} allTags={allTags} filter={filter} />
      </div>
      {lucky.drawn !== null && (
        <LuckyPick
          drawn={lucky.drawn}
          onAnother={() => lucky.draw(lucky.drawn!.scope)}
          onClose={lucky.close}
        />
      )}
      {shelves.length === 0 ? (
        <p>
          {filter.chosen.length > 0
            ? 'Nothing under this tag has all the chosen tags.'
            : 'Nothing is under this tag yet.'}
        </p>
      ) : (
        shelves.map((shelf) => (
          <ShelfRow
            key={shelf.id}
            shelf={shelf}
            chosen={filter.chosen}
            onLucky={() => lucky.draw(shelf.id)}
          />
        ))
      )}
    </>
  );
}
