"""A variant's review state: needs review exactly when its patch has a stale operation; derived tags then hide."""

from recipeasy.domain.patch import RemoveLine, StaleOperation, StaleReason
from recipeasy.domain.variant import VariantReview, hides_derived_tags, status_for

GONE = '00000000-0000-4000-8000-000000000099'
VARIANT = '00000000-0000-4000-8000-000000000061'


def test_no_stale_operations_is_ok_and_shows_derived_tags():
    assert status_for(()) == 'ok'
    assert hides_derived_tags('ok') is False
    review = VariantReview(variant_id=VARIANT, status='ok', broken=())
    assert review.derived_tags_hidden is False


def test_a_stale_operation_needs_review_and_hides_derived_tags():
    stale = (StaleOperation(2, RemoveLine(op='remove_line', line_id=GONE), GONE, StaleReason.MISSING),)
    assert status_for(stale) == 'needs_review'
    assert hides_derived_tags('needs_review') is True
    review = VariantReview.of(VARIANT, stale)
    assert (review.variant_id, review.status, review.broken, review.derived_tags_hidden) == (
        VARIANT,
        'needs_review',
        stale,
        True,
    )
