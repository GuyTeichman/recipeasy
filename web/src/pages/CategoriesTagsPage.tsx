import { Link, Outlet, useMatch } from 'react-router';
import { CategoryOutline } from '../catalogue/CategoryOutline';
import { CATEGORIES_HOME, TAGS_HOME } from '../catalogue/outlineModel';
import { TagTree } from '../catalogue/TagTree';

/**
 * /categories-and-tags: the recipe tags and the ingredient categories (#174), each on a tab of its
 * own address (#499). Each shows a folded outline; a row opens the tag's or category's own page
 * (a child route), beside the outline on a wide screen and in its place on a phone, with a link
 * back. Linked from the ingredients page and from settings.
 */
export function CategoriesTagsPage() {
  const tagPage = useMatch(`${TAGS_HOME}/tags/:tagId`);
  const categoryPage = useMatch(`${CATEGORIES_HOME}/:categoryId`);
  const categories = useMatch(`${CATEGORIES_HOME}/*`) !== null;
  const detail = tagPage ?? categoryPage;
  // The tab's own page, or a page within it.
  const here = detail ? 'true' : 'page';

  return (
    <>
      <p className="back">
        <Link to="/ingredients">← Ingredients</Link>
      </p>
      <h1>Categories and tags</h1>
      <nav aria-label="Categories and tags" className="catalogue-tabs">
        <Link to={TAGS_HOME} aria-current={categories ? undefined : here}>
          Recipe tags
        </Link>
        <Link to={CATEGORIES_HOME} aria-current={categories ? here : undefined}>
          Ingredient categories
        </Link>
      </nav>
      <div className={`catalogue-panes${detail ? ' has-detail' : ''}`}>
        {categories ? (
          <CategoryOutline current={categoryPage?.params.categoryId ?? null} />
        ) : (
          <TagTree current={tagPage?.params.tagId ?? null} />
        )}
        <div className="catalogue-detail">
          <Outlet />
        </div>
      </div>
    </>
  );
}

/** The right-hand pane before a row is chosen: on a phone, where the outline fills the page, not shown. */
export function ChooseOne({ what }: { what: string }) {
  return <p className="muted catalogue-choose">Choose a {what} to see it and change it.</p>;
}
