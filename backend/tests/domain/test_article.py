"""Reading a recipe page's article (#310, #311): its introduction, and its step photos. Every page here is invented."""

import time

import pytest

from recipeasy.domain.article import MAX_PHOTOS, MAX_PHOTOS_PER_STEP, ArticlePhoto, match_step_photos, read_article

BASE = 'https://kitchen.example/buns/'
STEPS = [
    'Warm the milk with the honey, then sprinkle over the yeast and leave until foamy.',
    'Add the flour and salt and knead to a smooth, elastic dough. Cover and leave to rise for 1 hour.',
    'Roll the dough into a rectangle and spread with the walnut paste.',
    'Slice into twelve pieces, arrange in a buttered tin and bake for 25 minutes until golden.',
]
# The article's own words for the same four steps.
TOLD = [
    'Start by warming your milk and honey together. Sprinkle the yeast on top and wait for it to turn foamy.',
    'Tip in the flour with the salt, and knead until you have a smooth dough. Cover it and let it rise.',
    'On a floured counter, roll out the dough to a big rectangle, then spread the walnut paste right to the edges.',
    'Slice the log into pieces, tuck them into a buttered tin and bake until the tops are golden.',
]


def img(name: str, extra: str = '') -> str:
    return f'<figure><img src="/photos/{name}.jpg" width="800" height="600" alt="{name}" {extra}></figure>'


def page(body: str, *, before: str = '') -> str:
    return (
        '<html><head><title>Walnut buns</title></head><body class="has-sidebar comments-open">'
        '<nav><img src="/logo.png" width="400" height="300"></nav>'
        f'<h1>Walnut buns</h1>{before}{img("dish")}<h2>Why you will love them</h2>'
        f'<p>These buns are soft, and the walnut paste is a treat.</p>{img("dish-again")}'
        f'<h2>Ingredients you need</h2>{img("ingredients")}<p>Milk, honey, yeast, flour, salt and walnut paste.</p>'
        f'<h2>How to make walnut buns</h2>{body}'
        f'<h2>Tips for success</h2>{img("tip")}<p>Knead the flour and salt dough until smooth, and let it rise.</p>'
        '<div class="wprm-recipe-container"><img src="/photos/card.jpg" width="500" height="500">'
        f'<ol>{"".join(f"<li>{step}</li>" for step in STEPS)}</ol></div>'
        f'<div class="related-posts"><h3>More buns</h3>{img("other")}<p>{TOLD[2]}</p></div>'
        f'<div id="comments"><div class="comment"><p>{TOLD[1]}</p>{img("reader")}</div></div>'
        f'<footer>{img("footer")}<p>{TOLD[3]}</p></footer></body></html>'
    )


def matched(document: str, steps: list[str] = STEPS) -> list[list[str]]:
    """The file names of the photos offered for each step, their addresses checked to be this site's."""
    offered = match_step_photos(read_article(document, BASE), steps)
    assert len(offered) == len(steps)
    prefix = 'https://kitchen.example/photos/'
    assert all(photo.url.startswith(prefix) for photos in offered for photo in photos)
    return [[photo.url.removeprefix(prefix).removesuffix('.jpg') for photo in photos] for photos in offered]


ONE_EACH = [['one'], ['two'], ['three'], ['four']]
NAMES = ['one', 'two', 'three', 'four']


def test_photos_before_their_paragraphs():
    body = ''.join(f'<div>{img(name)}<p>{text}</p></div>' for name, text in zip(NAMES, TOLD, strict=True))
    assert matched(page(body)) == ONE_EACH
    # An opening paragraph makes the run alternate like the other layout; the page's texts still settle it.
    assert matched(page(f'<p>Have everything at room temperature first.</p>{body}')) == ONE_EACH


def test_photos_after_their_paragraphs():
    body = ''.join(f'<p>{text}</p>{img(name)}<p></p>' for name, text in zip(NAMES, TOLD, strict=True))
    assert matched(page(body)) == ONE_EACH


