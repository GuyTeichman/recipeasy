"""What the batch import (#45) reads its items from: a folder, a Chrome bookmarks folder, a list of URLs.

Every file, bookmark and URL here is invented, and built by the test itself.
"""

import json

import pytest

from recipeasy import batch_import
from recipeasy.batch_import import BookmarksError, Item


def bookmark(name, url):
    return {'type': 'url', 'name': name, 'url': url}


def folder(name, *children):
    return {'type': 'folder', 'name': name, 'children': list(children)}


# Chrome's file, cut down to what it is read for: three roots, each a folder of folders and URLs.
BOOKMARKS = {
    'checksum': 'invented',
    'version': 1,
    'roots': {
        'bookmark_bar': folder(
            'Bookmarks bar',
            bookmark('News', 'https://news.example/'),
            folder(
                'Recipes',
                bookmark('Lemon drizzle', 'https://cakes.example/lemon-drizzle'),
                folder(
                    'Bread',
                    bookmark('Rye', 'https://bread.example/rye'),
                    bookmark('Rye again', 'https://cakes.example/lemon-drizzle'),  # also bookmarked above
                ),
                bookmark('A script', 'javascript:alert(1)'),
                bookmark('A local file', 'file:///C:/cards/card.pdf'),
                bookmark('Plain http', 'http://old.example/scones'),
            ),
        ),
        'other': folder('Other bookmarks', folder('Recipes', bookmark('Flapjack', 'https://bars.example/flapjack'))),
        'synced': folder('Mobile bookmarks'),
    },
}


# ---- a folder ----


def test_a_folder_gives_its_pdfs_and_photos_at_any_depth_and_skips_the_rest(tmp_path):
    (tmp_path / 'cakes' / 'old').mkdir(parents=True)
    for name in ('a.pdf', 'cakes/b.JPG', 'cakes/c.jpeg', 'cakes/old/d.png', 'e.webp'):
        (tmp_path / name).write_bytes(b'invented')
    for name in ('notes.txt', 'cakes/page.html', 'cakes/old/thumbs.db'):
        (tmp_path / name).write_bytes(b'invented')
    (tmp_path / 'cakes' / 'phone.HEIC').write_bytes(b'invented')

    gathered = batch_import.folder_items(tmp_path)

    # A folder's own files first, then each subfolder's, by name.
    assert gathered.items == [
        Item('file', str(tmp_path / 'a.pdf')),
        Item('file', str(tmp_path / 'e.webp')),
        Item('file', str(tmp_path / 'cakes' / 'b.JPG')),
        Item('file', str(tmp_path / 'cakes' / 'c.jpeg')),
        Item('file', str(tmp_path / 'cakes' / 'old' / 'd.png')),
    ]
    # HEIC is named, since the cook may expect phone photos to come in; other files are only counted.
    assert gathered.skipped == [
        (str(tmp_path / 'cakes' / 'phone.HEIC'), 'HEIC photos are not supported: save it as JPEG first'),
    ]
    assert gathered.ignored == 3


def test_a_missing_folder_is_refused(tmp_path):
    with pytest.raises(batch_import.GatherError, match='not a folder'):
        batch_import.folder_items(tmp_path / 'nowhere')


# ---- Chrome bookmarks ----


def test_a_bookmarks_folder_gives_its_http_urls_from_nested_folders_once_each_in_order():
    urls = batch_import.bookmark_urls(BOOKMARKS, 'Bookmarks bar/Recipes')

    assert urls == [
        'https://cakes.example/lemon-drizzle',
        'https://bread.example/rye',
        'http://old.example/scones',
    ]


def test_a_nested_folder_can_be_named_by_its_own_path():
    assert batch_import.bookmark_urls(BOOKMARKS, 'Recipes/Bread') == [
        'https://bread.example/rye',
        'https://cakes.example/lemon-drizzle',
    ]


def test_a_name_held_by_two_folders_is_refused_with_both_paths():
    with pytest.raises(BookmarksError) as caught:
        batch_import.bookmark_urls(BOOKMARKS, 'Recipes')
    assert "'Bookmarks bar/Recipes'" in str(caught.value)
    assert "'Other bookmarks/Recipes'" in str(caught.value)


def test_names_match_ignoring_case_and_spaces_around_slashes():
    assert batch_import.bookmark_urls(BOOKMARKS, ' other bookmarks / recipes ') == ['https://bars.example/flapjack']


def test_an_unknown_folder_is_refused():
    with pytest.raises(BookmarksError, match='no bookmarks folder'):
        batch_import.bookmark_urls(BOOKMARKS, 'Bookmarks bar/Puddings')


def test_a_bookmarks_file_is_read_from_disk(tmp_path):
    path = tmp_path / 'Bookmarks'
    path.write_text(json.dumps(BOOKMARKS), encoding='utf-8')
    assert batch_import.read_bookmarks(path, 'Other bookmarks/Recipes') == ['https://bars.example/flapjack']


def test_an_unreadable_bookmarks_file_is_refused(tmp_path):
    path = tmp_path / 'Bookmarks'
    path.write_text('{not json', encoding='utf-8')
    with pytest.raises(BookmarksError, match='not a Chrome bookmarks file'):
        batch_import.read_bookmarks(path, 'Recipes')
    with pytest.raises(BookmarksError, match='could not read'):
        batch_import.read_bookmarks(tmp_path / 'missing', 'Recipes')


def test_the_default_bookmarks_file_is_chromes_default_profile(monkeypatch, tmp_path):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    assert (
        batch_import.default_bookmarks_file() == tmp_path / 'Google' / 'Chrome' / 'User Data' / 'Default' / 'Bookmarks'
    )


# ---- a list of URLs ----


def test_a_url_list_gives_one_url_a_line_skipping_blanks_comments_and_other_schemes(tmp_path):
    path = tmp_path / 'urls.txt'
    path.write_text(
        '\ufeffhttps://cakes.example/lemon-drizzle\n\n  # puddings next\nhttps://puds.example/sticky-toffee  \n'
        'ftp://old.example/file\nhttps://cakes.example/lemon-drizzle\n',
        encoding='utf-8',
    )

    gathered = batch_import.url_list_items(path)

    assert gathered.items == [
        Item('url', 'https://cakes.example/lemon-drizzle'),
        Item('url', 'https://puds.example/sticky-toffee'),
    ]
    assert gathered.skipped == [('ftp://old.example/file', 'not an http(s) address')]
