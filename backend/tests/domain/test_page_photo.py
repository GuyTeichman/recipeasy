"""Finding the photo a page names as its own when its recipe data names none (#433). Every page here is invented."""

import json

import pytest
from cpu_time import cpu_time_under

from recipeasy.domain.page_photo import page_photo

BASE = 'https://kitchen.example/buns/'


def meta(name: str, content: str | None, attribute: str = 'property') -> str:
    return f'<meta {attribute}="{name}"' + ('' if content is None else f' content="{content}"') + '/>'


def ld(*nodes: dict) -> str:
    data = json.dumps({'@context': 'https://schema.org', '@graph': list(nodes)})
    return f'<script type="application/ld+json">{data}</script>'


def page(head: str = '', body: str = '') -> str:
    return f'<html><head>{head}</head><body><h1>Walnut buns</h1><p>Soft buns.</p>{body}</body></html>'


ARTICLE = {'@type': 'Article', 'headline': 'Walnut buns', 'image': 'https://kitchen.example/data.jpg'}
SHOWN = '<img src="/shown.jpg">'


@pytest.mark.parametrize('missing', ['', meta('og:image', None), meta('og:image', ''), meta('og:image', '  ')])
def test_the_places_are_tried_in_order(missing):
    everywhere = ld(ARTICLE)
    tags = [
        meta('og:image:secure_url', 'https://kitchen.example/secure.jpg'),
        meta('twitter:image', 'https://kitchen.example/twitter.jpg', 'name'),
        meta('twitter:image:src', 'https://kitchen.example/src.jpg', 'name'),
    ]
    # The tags stand in reverse order on the page: it is not the page's order that decides.
    found = [page_photo(page(missing + everywhere + ''.join(reversed(tags[n:])), SHOWN), BASE) for n in range(4)]
    assert found == [f'https://kitchen.example/{name}.jpg' for name in ('secure', 'twitter', 'src', 'data')]
    assert page_photo(page(missing, SHOWN), BASE) == 'https://kitchen.example/shown.jpg'
    assert page_photo(page(missing), BASE) is None
    first = meta('OG:Image', 'https://kitchen.example/og.jpg', 'name')  # as some pages write it
    assert page_photo(page(everywhere + tags[0] + missing + first, SHOWN), BASE) == 'https://kitchen.example/og.jpg'


@pytest.mark.parametrize(
    'address',
    [
        'javascript:alert(1)',
        'data:image/png;base64,AAAA',
        'ftp://kitchen.example/a.jpg',
        'https://user:secret@kitchen.example/a.jpg',
        'http://[broken/a.jpg',
        'https://kitchen.example/logo.svg',
        'https://kitchen.example/' + 'a' * 2048 + '.jpg',
    ],
)
def test_an_address_that_cannot_be_offered_gives_way_to_the_next_place(address):
    data = ld(ARTICLE | {'image': [address, '/data.jpg']})
    assert page_photo(page(meta('og:image', address)), BASE) is None
    assert page_photo(page(meta('og:image', address) + data), BASE) == 'https://kitchen.example/data.jpg'


def test_relative_addresses_are_read_from_the_pages_own():
    assert page_photo(page(meta('og:image', '../img/a.jpg?w=1&amp;h=2')), BASE) == (
        'https://kitchen.example/img/a.jpg?w=1&h=2'
    )
    assert page_photo(page(ld(ARTICLE | {'image': '//cdn.example/b.jpg'})), BASE) == 'https://cdn.example/b.jpg'


@pytest.mark.parametrize('kind', ['Article', 'BlogPosting', 'NewsArticle', 'WebPage', ['WebPage', 'FAQPage']])
@pytest.mark.parametrize('field', ['image', 'primaryImageOfPage', 'thumbnailUrl'])
def test_the_articles_data_names_it(kind, field):
    node = {'@type': kind, field: '/data.jpg'}
    assert page_photo(page(ld(node)), BASE) == 'https://kitchen.example/data.jpg'


def test_an_image_named_by_reference_is_followed():
    photo = {'@type': 'ImageObject', '@id': f'{BASE}#primaryimage', 'contentUrl': 'https://kitchen.example/ref.jpg'}
    article = {'@type': 'Article', 'image': {'@id': f'{BASE}#primaryimage'}}
    assert page_photo(page(ld(article, photo)), BASE) == 'https://kitchen.example/ref.jpg'
    assert page_photo(page(ld(article)), BASE) is None  # it names nothing on the page


def test_a_full_photo_comes_before_a_thumbnail_and_an_article_inside_a_page_is_read():
    article = {'@type': 'BlogPosting', 'thumbnailUrl': '/small.jpg'}
    web_page = {'@type': 'WebPage', 'primaryImageOfPage': {'@type': 'ImageObject', 'url': '/full.jpg'}}
    assert page_photo(page(ld(article, web_page)), BASE) == 'https://kitchen.example/full.jpg'
    assert (
        page_photo(page(ld({'@type': 'WebPage', 'mainEntity': article})), BASE) == 'https://kitchen.example/small.jpg'
    )


def test_data_of_other_things_is_not_the_pages_photo():
    logo = {'@type': 'Organization', 'logo': '/logo.jpg', 'image': '/logo.jpg'}
    author = {'@type': 'Person', 'image': '/cook.jpg'}
    news = {'@type': 'NewsArticle', 'headline': 'Buns', 'publisher': logo, 'author': author}
    assert page_photo(page(ld(logo, author, news)), BASE) is None


def test_the_first_photo_the_article_shows_not_a_logo_an_icon_or_another_recipes():
    body = (
        '<img src="/icon.png" width="32" height="32"><img src="/logo.svg">'
        '<h2>More recipes</h2><img src="/other.jpg">'
        '<h2>Shaping</h2><img src="/first.jpg"><h2>How to make them</h2><img src="/step.jpg">'
    )
    document = page(body=body).replace('<body>', '<body><img src="/masthead.png">')
    assert page_photo(document, BASE) == 'https://kitchen.example/first.jpg'  # though a method follows it


def test_a_photo_after_the_recipe_card_is_not_the_dish():
    body = '<div class="recipe-card"><img src="/card.jpg"></div><h2>Buns, again</h2><img src="/other.jpg">'
    assert page_photo(page(body=body), BASE) is None


def test_a_title_that_reads_like_another_section_keeps_the_photo():
    document = page(body=SHOWN).replace('Walnut buns', 'Why these buns need more honey')
    assert page_photo(document, BASE) == 'https://kitchen.example/shown.jpg'


@pytest.mark.parametrize('hostile', ['<![', '<meta ' * 10, '<script type="application/ld+json">{', '', '\0'])
def test_a_broken_page_names_no_photo(hostile):
    assert page_photo(hostile, BASE) is None


def test_a_hostile_page_costs_little():
    loop = [{'@type': 'Article', '@id': f'#{n}', 'image': [{'@id': '#0'}] * 100} for n in range(1_000)]
    document = page(meta('og:image', 'javascript:1') * 50_000 + ld(*loop), '<img src="data:x">' * 20_000)
    with cpu_time_under(10):
        assert page_photo(document, BASE) is None