@pytest.mark.parametrize('photo_first', [True, False])
def test_numbered_headings_with_a_photo_and_a_paragraph(photo_first):
    body = ''
    for number, (name, text) in enumerate(zip(NAMES, TOLD, strict=True), 1):
        parts = [img(name), f'<p>{text}</p>']
        body += f'<h3>Step {number}</h3>' + ''.join(parts if photo_first else reversed(parts))
    assert matched(page(body)) == ONE_EACH


def test_a_numbered_heading_can_say_what_to_do():
    body = ''.join(
        f'<h3>{n}. {text}</h3>{img(name)}' for n, (name, text) in enumerate(zip(NAMES, TOLD, strict=True), 1)
    )
    assert matched(page(body)) == ONE_EACH


@pytest.mark.parametrize('closed', ['</li>', ''])  # html leaves </li> out
def test_list_items_holding_text_and_photo(closed):
    body = ''.join(f'<li>{text}{img(name)}{closed}' for name, text in zip(NAMES, TOLD, strict=True))
    assert matched(page(f'<ol>{body}</ol>')) == ONE_EACH


def test_captions_say_what_a_gallery_shows():
    body = ''.join(
        f'<figure><img src="/photos/{name}.jpg"><figcaption>{text}</figcaption></figure>'
        for name, text in zip(NAMES, TOLD, strict=True)
    )
    assert matched(page(f'<div class="gallery">{body}</div><p>Now dust the buns with sugar.</p>')) == ONE_EACH


def test_several_photos_and_a_gallery_row_for_one_step():
    body = (
        f'<p>{TOLD[0]}</p>{img("one")}<p>{TOLD[1]}</p>{img("two")}{img("two-more")}'
        f'<p>{TOLD[2]}</p><figure class="gallery">{img("three")}{img("three-more")}</figure>'
        f'<p>{TOLD[3]}</p>{img("four")}'
    )
    assert matched(page(body)) == [['one'], ['two', 'two-more'], ['three', 'three-more'], ['four']]


def test_a_paragraph_covering_two_steps_goes_to_one_of_them():
    body = f'{img("one")}<p>{TOLD[0]}</p>{img("both")}<p>{TOLD[1]} {TOLD[2]}</p>{img("four")}<p>{TOLD[3]}</p>'
    offered = matched(page(body))
    assert offered[0] == ['one'] and offered[3] == ['four']
    assert sorted(offered[1] + offered[2]) == ['both']


def test_a_step_split_over_two_paragraphs_gets_both_photos():
    body = (
        f'<p>{TOLD[0]}</p>{img("one")}<p>Tip in the flour and the salt.</p>{img("two")}'
        f'<p>Knead to a smooth dough, then cover it.</p>{img("two-more")}<p>{TOLD[2]}</p>{img("three")}'
    )
    assert matched(page(body)) == [['one'], ['two', 'two-more'], ['three'], []]


def test_a_tip_beside_a_photo_is_not_its_text():
    body = ''.join(
        f'<p>{text}</p><p>Pro tip: bake a second tin and freeze it.</p>{img(name)}'
        for name, text in zip(NAMES, TOLD, strict=True)
    )
    assert matched(page(body)) == ONE_EACH


def test_a_photo_whose_text_matches_no_step_is_not_offered():
    chat = 'My grandmother sold these at the harbour market every Sunday.'
    body = f'<p>{TOLD[0]}</p>{img("one")}<p>{chat}</p>{img("harbour")}<p>{TOLD[1]}</p>{img("two")}'
    assert matched(page(body)) == [['one'], ['two'], [], []]


def test_order_settles_steps_that_read_alike():
    steps = [
        'Brush the pastry with butter and fold it.',
        'Chill for an hour.',
        'Brush the pastry with butter and bake.',
    ]
    told = ['Brush the pastry with butter.', 'Let it chill for a full hour.', 'Brush the pastry with butter again.']
    body = ''.join(f'<p>{text}</p>{img(name)}' for name, text in zip(NAMES, told, strict=False))
    assert matched(page(body), steps) == [['one'], ['two'], ['three']]


