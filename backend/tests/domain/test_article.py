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
    assert matched(f'{below}<h2>Buns with cinnamon</h2>{run}') == [[], [], [], []]  # not said to be the method


def test_the_alt_text_chooses_between_steps_one_paragraph_covers():
    body = (
        f'<p>{TOLD[0]}</p>{img("one")}<p>{TOLD[1]} {TOLD[2]}</p>'
        '<img src="/photos/two.jpg" alt="Hands knead the smooth dough">'
        '<img src="/photos/three.jpg" alt="A rectangle spread with walnut paste">'
        f'<p>{TOLD[3]}</p>{img("four")}'
    )
    assert matched(page(body)) == ONE_EACH


def test_the_alt_text_chooses_the_side_when_a_photo_has_a_step_on_both():
    """A photo before every two paragraphs: each is followed by its own step and preceded by another's."""
    alts = ['Milk, honey and foamy yeast', 'Walnut paste spread on a rectangle']
    body = (
        f'<img src="/photos/one.jpg" alt="{alts[0]}"><p>{TOLD[0]}</p><p>{TOLD[1]}</p>'
        f'<img src="/photos/three.jpg" alt="{alts[1]}"><p>{TOLD[2]}</p><p>{TOLD[3]}</p>{img("served")}'
    )
    assert matched(page(body)) == [['one'], [], ['three'], []]


HOW = '<h1>Walnut buns</h1><h2>How to make walnut buns</h2>'
PHOTO_FIRST = ''.join(f'{img(name)}<p>{text}</p>' for name, text in zip(NAMES, TOLD, strict=True))
TEXT_FIRST = ''.join(f'<p>{text}</p>{img(name)}' for name, text in zip(NAMES, TOLD, strict=True))
NOTHING = [[], [], [], []]


@pytest.mark.parametrize(
    'body',
    [
        f'{PHOTO_FIRST}{img("served")}',  # photo first, or text first after a photo of the dish? either is possible
        f'{PHOTO_FIRST}{img("served")}{img("served-again")}',
        f'{img("dish")}{TEXT_FIRST}',
        f'<p>{TOLD[0]}</p>{PHOTO_FIRST.partition("</p>")[2]}',  # the first step has no photo, or the last has none
        # An alt text that names only the dish says nothing about the side.
        f'{PHOTO_FIRST}{img("served")}'.replace('alt="', 'alt="Walnut buns, '),
    ],
)
def test_nothing_is_offered_when_either_side_could_be_the_photos_text(body):
    assert matched(HOW + body) == NOTHING


@pytest.mark.parametrize(
    'beside',
    [
        '<div>{photo}<p>{text}</p></div>',
        '<div><div class="picture">{photo}</div><div><p>{text}</p></div></div>',
        '<table><tr><td>{photo}</td><td>{text}</td></tr></table>',
        '<div class="ad"></div><div>{photo}<p>{text}</p></div>',
    ],
)
@pytest.mark.parametrize('end', ['', '<p>Enjoy them warm!</p>'])
def test_a_shared_container_says_which_text_is_the_photos(beside, end):
    run = ''.join(beside.format(photo=img(name), text=text) for name, text in zip(NAMES, TOLD, strict=True))
    assert matched(f'{HOW}{run}{img("served")}{end}') == ONE_EACH


def test_a_shared_container_with_the_text_first():
    run = ''.join(f'<div><p>{text}</p>{img(name)}</div>' for name, text in zip(NAMES, TOLD, strict=True))
    assert matched(f'{HOW}{img("dish")}{run}') == ONE_EACH


def test_alt_texts_settle_the_side_when_the_run_does_not():
    alts = ['Foamy yeast in milk', 'A smooth dough', 'Rectangle with walnut paste', 'Slices in a tin']
    run = ''.join(
        f'<img src="/photos/{name}.jpg" alt="{alt}"><p>{text}</p>'
        for name, alt, text in zip(NAMES, alts, TOLD, strict=True)
    )
    assert matched(f'{HOW}{run}{img("served")}') == ONE_EACH


