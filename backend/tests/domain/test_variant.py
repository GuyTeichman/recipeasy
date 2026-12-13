"""A variant's review state: needs review exactly when its own patch has a stale operation."""

from recipeasy.domain.patch import RemoveLine, StaleOperation, StaleReason
from recipeasy.domain.variant import VariantReview, status_for

GONE = '00000000-0000-4000-8000-000000000099'
VARIANT = '00000000-0000-4000-8000-000000000061'


def test_no_stale_operations_is_ok():
    assert status_for(()) == 'ok'
    assert VariantReview.of(VARIANT, ()) == VariantReview(variant_id=VARIANT, status='ok', broken=())


def test_a_stale_operation_needs_review():
    stale = (StaleOperation(2, RemoveLine(op='remove_line', line_id=GONE), GONE, StaleReason.MISSING),)
    assert status_for(stale) == 'needs_review'
    review = VariantReview.of(VARIANT, stale)
    assert (review.variant_id, review.status, review.broken) == (VARIANT, 'needs_review', stale)