def test_step_photos_below_the_recipe_card():
    run = ''.join(f'<p>{text}</p>{img(name)}' for name, text in zip(NAMES, TOLD, strict=True))
    card = '<div class="wprm-recipe-container"><h2>Walnut buns</h2><p>Serves 12.</p></div>'
    below = f'<h1>Walnut buns</h1><p>Jump down for photos.</p>{card}'
    assert matched(f'{below}<h2>How to make them, step by step</h2><h3>The dough</h3>{run}') == ONE_EACH
    assert matched(f'{below}{run}<h2>More buns</h2>{run}') == [[], [], [], []]  # not said to be the method


def test_the_alt_text_chooses_between_steps_one_paragraph_covers():
    body = (
        f'<p>{TOLD[0]}</p>{img("one")}<p>{TOLD[1]} {TOLD[2]}</p>'
        '<img src="/photos/two.jpg" alt="Hands knead the smooth dough">'
        '<img src="/photos/three.jpg" alt="A rectangle spread with walnut paste">'
    )
    assert matched(page(body)) == [['one'], ['two'], ['three'], []]


def test_the_alt_text_chooses_the_side_when_a_photo_has_a_step_on_both():
    """A photo before every two paragraphs: each is followed by its own step and preceded by another's."""
    alts = ['Milk, honey and foamy yeast', 'Walnut paste spread on a rectangle']
    body = (
        f'<img src="/photos/one.jpg" alt="{alts[0]}"><p>{TOLD[0]}</p><p>{TOLD[1]}</p>'
        f'<img src="/photos/three.jpg" alt="{alts[1]}"><p>{TOLD[2]}</p><p>{TOLD[3]}</p>{img("served")}'
    )
    assert matched(page(body)) == [['one'], [], ['three'], []]


def test_an_article_without_step_photos_offers_nothing():
    assert matched(page('<p>Scroll down for the method.</p>')) == [[], [], [], []]
    assert matched(page(f'<p>{TOLD[0]}</p>{img("alone")}')) == [[], [], [], []]  # one photo is no run
    assert matched('') == [[], [], [], []]
    assert match_step_photos(read_article(page('<p>Hello</p>'), BASE), []) == []


@pytest.mark.parametrize(
    'image',
    [
        '<img src="data:image/gif;base64,R0lGOD" data-src="/photos/{}.jpg">',
        '<img src="data:image/svg+xml,%3Csvg%3E" data-lazy-src="/photos/{}.jpg">',
        '<img src="/spacer.gif" data-srcset="/photos/small.jpg 300w, /photos/{}.jpg 1200w, /photos/mid.jpg 600w">',
        '<img srcset="/photos/{}.jpg 2x, /photos/small.jpg 1x">',
        '<img class="lazy"><noscript><img src="/photos/{}.jpg"></noscript>',
        '<img data-src="/photos/{0}.jpg"><noscript><img src="/photos/{0}.jpg?fit=700"></noscript>',
        '<img src="//kitchen.example/photos/{}.jpg">',
        '<img src="../photos/{}.jpg"/>',
    ],
)
def test_lazy_loaded_and_relative_images(image):
    body = ''.join(f'<p>{text}</p>{image.format(name)}' for name, text in zip(NAMES, TOLD, strict=True))
    assert matched(page(body)) == ONE_EACH


@pytest.mark.parametrize(
    'image',
    [
        '<img src="/photos/icon.jpg" width="40" height="40">',
        '<img src="/photos/icon-150x150.jpg">',
        '<img src="/photos/icon.svg">',
        '<img src="javascript:alert(1)">',
        '<img src="file:///etc/passwd">',
        '<img src="http://[broken/one.jpg">',
        '<img src="data:image/png;base64,AAAA">',
        '<img>',
    ],
)
def test_icons_and_other_schemes_are_no_photos(image):
    assert read_article(f'<h1>Buns</h1><p>Mix it well.</p>{image}', BASE).photos == []


def test_a_photo_shown_twice_is_read_once_with_its_alt_text_and_the_text_beside_it():
    document = (
        '<h1>Buns</h1><p>Stir &amp; rest.</p><img src="a.jpg" alt=" A  bowl "><p>Bake.</p>'
        '<img src="a.jpg#top"><p>Eat.</p>'
    )
    assert read_article(document, BASE).photos == [
        ArticlePhoto(url=f'{BASE}a.jpg', alt='A bowl', before='Stir & rest.', after='Bake.')
    ]


