"""Finding the photo a page names as its own when its recipe data names none (#433). Every page here is invented."""

import json

import pytest
from cpu_time import cpu_time_under

from recipeasy.domain.article import read_article
from recipeasy.domain.page_photo import page_photo

BASE = 'https://kitchen.example/buns/'


def meta(name: str, content: str | None, attribute: str = 'property') -> str:
    return f'<meta {attribute}="{name}"' + ('' if content is None else f' content="{content}"') + '/>'


def ld(*nodes: dict) -> str:
    data = json.dumps({'@context': 'https://schema.org', '@graph': list(nodes)})
    return f'<script type="application/ld+json">{data}</script>'


def page(head: str = '', body: str = '') -> str:
    return f'<html><head>{head}</head><body><h1>Walnut buns</h1><p>Soft buns.</p>{body}</body></html>'


def found(document: str, of_steps: frozenset[str] = frozenset()) -> str | None:
    return page_photo(document, BASE, read_article(document, BASE), of_steps)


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
    places = [found(page(missing + everywhere + ''.join(reversed(tags[n:])), SHOWN)) for n in range(4)]
    assert places == [f'https://kitchen.example/{name}.jpg' for name in ('secure', 'twitter', 'src', 'data')]
    assert found(page(missing, SHOWN)) == 'https://kitchen.example/shown.jpg'
    assert found(page(missing)) is None
    first = meta('OG:Image', 'https://kitchen.example/og.jpg', 'name')  # as some pages write it
    assert found(page(everywhere + tags[0] + missing + first, SHOWN)) == 'https://kitchen.example/og.jpg'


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
    assert found(page(meta('og:image', address))) is None
    assert found(page(meta('og:image', address) + data)) == 'https://kitchen.example/data.jpg'


def test_relative_addresses_are_read_from_the_pages_own():
    assert found(page(meta('og:image', '../img/a.jpg?w=1&amp;h=2'))) == ('https://kitchen.example/img/a.jpg?w=1&h=2')
    assert found(page(ld(ARTICLE | {'image': '//cdn.example/b.jpg'}))) == 'https://cdn.example/b.jpg'


@pytest.mark.parametrize('kind', ['Article', 'BlogPosting', 'NewsArticle', 'WebPage', ['WebPage', 'FAQPage']])
@pytest.mark.parametrize('field', ['image', 'primaryImageOfPage', 'thumbnailUrl'])
def test_the_articles_data_names_it(kind, field):
    node = {'@type': kind, field: '/data.jpg'}
    assert found(page(ld(node))) == 'https://kitchen.example/data.jpg'


def test_an_image_named_by_reference_is_followed():
    photo = {'@type': 'ImageObject', '@id': f'{BASE}#primaryimage', 'contentUrl': 'https://kitchen.example/ref.jpg'}
    article = {'@type': 'Article', 'image': {'@id': f'{BASE}#primaryimage'}}
    assert found(page(ld(article, photo))) == 'https://kitchen.example/ref.jpg'
    assert found(page(ld(article))) is None  # it names nothing on the page


def test_a_full_photo_comes_before_a_thumbnail_and_an_article_inside_a_page_is_read():
    article = {'@type': 'BlogPosting', 'thumbnailUrl': '/small.jpg'}
    web_page = {'@type': 'WebPage', 'primaryImageOfPage': {'@type': 'ImageObject', 'url': '/full.jpg'}}
    assert found(page(ld(article, web_page))) == 'https://kitchen.example/full.jpg'
    assert found(page(ld({'@type': 'WebPage', 'mainEntity': article}))) == 'https://kitchen.example/small.jpg'


def test_data_of_other_things_is_not_the_pages_photo():
    logo = {'@type': 'Organization', 'logo': '/logo.jpg', 'image': '/logo.jpg'}
    author = {'@type': 'Person', 'image': '/cook.jpg'}
    news = {'@type': 'NewsArticle', 'headline': 'Buns', 'publisher': logo, 'author': author}
    assert found(page(ld(logo, author, news))) is None


def test_the_first_photo_the_article_shows_not_a_logo_an_icon_or_another_recipes():
    body = (
        '<img src="/icon.png" width="32" height="32"><img src="/logo.svg">'
        '<h2>More recipes</h2><img src="/other.jpg">'
        '<h2>My favourite buns</h2><img src="/first.jpg"><h2>How to make them</h2><img src="/step.jpg">'
    )
    document = page(body=body).replace('<body>', '<body><img src="/masthead.png">')
    assert found(document) == 'https://kitchen.example/first.jpg'