def test_a_photo_that_matches_nothing_does_not_hide_the_side():
    sauce = f'<p>Meanwhile, whisk the glaze.</p>{img("glaze")}'
    assert matched(HOW + TEXT_FIRST.replace(img('two'), img('two') + sauce)) == ONE_EACH


def test_the_finished_dish_at_the_open_end_of_a_run_is_not_offered():
    assert matched(f'{HOW}{TEXT_FIRST}{img("served")}') == ONE_EACH
    assert matched(f'{HOW}{img("dish")}{PHOTO_FIRST}') == ONE_EACH


def test_photos_side_by_side_above_several_paragraphs_are_not_offered():
    """Which photo goes with which paragraph is not said."""
    row = f'{img("one")}{img("two")}<p>{TOLD[0]}</p><p>{TOLD[1]}</p>{img("three")}{img("four")}<p>{TOLD[2]}</p>'
    assert matched(f'{HOW}{row}<p>{TOLD[3]}</p>') == NOTHING
    below = f'<p>{TOLD[0]}</p><p>{TOLD[1]}</p>{img("one")}{img("two")}<p>{TOLD[2]}</p>{img("three")}'
    first, second, third = read_article(f'{HOW}{below}', BASE).photos
    assert (first.before, second.before, third.before) == (None, None, TOLD[2])


@pytest.mark.parametrize(
    'heading',
    ['What you need', 'What goes into them', 'Key players', 'Shopping list', 'Before you start', 'Make ahead'],
)
def test_photos_in_sections_that_show_no_step_are_not_offered(heading):
    other = f'<h2>{heading}</h2>{img("milk")}<p>{TOLD[0]}</p>'
    assert matched(f'<h1>Buns</h1>{other}<h2>How to make them</h2>{PHOTO_FIRST}') == ONE_EACH
    # Without a heading for the method, the names of the other sections have to do.
    assert matched(f'<h1>Buns</h1>{other}<h2>Let us bake</h2>{PHOTO_FIRST}') == ONE_EACH


@pytest.mark.parametrize('title', ['Walnut buns', 'How to make walnut buns'])
def test_a_photo_before_the_method_section_is_not_offered(title):
    dish = f'<h1>{title}</h1><p>Milk, honey and yeast, warm and foamy: buns!</p>{img("dish")}'
    assert matched(f'{dish}<h2>How to make them</h2>{TEXT_FIRST}') == ONE_EACH


def test_subsections_of_a_section_left_out_are_left_out_too():
    tips = f'<h2>Tips</h2><h3>The dough</h3><p>{TOLD[3]}</p>{img("tip")}'
    assert len(read_article(f'{HOW}{TEXT_FIRST}{tips}', BASE).photos) == 4


def test_furniture_ends_with_its_own_element():
    share = f'<div class="share-buttons"><div><div>Share</div></div><p>{TOLD[2]}</p>{img("share")}</div><svg/>'
    assert matched(HOW + TEXT_FIRST.replace(img('one'), img('one') + share)) == ONE_EACH


@pytest.mark.parametrize('wrapper', ['<form>{}</form>', '<div class="container sidebar-right">{}</div>'])
def test_a_wrapper_around_the_page_is_not_furniture(wrapper):
    article = read_article(wrapper.format(f'<h1>Buns</h1><p>{INTRO}</p><h2>Method</h2>{TEXT_FIRST}'), BASE)
    assert article.introduction == INTRO
    assert len(article.photos) == 4


def test_a_forms_photos_and_text_are_not_the_articles():
    form = f'<form><p>{TOLD[1]}</p>{img("sign-up")}</form>'
    assert matched(HOW + TEXT_FIRST.replace(img('one'), img('one') + form)) == ONE_EACH