def test_limits_on_photos():
    many = ''.join(
        f'<p>{TOLD[0]}</p>' + ''.join(img(f'a{n}') for n in range(9)) + f'<p>{TOLD[1]}</p>{img("b")}' for _ in 'x'
    )
    offered = matched(page(many))
    assert offered[0] == [f'a{n}' for n in range(MAX_PHOTOS_PER_STEP)] and offered[1] == ['b']

    nouns = ['apple', 'butter', 'carrot', 'dill', 'egg', 'fennel', 'garlic', 'honey', 'ice', 'jam']
    steps = [f'Chop {noun} beside {noun}wood, then fry {noun}stone.' for noun in nouns]
    run = ''.join(f'<p>{step}</p>' + ''.join(img(f'{i}-{n}') for n in range(6)) for i, step in enumerate(steps))
    assert sum(map(len, matched(page(run), steps))) == MAX_PHOTOS == 40


# ---- the introduction ----

INTRO = 'These walnut buns are what I bake when the first cold morning comes, and the whole street can smell them.'


def test_the_introduction_leaves_out_the_furniture_around_it():
    before = (
        '<p class="entry-author">By Ada Baker</p><p>Published March 3, 2024</p>'
        '<p>Updated: May 5, 2025, by Ada Baker</p>'
        '<p>4.9 from 120 votes</p><p><a href="#card">Jump to Recipe</a></p>'
        '<p>This post may contain affiliate links. Please read my disclosure policy.</p>'
        f'<p>{INTRO}</p><div class="share-buttons"><p>Share this with everybody you know, wherever they are!</p></div>'
        '<p>Subscribe to my newsletter and get a new recipe in your inbox every single week.</p>'
        '<p>They keep for <em>three</em> days in a tin.</p><p>Here is what you need to know:</p>'
        '<noscript><p>Please turn on JavaScript to see the rest of this page.</p></noscript>'
    )
    assert read_article(page('', before=before), BASE).introduction == f'{INTRO}\n\nThey keep for three days in a tin.'


@pytest.mark.parametrize(
    'document',
    [
        '',
        f'<p>{INTRO}</p>',  # no main heading
        f'<h1>Buns</h1><h2>Method</h2><p>{INTRO}</p>',
        f'<h1>Buns</h1><div class="tasty-recipes"><p>{INTRO}</p></div><p>{INTRO}</p>',
        '<h1>Buns</h1><p>By Ada</p><p>So good!</p><h2>Method</h2>',
        f'<h1>Buns</h1><p>Ingredients:</p><p>{INTRO}</p>',
    ],
)
def test_no_introduction_when_nothing_convincing(document):
    assert read_article(document, BASE).introduction is None


def test_a_site_name_in_a_first_main_heading_does_not_start_the_introduction():
    blog = '<h1>Ada Bakes</h1><p>A blog about bread, buns and everything else that rises slowly.</p>'
    document = f'{blog}<h1>Buns</h1><p>{INTRO}</p>'
    assert read_article(document, BASE).introduction == INTRO


# ---- hostile pages ----


@pytest.mark.parametrize(
    'document',
    [
        '<div class="comments">' * 200_000,
        '<li>' * 200_000 + '<img src="/a.jpg">',
        '<p>word</p><img src="/a.jpg">' * 100_000,
        ''.join(f'<p>flour milk dough {n}</p><img src="/{n}.jpg">' for n in range(50_000)),
        '<h1>Buns</h1><p>' + 'word ' * 1_000_000,
        '<h1>' + '<b>x</b>' * 300_000,
        '<![' * 10_000,
        '<img srcset="' + 'a 1w,' * 200_000 + '">',
        '<div class="' + 'x ' * 500_000 + '">',
    ],
)
def test_hostile_pages_are_read_in_bounded_time(document):
    started = time.monotonic()
    match_step_photos(read_article(document, BASE), STEPS * 50)
    assert time.monotonic() - started < 15
