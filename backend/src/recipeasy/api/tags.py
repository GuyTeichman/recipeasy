"""REST endpoints for manual tags, and the tag bodies a recipe carries."""

from typing import Literal, cast

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict, Field

from recipeasy import db
from recipeasy.api.auth import Owner, Reader
from recipeasy.api.deps import Connection
from recipeasy.api.errors import CONFLICT, NOT_FOUND
from recipeasy.api.recipe_fields import Id, Name
from recipeasy.domain.catalogue import Tag
from recipeasy.domain.tag_hierarchy import MAX_LEVELS, MAX_PARENTS
from recipeasy.repositories import tags as tags_repo

router = APIRouter(prefix='/api', tags=['recipes'])


TagKind = Literal['type', 'cuisine', 'occasion', 'other']


class TagIn(BaseModel):
    """A manual tag, found by name (compared by name key) or created if new."""

    model_config = ConfigDict(extra='forbid')

    name: Name
    kind: TagKind


class TagOut(TagIn):
    """A stored manual tag."""

    id: Id

    @classmethod
    def from_domain(cls, tag: Tag) -> 'TagOut':
        """Describe a stored tag."""
        return cls(id=tag.id, name=tag.name, kind=_kind(tag))


def _kind(tag: Tag) -> TagKind:
    """A stored tag's kind: one of the `tag_kind` table's rows, which the `tag.kind` column references."""
    return cast(TagKind, tag.kind)


class TagNodeOut(TagOut):
    """A stored manual tag with its place in the type tag hierarchy."""

    parents: list[Id] = Field(
        description='The type tags this one sits under, by the name key of their names; empty for a top tag, and '
        'always for a cuisine, occasion or other tag. A recipe under any of them is under this one too, for search'
    )


def tag_node_out(tag: Tag, parents: tuple[str, ...] = ()) -> TagNodeOut:
    """A tag as the tag endpoints give it."""
    return TagNodeOut(id=tag.id, name=tag.name, kind=_kind(tag), parents=list(parents))


class TagUpdateIn(TagIn):
    """A tag's new name, kind and, optionally, parents."""

    parents: list[Id] | None = Field(
        default=None,
        description=f'The type tags it sits under, replacing the ones it has; left out (or null), they are kept. '
        f'Type tags only, at most {MAX_PARENTS}, no cycle, and at most {MAX_LEVELS} tags along any path from a top '
        'tag down; a 422 at `parents` (and the index) says which rule a value breaks',
    )


@router.get('/tags', dependencies=[Reader], tags=['tags'])
def list_tags(conn: Connection) -> list[TagNodeOut]:
    """List every stored manual tag, ordered by the name key of its name, with its parents.

    The whole type tag hierarchy in one call: each tag lists the tags it sits under.
    """
    with db.read_snapshot(conn):
        tags, links = tags_repo.list_tags(conn), tags_repo.links(conn)
    return [tag_node_out(tag, links.get(tag.id, ())) for tag in tags]


@router.post('/tags', dependencies=[Owner], tags=['tags'])
def ensure_tag(conn: Connection, body: TagIn) -> TagOut:
    """Find a manual tag by name (compared by name key), storing it if new, so a variant's patch can add it by id.

    422 at `kind` if the name is stored with another kind.
    """
    tag = tags_repo.ensure_tag(conn, body.name.strip(), body.kind)
    return TagOut.from_domain(tag)


class TagMergeIn(BaseModel):
    """The tag a merge keeps."""

    model_config = ConfigDict(extra='forbid')

    into: Id = Field(description='The tag every use moves onto; not the merged tag itself')


class DroppedLinkOut(BaseModel):
    """A link a merge did not carry over onto the kept tag."""

    tag_id: Id = Field(description='The tag that would have been under `parent_id`')
    parent_id: Id
    reason: Literal['self', 'duplicate', 'cycle', 'kind'] = Field(
        description='self: the two merged tags were linked, so the kept tag would be under itself. duplicate: the '
        'link is there already. cycle: it would put a tag under itself. kind: the kept tag is not a type tag, and '
        'only type tags are linked'
    )


class TagMergedOut(TagNodeOut):
    """The kept tag after a merge, and the links of the merged tag it did not take over."""

    dropped_links: list[DroppedLinkOut]


class TagUsageOut(BaseModel):
    """How many recipes and variants use a manual tag, so a delete can say what it takes the tag off."""

    tag_id: Id
    recipes: int = Field(description='Recipes that carry it themselves')
    variants: int = Field(
        description='Variants whose patch adds or removes it (one this version cannot read is left out)'
    )


@router.get('/tags/usage', dependencies=[Reader], tags=['tags'])
def list_tag_usage(conn: Connection) -> list[TagUsageOut]:
    """How many recipes and variants use each stored manual tag, in the order `GET /api/tags` lists them."""
    return [TagUsageOut(tag_id=u.tag_id, recipes=u.recipes, variants=u.variants) for u in tags_repo.usage(conn)]


@router.put('/tags/{tag_id}', dependencies=[Owner], tags=['tags'], responses=NOT_FOUND | CONFLICT)
def update_tag(conn: Connection, tag_id: str, body: TagUpdateIn) -> TagNodeOut:
    """Rename a manual tag, change its kind or set its parents, keeping its id; 409 if another tag has the name.

    Every recipe and variant carrying it, and search, show the new name at once; its links stay unless `parents` is
    given. A 422 at `parents` for a hierarchy rule a parent breaks, and at `kind` for a tag that keeps links but is
    no longer a type tag.
    """
    tag = tags_repo.update_tag(conn, Tag(tag_id, body.name.strip(), body.kind), body.parents)
    return tag_node_out(tag, tags_repo.links(conn).get(tag.id, ()))


@router.post('/tags/{tag_id}/merge', dependencies=[Owner], tags=['tags'], responses=NOT_FOUND | CONFLICT)
def merge_tag(conn: Connection, tag_id: str, body: TagMergeIn) -> TagMergedOut:
    """Merge a manual tag into another: every recipe and variant using it uses `into` instead, and it is deleted.

    Its parents and children move onto `into`, but for the links listed in `dropped_links`. One transaction.
    Returns the kept tag. 422 at `into` if it is this tag or no tag; 409 if a variant this version cannot read may
    use the tag, or if the links would give a tag more than 3 parents or a path more than 4 levels.
    """
    tag, dropped = tags_repo.merge_tag(conn, tag_id, body.into)
    node = tag_node_out(tag, tags_repo.links(conn).get(tag.id, ()))
    return TagMergedOut(
        **node.model_dump(),
        dropped_links=[DroppedLinkOut(tag_id=d.tag_id, parent_id=d.parent_id, reason=d.reason) for d in dropped],
    )


@router.delete('/tags/{tag_id}', dependencies=[Owner], status_code=204, tags=['tags'], responses=NOT_FOUND | CONFLICT)
def delete_tag(conn: Connection, tag_id: str) -> Response:
    """Delete a manual tag, in use or not: it comes off every recipe, and out of every variant's patch.

    The tags under it move under its parents. 409 if a variant this version cannot read may use it, or if a tag
    under it would then have more than 3 parents. Ask first: `GET /api/tags/usage` says how many use it.
    """
    tags_repo.delete_tag(conn, tag_id)
    return Response(status_code=204)