@pytest.mark.parametrize('heading', ['How to make them', 'Step 1', 'Method', 'אופן ההכנה', 'שלב 1', 'הוראות הכנה'])
def test_a_photo_in_the_method_is_not_the_dishs(heading):
    method = f'<h2>{heading}</h2><img src="/one.jpg"><p>Knead the dough.</p><h2>And then</h2><img src="/two.jpg">'
    assert found(page(body=method)) is None
    assert found(page(body=SHOWN + method)) == 'https://kitchen.example/shown.jpg'


def test_a_photo_that_shows_a_step_is_not_the_dishs():
    document = page(body=SHOWN + '<img src="/later.jpg">')
    assert found(document, frozenset({'https://kitchen.example/shown.jpg'})) is None
    # But a photo the page names as its own is, whatever else it shows.
    named = page(meta('og:image', '/shown.jpg'), SHOWN)
    assert found(named, frozenset({'https://kitchen.example/shown.jpg'})) == 'https://kitchen.example/shown.jpg'


@pytest.mark.parametrize('heading', ['מצרכים', 'המרכיבים לעוגה', 'טיפים', 'מתכונים נוספים', 'עוד מתכונים'])
def test_a_photo_in_another_section_of_a_hebrew_page_is_not_the_dishs(heading):
    assert found(page(body=f'<h2>{heading}</h2><img src="/other.jpg">')) is None


SITE_NAME = '<header><h1>Kitchen Example</h1><img src="/banner.jpg"><ul><li>All of our recipes</li></ul></header>'


def test_a_sites_name_and_banner_above_the_article_are_not_its_photo():
    assert found(page(body=SHOWN).replace('<body>', f'<body>{SITE_NAME}')) == 'https://kitchen.example/shown.jpg'
    assert found(page().replace('<body>', f'<body>{SITE_NAME}')) is None
    titled = page().replace('Walnut buns', 'How to make walnut buns')  # which is a method's heading as well
    assert found(titled.replace('<body>', f'<body>{SITE_NAME}')) is None


def test_a_main_heading_after_the_article_does_not_start_it_again():
    told = '<p>These buns are soft, and the walnut paste in the middle of them is a treat for any day.</p>'
    assert found(page(body=f'{SHOWN}{told}<h1>More</h1><img src="/other.jpg">')) == 'https://kitchen.example/shown.jpg'
    # It has shown none by then: what follows is another article's.
    assert found(page(body=f'{told}<h1>Honey cake</h1><img src="/other.jpg">')) is None


@pytest.mark.parametrize(
    'image',
    [
        '<img src="https://ads.example/pixel?id=1">',
        '<img src="https://ads.example/pixel.png" width="1" height="1">',
        '<img src="https://avatars.example/avatar/0a1b?s=96&d=mm">',
        '<img src="/cook.jpg" width="96" height="96">',
        '<div class="author-box"><img src="/cook.jpg"></div>',
    ],
)
def test_a_tracking_pixel_or_the_cooks_portrait_is_passed_over(image):
    assert found(page(body=image + SHOWN)) == 'https://kitchen.example/shown.jpg'


def test_a_photo_served_through_a_resizer_is_still_a_photo():
    body = '<img src="/_next/image?url=%2Fphotos%2Fbuns.jpg&w=1200">'
    assert found(page(body=body)) == 'https://kitchen.example/_next/image?url=%2Fphotos%2Fbuns.jpg&w=1200'


def test_empty_tags_do_not_hide_a_real_one():
    head = meta('og:image', '  ') * 30 + meta('og:image', None) * 30 + meta('og:image', '/real.jpg')
    assert found(page(head)) == 'https://kitchen.example/real.jpg'


def test_a_space_in_a_named_address_is_encoded():
    assert found(page(meta('og:image', ' /my cake.jpg '))) == 'https://kitchen.example/my%20cake.jpg'
    assert found(page(ld(ARTICLE | {'image': '/my cake.jpg'}))) == 'https://kitchen.example/my%20cake.jpg'


def test_a_photo_after_the_recipe_card_is_not_the_dish():
    body = '<div class="recipe-card"><img src="/card.jpg"></div><h2>Buns, again</h2><img src="/other.jpg">'
    assert found(page(body=body)) is None


def test_a_title_that_reads_like_another_section_keeps_the_photo():
    document = page(body=SHOWN).replace('Walnut buns', 'Why these buns need more honey')
    assert found(document) == 'https://kitchen.example/shown.jpg'


@pytest.mark.parametrize('hostile', ['<![', '<meta ' * 10, '<script type="application/ld+json">{', '', '\0'])
def test_a_broken_page_names_no_photo(hostile):
    assert found(hostile) is None


def test_a_hostile_page_costs_little():
    loop = [{'@type': 'Article', '@id': f'#{n}', 'image': [{'@id': '#0'}] * 100} for n in range(1_000)]
    document = page(meta('og:image', 'javascript:1') * 50_000 + ld(*loop), '<img src="data:x">' * 20_000)
    with cpu_time_under(10):
        assert found(document) is None
