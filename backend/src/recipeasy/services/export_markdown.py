"""The export's Markdown files (#49): each recipe and named variant resolved and rendered by `domain.export_markdown`.

Read in the caller's snapshot, so the Markdown and `recipeasy.json` describe one state of the library.
"""

import sqlite3

from recipeasy.domain.errors import UnreadableError
from recipeasy.domain.export_markdown import FOLDER, IndexEntry, RecipeFile, file_names, index_markdown, recipe_markdown
from recipeasy.domain.names import name_key
from recipeasy.domain.recipe import Recipe
from recipeasy.domain.resolution import Library, ResolvedTree, resolve
from recipeasy.domain.scaling import ScalingError
from recipeasy.domain.variant import Variant
from recipeasy.repositories import recipes, resolution, variants

__all__ = ['markdown_files']


def markdown_files(conn: sqlite3.Connection) -> dict[str, str]:
    """Every Markdown file of an export, by its entry name (`markdown/index.md`, `markdown/<file>.md`)."""
    library = resolution.library(conn)
    bases = recipes.list_recipes(conn)
    titles = {recipe.id: recipe.title for recipe in bases}
    rows = conn.execute('SELECT * FROM variant').fetchall()
    rows.sort(key=lambda row: (name_key(row['name']), row['id']))
    readable: dict[str, Variant] = {}
    for row in rows:
        try:
            readable[row['id']] = variants.variant_from_row(row)
        except UnreadableError:
            pass  # kept as stored in recipeasy.json; the index says it is unreadable
    names = file_names(
        [(recipe.id, recipe.title) for recipe in bases]
        + [(row['id'], f'{titles[row["base_recipe_id"]]} {row["name"]}') for row in rows]
    )

    by_id = {recipe.id: recipe for recipe in bases}
    pages: dict[str, RecipeFile] = {}
    for recipe in bases:
        tree = _resolve(recipe, None, library)
        pages[recipe.id] = RecipeFile(tree.recipe if tree is not None else recipe)
    for row in rows:
        variant = readable.get(row['id'])
        resolved = _resolve(by_id[row['base_recipe_id']], variant, library) if variant is not None else None
        if resolved is not None:
            pages[row['id']] = RecipeFile(
                resolved.recipe, variant_name=row['name'], base_file=names[row['base_recipe_id']], stale=resolved.stale
            )

    links: dict[tuple[str, str | None], tuple[str, str | None]] = {
        (recipe.id, None): (recipe.title, names[recipe.id]) for recipe in bases
    }
    for row in rows:
        title = f'{titles[row["base_recipe_id"]]}: {row["name"]}'
        links[(row['base_recipe_id'], row['id'])] = (title, names[row['id']] if row['id'] in pages else None)
    densities = {row[0]: row[1] for row in conn.execute('SELECT id, density_g_per_ml FROM ingredient')}

    files = {
        f'{FOLDER}/{names[page_id]}': recipe_markdown(page, links=links, densities=densities)
        for page_id, page in pages.items()
    }
    entries = [
        IndexEntry(
            recipe.title,
            names[recipe.id],
            tuple(
                (
                    row['name'],
                    names[row['id']] if row['id'] in pages else None,
                    bool(pages[row['id']].stale) if row['id'] in pages else False,
                )
                for row in rows
                if row['base_recipe_id'] == recipe.id
            ),
        )
        for recipe in bases
    ]
    files[f'{FOLDER}/index.md'] = index_markdown(entries)
    return files


def _resolve(recipe: Recipe, variant: Variant | None, library: Library) -> ResolvedTree | None:
    """The recipe or variant resolved; None for a tree resolution refuses (deeper than its limits, say).

    Saving checks the same limits, so this is for data written some other way: the export goes on without it.
    """
    try:
        return resolve(recipe, variant, library)
    except ScalingError:
        return None
