"""Splitting a PDF into page ranges (#45), in a separate process with limits: the PDF is untrusted."""

import io

import pytest
from pypdf import PdfReader, PdfWriter

from recipeasy import pdf_pages


def pdf(pages: int, *, password: str | None = None) -> bytes:
    """An invented PDF of blank pages, page n being 100 + n points wide, so a part shows which pages it holds."""
    writer = PdfWriter()
    for n in range(1, pages + 1):
        writer.add_blank_page(width=100 + n, height=200)
    if password is not None:
        writer.encrypt(password)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def widths(data: bytes) -> list[int]:
    return [int(page.mediabox.width) for page in PdfReader(io.BytesIO(data)).pages]


def test_counts_the_pages(tmp_path):
    assert pdf_pages.count(pdf(3), tmp_path) == 3


def test_splits_into_the_ranges_asked_for_which_may_overlap(tmp_path):
    parts = pdf_pages.split(pdf(5), [(1, 3), (3, 5)], tmp_path)
    assert [widths(part) for part in parts] == [[101, 102, 103], [103, 104, 105]]


def test_leaves_nothing_behind(tmp_path):
    pdf_pages.split(pdf(2), [(1, 1), (2, 2)], tmp_path)
    pdf_pages.count(pdf(2), tmp_path)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize('data', [b'not a pdf', b'%PDF-1.7\n' + b'\x00' * 100])
def test_an_unreadable_pdf_is_refused(tmp_path, data):
    with pytest.raises(pdf_pages.PdfPagesError, match='could not be read'):
        pdf_pages.count(data, tmp_path)


def test_an_encrypted_pdf_is_refused(tmp_path):
    with pytest.raises(pdf_pages.PdfPagesError, match='encrypted'):
        pdf_pages.count(pdf(2, password='invented'), tmp_path)


def test_a_pdf_over_the_page_limit_is_refused(tmp_path):
    with pytest.raises(pdf_pages.PdfPagesError, match='over 3 pages'):
        pdf_pages.count(pdf(4), tmp_path, max_pages=3)


def test_a_range_outside_the_pdf_is_refused(tmp_path):
    with pytest.raises(ValueError):
        pdf_pages.split(pdf(2), [(2, 3)], tmp_path)


def test_a_pdf_that_takes_too_long_is_given_up(tmp_path):
    with pytest.raises(pdf_pages.PdfPagesError, match='took too long'):
        pdf_pages.count(pdf(2), tmp_path, timeout_s=0.001)
    assert list(tmp_path.iterdir()) == []


def test_a_pdf_with_no_pages_is_refused(tmp_path):
    with pytest.raises(pdf_pages.PdfPagesError, match='could not be read'):
        pdf_pages.count(pdf(0), tmp_path)


def test_splitting_stops_past_its_output_limit(tmp_path):
    with pytest.raises(pdf_pages.PdfPagesError, match='could not be read'):
        pdf_pages.split(pdf(3), [(1, 3)] * 4, tmp_path, max_output_bytes=100)
    assert list(tmp_path.iterdir()) == []


def test_work_left_by_a_crash_is_swept(tmp_path):
    left = tmp_path / '.pdf-abc123'
    left.mkdir()
    (left / 'in.pdf').write_bytes(b'%PDF-1.7 private')
    keep = tmp_path / 'imports'
    keep.mkdir()
    assert pdf_pages.sweep(tmp_path) == 1
    assert list(tmp_path.iterdir()) == [keep]
