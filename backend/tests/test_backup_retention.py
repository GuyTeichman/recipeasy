"""Which local snapshots retention keeps (#48): 7 daily, 4 weekly, 12 monthly, as restic's `forget` counts them.

A snapshot is kept when it is the newest of one of the last 7 days, 4 ISO weeks or 12 months that have a
snapshot; the buckets overlap. Expected sets are listed by hand from a calendar.
"""

from datetime import UTC, datetime, timedelta

from recipeasy.backup import snapshot_name, snapshots_to_keep


def at(day: str, hour: int = 3) -> str:
    return snapshot_name(datetime.fromisoformat(day).replace(hour=hour, tzinfo=UTC))


def test_a_snapshot_name_is_its_utc_time_without_separators():
    assert snapshot_name(datetime(2026, 12, 18, 3, 0, 7, tzinfo=UTC)) == '2026-12-18T030007Z'


def test_forty_daily_snapshots_keep_the_hand_listed_ten():
    # Nightly at 03:00 UTC from Sunday 1 November to Thursday 10 December 2026.
    start = datetime(2026, 11, 1, 3, tzinfo=UTC)
    names = [snapshot_name(start + timedelta(days=day)) for day in range(40)]

    kept = snapshots_to_keep(names)

    # Daily: the last 7 days, 4–10 December. Weekly (ISO weeks, Monday to Sunday): 7–13 Dec -> the 10th,
    # 30 Nov–6 Dec -> the 6th, 23–29 Nov -> the 29th, 16–22 Nov -> the 22nd. Monthly: December -> the 10th,
    # November -> the 30th. The union:
    assert kept == {
        at('2026-11-22'),
        at('2026-11-29'),
        at('2026-11-30'),
        at('2026-12-04'),
        at('2026-12-05'),
        at('2026-12-06'),
        at('2026-12-07'),
        at('2026-12-08'),
        at('2026-12-09'),
        at('2026-12-10'),
    }


def test_only_the_newest_of_a_day_is_kept():
    names = [at('2026-12-10', 3), at('2026-12-10', 14), at('2026-12-10', 22)]
    assert snapshots_to_keep(names) == {at('2026-12-10', 22)}


def test_days_are_counted_only_when_they_have_a_snapshot():
    # A long gap (the backup drive was away) does not age the old snapshots out: these are the last
    # 3 days that have one, so all are kept.
    names = [at('2025-01-05'), at('2026-03-01'), at('2026-12-10')]
    assert snapshots_to_keep(names) == set(names)


def test_a_same_second_suffix_still_counts_by_its_time():
    names = [at('2026-12-10'), at('2026-12-10') + '-2']
    assert snapshots_to_keep(names) == {at('2026-12-10') + '-2'}


def test_nothing_to_keep_from_nothing():
    assert snapshots_to_keep([]) == set()


def test_the_last_snapshot_before_an_update_outlives_a_later_one_the_same_day():
    # 0.4.0's last snapshot at 14:00, just before the update; 0.5.0 backs up at 15:00 and 22:00.
    versions = {
        at('2026-12-10', 3): '0.4.0',
        at('2026-12-10', 14): '0.4.0',
        at('2026-12-10', 15): '0.5.0',
        at('2026-12-10', 22): '0.5.0',
    }
    assert snapshots_to_keep(versions, versions) == {at('2026-12-10', 14), at('2026-12-10', 22)}


def test_only_the_last_three_versions_keep_theirs():
    versions = {
        at('2026-12-10', 1): '0.2.0',
        at('2026-12-10', 2): '0.3.0',
        at('2026-12-10', 3): '0.4.0',
        at('2026-12-10', 4): '0.5.0',
    }
    assert snapshots_to_keep(versions, versions) == {at('2026-12-10', hour) for hour in (2, 3, 4)}


def test_a_snapshot_whose_version_is_not_known_takes_no_versions_place():
    names = [at('2026-12-10', hour) for hour in (1, 2, 3)]
    assert snapshots_to_keep(names, {names[0]: '0.4.0'}) == {names[0], names[2]}
