"""What holds the model, and since when (#583): the server's own slot, and the lock file a batch run holds.

Clocks are set by hand, so every elapsed time below is worked out from them: no test waits.
"""

import json
from datetime import UTC, datetime

import pytest

from recipeasy import locks
from recipeasy.services import model_extraction
from recipeasy.services.model_extraction import Busy, ExtractionRunningError, ExtractionSlot


class Clock:
    """A monotonic clock that moves only when told."""

    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def test_a_free_slot_is_held_by_nothing():
    slot = ExtractionSlot()
    assert slot.holder() is None
    with slot.hold('import-1'):
        pass
    assert slot.holder() is None


def test_an_import_held_says_which_and_for_how_long():
    clock = Clock(1000.0)
    slot = ExtractionSlot(clock=clock)
    assert slot.take('import-1')
    clock.now = 1000.0 + 4 * 60 + 5  # 4 min 5 s later
    assert slot.holder() == Busy('import_reading', import_id='import-1', elapsed_s=245)
    slot.give_back()
    assert slot.holder() is None


def test_a_refusal_carries_what_holds_the_model():
    clock = Clock(50.0)
    slot = ExtractionSlot(clock=clock)
    with slot.hold('type tags', kind='tag_suggestions'):
        clock.now = 50.0 + 90.4  # a fraction of a second is not counted
        with pytest.raises(ExtractionRunningError) as refused, slot.hold('import-2'):
            pass
    assert refused.value.busy == Busy('tag_suggestions', import_id=None, elapsed_s=90)


def test_a_refusal_with_the_slot_free_by_then_says_nothing_of_a_holder():
    assert ExtractionRunningError('running').busy is None


@pytest.fixture
def wall(monkeypatch):
    """The wall clock across processes, set by hand."""
    times = [datetime(2026, 12, 29, 10, 0, 0, tzinfo=UTC)]
    monkeypatch.setattr(model_extraction, 'wall_clock', lambda: times[0])
    return times


def test_a_batch_run_holding_the_lock_is_told_apart_with_its_start(data_dir, wall):
    data_dir.mkdir(parents=True, exist_ok=True)
    with model_extraction.across_processes(data_dir, program='batch'):
        wall[0] = datetime(2026, 12, 29, 10, 4, 30, tzinfo=UTC)  # 4 min 30 s later
        with pytest.raises(ExtractionRunningError) as refused, model_extraction.across_processes(data_dir):
            pass
    assert refused.value.busy == Busy('batch_import', import_id=None, elapsed_s=270)
    assert 'batch import' in str(refused.value)
    assert not (data_dir / model_extraction.HOLDER_FILENAME).exists()  # let go: nothing left to mislead


def test_a_server_holding_the_lock_elsewhere_is_another_program(data_dir, wall):
    data_dir.mkdir(parents=True, exist_ok=True)
    with model_extraction.across_processes(data_dir):
        with pytest.raises(ExtractionRunningError) as refused, model_extraction.across_processes(data_dir):
            pass
    assert refused.value.busy == Busy('other_process', import_id=None, elapsed_s=0)


@pytest.mark.parametrize('left', [None, 'not json', '{"program": "batch", "started_at": "yesterday"}', '[1]'])
def test_a_holder_that_says_nothing_readable_is_another_program_of_no_known_start(data_dir, left):
    """An older batch run writes no holder file; one left by a crash, or garbled, is not trusted for a time."""
    data_dir.mkdir(parents=True, exist_ok=True)
    if left is not None:
        (data_dir / model_extraction.HOLDER_FILENAME).write_text(left, encoding='utf-8')
    with locks.exclusive_file(data_dir / model_extraction.LOCK_FILENAME):
        with pytest.raises(ExtractionRunningError) as refused, model_extraction.across_processes(data_dir):
            pass
    assert refused.value.busy == Busy('other_process', import_id=None, elapsed_s=None)


def test_a_batch_runs_slot_writes_its_program_through_one_at_a_time(data_dir, wall):
    data_dir.mkdir(parents=True, exist_ok=True)
    with model_extraction.one_at_a_time(ExtractionSlot(program='batch'), data_dir, 'import-1'):
        wall[0] = datetime(2026, 12, 29, 10, 1, 0, tzinfo=UTC)
        with pytest.raises(ExtractionRunningError) as refused, model_extraction.across_processes(data_dir):
            pass
    assert refused.value.busy == Busy('batch_import', import_id=None, elapsed_s=60)


def test_a_leftover_holder_file_is_removed_when_the_lock_is_taken(data_dir, wall, monkeypatch):
    """A crash's file said 'batch'; the new holder could not write its own, so it must not be taken for a batch run."""
    data_dir.mkdir(parents=True, exist_ok=True)
    leftover = {'program': 'batch', 'started_at': '2026-12-29T09:59:00+00:00'}
    (data_dir / model_extraction.HOLDER_FILENAME).write_text(json.dumps(leftover), encoding='utf-8')
    monkeypatch.setattr(model_extraction, '_write_holder', lambda data_dir, program: None)  # as if the write failed
    with model_extraction.across_processes(data_dir):
        assert not (data_dir / model_extraction.HOLDER_FILENAME).exists()
        with pytest.raises(ExtractionRunningError) as refused, model_extraction.across_processes(data_dir):
            pass
    assert refused.value.busy == Busy('other_process', import_id=None, elapsed_s=None)


@pytest.mark.parametrize(
    ('started', 'busy'),
    [
        ('2026-12-28T10:00:00+00:00', Busy('batch_import', import_id=None, elapsed_s=86_400)),  # a day exactly
        (
            '2026-12-28T09:59:59+00:00',
            Busy('other_process', import_id=None, elapsed_s=None),
        ),  # a second over: a leftover
    ],
)
def test_a_holder_that_says_it_began_over_a_day_ago_is_not_believed(data_dir, wall, started, busy):
    data_dir.mkdir(parents=True, exist_ok=True)
    record = {'program': 'batch', 'started_at': started}
    (data_dir / model_extraction.HOLDER_FILENAME).write_text(json.dumps(record), encoding='utf-8')
    with locks.exclusive_file(data_dir / model_extraction.LOCK_FILENAME):
        with pytest.raises(ExtractionRunningError) as refused, model_extraction.across_processes(data_dir):
            pass
    assert refused.value.busy == busy