def test_a_chatty_paragraph_still_matches_its_step():
    """Three words of eight are the step's: words no step has count less."""
    steps = [
        'Knead flour, salt, water, oil, malt, rye, bran and seeds.',
        'Bake loaves, turn, tap, cool, slice, wrap, freeze.',
    ]
    told = [
        'Knead flour and salt, singing loudly, windows open, radio on.',
        'Bake, turn and cool, humming softly past midnight, happy.',
    ]
    body = ''.join(f'<p>{text}</p>{img(name)}' for name, text in zip(NAMES, told, strict=False))
    assert matched(HOW + body, steps) == [['one'], ['two']]


def test_a_photo_out_of_order_is_not_pushed_to_a_worse_step():
    steps = [
        'Warm milk, honey and yeast.',
        'Knead flour and salt.',
        'Brush with warm milk and honey, then bake until golden.',
    ]
    told = ['Knead the flour and salt.', 'Warm milk, honey and yeast.', 'Bake until golden, then brush with milk.']
    body = ''.join(f'<li>{text}{img(name)}</li>' for name, text in zip(NAMES, told, strict=False))
    assert matched(HOW + body, steps) == [[], ['one'], ['three']]


def test_a_few_shared_words_are_no_clear_match():
    """One shared word, or two in a long text that says something else, are not enough."""
    steps = ['Whisk eggs.', 'Fold flour gently through batter using large metal spoon without knocking air bubbles.']
    one_word = f'<p>Whisk together sugar.</p>{img("one")}<p>Sift flour twice.</p>{img("two")}'
    assert matched(HOW + one_word, steps) == [[], []]
    told = 'Flour bubbles nicely whenever grandmother visits during winter holidays bringing marmalade sandwiches.'
    assert matched(f'{HOW}<p>Whisk eggs.</p>{img("one")}<p>{told}</p>{img("two")}', steps) == [[], []]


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
        '<img src="/spinner.gif">',
        '<img src="https://ada:secret@kitchen.example/a.jpg">',
        '<img src="http://:80/a.jpg">',
        '<img src="https://kitchen.example:99999/a.jpg">',
        '<img src="/a b.jpg">',
        '<img src="/a\u202eb.jpg">',
        f'<img src="/{"a" * 2_050}.jpg">',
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
    several = ''.join(img(f'a{n}') for n in range(9))
    many = f'<p>{TOLD[0]}</p>{several}<p>{TOLD[1]}</p>{img("b")}'
    offered = matched(page(many))
    assert offered[0] == [f'a{n}' for n in range(MAX_PHOTOS_PER_STEP)] and offered[1] == ['b']

    nouns = ['apple', 'butter', 'carrot', 'dill', 'egg', 'fennel', 'garlic', 'honey', 'ice', 'jam']
    steps = [f'Chop {noun} beside {noun}wood, then fry {noun}stone.' for noun in nouns]
    run = ''.join(f'<p>{step}</p>' + ''.join(img(f'{i}-{n}') for n in range(6)) for i, step in enumerate(steps))
    assert sum(map(len, matched(page(run), steps))) == MAX_PHOTOS == 40


def test_limits_on_what_is_read():
    photos = ''.join(f'<img src="/{n}.jpg">' for n in range(400))
    assert len(read_article(f'<h1>Buns</h1>{photos}', BASE).photos) == 300
    paragraphs = '<p>word</p>' * 6_000
    assert read_article(f'<h1>Buns</h1>{paragraphs}{img("late")}', BASE).photos == []
    (photo,) = read_article(f'<h1>Buns</h1><p>{"word " * 5_000}</p>{img("one")}', BASE).photos
    assert len(photo.before or '') <= 2_000


def test_a_short_caption_is_a_credit():
    figure = '<figure><img src="/a.jpg"><figcaption>Photo: Ada</figcaption></figure>'
    (photo,) = read_article(f'<h1>Buns</h1><p>Stir it all.</p>{figure}', BASE).photos
    assert photo.before == 'Stir it all.'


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


