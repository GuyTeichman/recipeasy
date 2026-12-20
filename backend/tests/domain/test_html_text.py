"""HTML as plain text (#41): a field's markup removed, and a page's readable text. Every page here is invented."""

import pytest

from recipeasy.domain.html_text import page_heading, page_text, strip_html


@pytest.mark.parametrize(
    ('fragment', 'expected'),
    [
        ('Plain text, no markup', 'Plain text, no markup'),
        ('A <b>moist</b> loaf &amp; a <i>crisp</i> top', 'A moist loaf & a crisp top'),
        ('Fish &amp;amp; chips &amp;#39;n&amp;#39; peas', "Fish & chips 'n' peas"),  # escaped twice by the page
        ('<p>Cream the butter.</p><p>Add the eggs.</p>', 'Cream the butter.\nAdd the eggs.'),
        ('One<br>two<br/>three', 'One\ntwo\nthree'),
        ('<ol><li>Mix</li>\n  <li>Bake   at 180&deg;C</li></ol>', 'Mix\nBake at 180°C'),
        ('Stir<script>alert("hi")</script> well<style>p{color:red}</style>', 'Stir well'),
        ('Sift <template><b>hidden</b></template>the flour', 'Sift the flour'),
        # Markup the page escaped (common in JSON-LD) is markup all the same, and goes.
        ('Heat to &lt;b&gt;200&lt;/b&gt;', 'Heat to 200'),
        ('&lt;p&gt;Hello &lt;b&gt;world&lt;/b&gt;&lt;/p&gt;', 'Hello world'),
        ('&amp;lt;script&amp;gt;alert(1)&amp;lt;/script&amp;gt;Hi', 'Hi'),  # escaped twice
        ('1 < 2 and 3 > 2', '1 < 2 and 3 > 2'),
        ('   \n\t ', ''),
    ],
)
def test_a_fields_markup_and_entities_are_removed(fragment, expected):
    assert strip_html(fragment) == expected


def test_an_unclosed_skipped_element_skips_the_rest_but_never_raises():
    assert strip_html('Mix <script>never closed, <b>not shown') == 'Mix'


def test_a_pages_readable_text_is_its_title_and_body_without_code():
    page = (
        '<!doctype html><html><head><title>Invented scones</title><style>body{margin:0}</style>'
        '<meta charset="utf-8"><script>var tracking = 1;</script></head>'
        '<body><nav><a href="/">Home</a></nav><h1>Scones</h1><p>Rub the butter into the flour.</p>'
        '<noscript>Turn on JavaScript</noscript><svg><text>logo</text></svg>'
        '<ul><li>200 g flour</li><li>50 g butter</li></ul></body></html>'
    )
    assert page_text(page) == 'Invented scones\nHome\nScones\nRub the butter into the flour.\n200 g flour\n50 g butter'


def test_deeply_nested_markup_is_read_without_exhausting_anything():
    depth = 100_000
    assert page_text('<div>' * depth + 'deep text' + '</div>' * depth) == 'deep text'
    assert strip_html('<template>' * depth + 'gone') == ''


# An archived copy of a page (web.archive.org) carries the archive's toolbar between two comments; invented here
# in the toolbar's shape, around an invented page.
ARCHIVED = (
    '<html><head><title>Invented fudge</title></head><body>'
    '<!-- BEGIN WAYBACK TOOLBAR INSERT -->\n<script>__wm.rw(0);</script>'
    '<div id="wm-ipp-base" lang="en"><div id="wm-ipp"><h1>The Wayback Machine</h1><table><tr>'
    '<td>2 captures</td><td>12 Jan 2019 - 3 Mar 2020</td><td>JAN</td><td>FEB</td></tr></table></div></div>'
    '<div id="wm-ipp-print">The Wayback Machine - https://web.archive.org/web/2019/https://example.com/</div>'
    '\n<!-- END WAYBACK TOOLBAR INSERT -->'
    '<h1>Fudge</h1><p>Sugar 1/2c (100g)</p></body></html>'
)


def test_an_archive_toolbar_is_not_read_as_page_text():
    assert page_text(ARCHIVED) == 'Invented fudge\nFudge\nSugar 1/2c (100g)'


def test_an_archive_toolbar_heading_is_not_the_pages():
    assert page_heading(ARCHIVED) == 'Fudge'


def test_an_unclosed_toolbar_comment_hides_only_what_follows_it():
    assert page_text('<p>Salt 1 tsp</p><!-- BEGIN WAYBACK TOOLBAR INSERT --><p>toolbar</p>') == 'Salt 1 tsp'