@pytest.mark.parametrize(
    'line',
    [
        'By Ada Baker, R.D.',
        'Written by Ada Baker. Reviewed by Jo Miller, who bakes for a living and reads every one of these pages.',
        'As an Amazon Associate I earn from qualifying purchases.',
        'Advertisement. Continue reading below.',
        'Scroll down for the full recipe card!',
        'Share this with your friends!',
    ],
)
def test_a_notice_is_not_part_of_the_introduction(line):
    assert read_article(f'<h1>Buns</h1><p>{line}</p><p>{INTRO}</p>', BASE).introduction == INTRO


@pytest.mark.parametrize(
    'line',
    [
        'I bake these buns every winter and love to share it with the whole street when it is cold.',
        'If your dough springs back, pin it down with a rolling pin for a minute and then carry on.',
    ],
)
def test_ordinary_sentences_are_kept(line):
    assert read_article(f'<h1>Buns</h1><p>{line}</p>', BASE).introduction == line


@pytest.mark.parametrize(
    'before',
    [
        '<h1>Ada Bakes</h1><h2>Bread and more</h2><h1>Buns</h1>',
        '<h1>Ada Bakes</h1><h2>Bread</h2><p>So good.</p><h2>Menu</h2><h1>Buns</h1>',
        '<h1>Buns</h1><h2>Soft and sticky</h2>',
        '<h1>How to make buns, step by step</h1>',
        '<h1>Buns</h1><div class="recipe-card-jump"><a>Jump</a></div>',
        '<h1>Buns</h1><div class="tasty-recipes-quick-links"><a>Jump</a></div>',
    ],
)
def test_what_may_stand_before_the_introduction(before):
    document = f'{before}<p>{INTRO}</p><h2>The dough</h2>{TEXT_FIRST}'
    assert read_article(document, BASE).introduction == INTRO
    assert matched(document) == ONE_EACH


def test_the_introduction_is_cleaned_as_other_imported_text():
    said = f'<p>&amp;lt;b&amp;gt;Salt&amp;lt;/b&amp;gt; &amp;amp; honey\u202e \x07{INTRO}</p>'
    assert read_article(f'<h1>Buns</h1>{said}', BASE).introduction == f'Salt & honey {INTRO}'


def test_a_long_introduction_is_cut_at_a_paragraph():
    document = f'<h1>Buns</h1>{f"<p>{INTRO}</p>" * 100}'
    introduction = read_article(document, BASE).introduction or ''
    assert introduction.endswith(INTRO)
    assert 2_800 < len(introduction) <= 3_000


def test_a_site_name_in_a_first_main_heading_does_not_start_the_introduction():
    blog = '<h1>Ada Bakes</h1><p>A blog about bread, buns and everything else that rises slowly.</p>'
    document = f'{blog}<h1>Buns</h1><p>{INTRO}</p>'
    assert read_article(document, BASE).introduction == INTRO


# ---- hostile pages ----


@pytest.mark.parametrize(
    'document',
    [
        '<div class="comments">' * 200_000,
        '<h1>Buns</h1>' + ('<p>' + '!' * 1_990 + 'a</p>') * 2_600,  # 5 MB of paragraphs that end no sentence
        '<h1>Buns</h1>' + ('<p>' + '&lt;![' * 330 + '</p>') * 1_000,
        '<li>' * 200_000 + '<img src="/a.jpg">',
        '<p>word</p><img src="/a.jpg">' * 100_000,
        ''.join(f'<p>flour milk dough {n}</p><img src="/{n}.jpg">' for n in range(50_000)),
        '<h1>Buns</h1><p>' + 'word ' * 1_000_000,
        '<h1>' + '<b>x</b>' * 300_000,
        '<![' * 10_000,
        '<img srcset="' + 'a 1w,' * 200_000 + '">',
        '<h1>Buns</h1><div class="' + 'x ' * 2_500_000 + '">',
    ],
)
def test_hostile_pages_are_read_in_bounded_time(document):
    started = time.monotonic()
    match_step_photos(read_article(document, BASE), STEPS * 50)
    assert time.monotonic() - started < 15
