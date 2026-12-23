"""The cloud cost caps (#45): reservation before a call, settlement after, a monthly and a per-import cap.

Expected amounts are worked by hand from the published per-million-token prices: Claude Opus 5.5 $4 in / $20 out,
its fallback Claude Opus 4.8 $5 / $25, and MAX_TOKENS = 16 000.
"""

import sqlite3
import threading
from decimal import Decimal

import pytest

from recipeasy import db
from recipeasy.domain.extractor import ModelTask
from recipeasy.providers.anthropic import PRICES
from recipeasy.services import model_budget
from recipeasy.services.model_budget import Budget, BudgetExceededError, OverLimitError

OPUS = model_budget.CallPricing(PRICES['claude-opus-5-5'], PRICES['claude-opus-4-8'])


@pytest.fixture
def data_dir(tmp_path):
    conn = db.open_database(tmp_path)
    conn.close()
    return tmp_path


@pytest.fixture
def conn(data_dir):
    conn = db.open_database(data_dir)
    yield conn
    conn.close()


def budget(monthly='10', per_import='3', max_input=200_000):
    return Budget(Decimal(monthly), Decimal(per_import), max_input)


def test_the_worst_case_prices_the_call_and_its_fallback_at_full_output():
    # 10 000 in: 10 000 x $4/M + 16 000 x $20/M = 0.04 + 0.32 = 0.36 on Opus 5.5;
    # the fallback again in full: 10 000 x $5/M + 16 000 x $25/M = 0.05 + 0.40 = 0.45. Together $0.81.
    assert model_budget.worst_case_microusd(OPUS, 10_000) == 810_000


def test_a_model_without_a_fallback_reserves_one_call():
    haiku = model_budget.CallPricing(PRICES['claude-haiku-5-5'], None)
    # 10 000 x $0.10/M + 16 000 x $0.50/M = 0.001 + 0.008.
    assert model_budget.worst_case_microusd(haiku, 10_000) == 9_000


def test_the_likely_cost_is_the_input_and_a_typical_reply():
    # 10 000 x $4/M + 3 000 x $20/M = 0.04 + 0.06.
    assert model_budget.likely_microusd(OPUS, 10_000) == 100_000


def test_a_reservation_counts_toward_the_month_until_settled(conn):
    usage_id = model_budget.reserve(conn, budget(), OPUS, 'anthropic', 'claude-opus-5-5', 10_000, job_id=None)
    assert model_budget.month_spent_usd(conn) == Decimal('0.81')
    # Settled from the reply's usage: 1 234 x 4 + 567 x 20 = 16 276 micro-dollars.
    model_budget.settle(conn, usage_id, cost_microusd=16_276, input_tokens=1234, output_tokens=567, outcome='ok')
    assert model_budget.month_spent_usd(conn) == Decimal('0.016276')
    [row] = conn.execute('SELECT outcome, input_tokens, output_tokens, cost_microusd, settled_at FROM model_usage')
    assert tuple(row)[:4] == ('ok', 1234, 567, 16_276)
    assert row[4] is not None


def test_the_monthly_cap_refuses_a_call_that_could_pass_it(conn):
    # $1 a month: one worst case ($0.81) fits, a second would make $1.62.
    model_budget.reserve(conn, budget(monthly='1'), OPUS, 'anthropic', 'claude-opus-5-5', 10_000, job_id=None)
    with pytest.raises(BudgetExceededError) as raised:
        model_budget.reserve(conn, budget(monthly='1'), OPUS, 'anthropic', 'claude-opus-5-5', 10_000, job_id=None)
    assert 'RECIPEASY_MODEL_MONTHLY_CAP_USD' in str(raised.value)
    assert conn.execute('SELECT count(*) FROM model_usage').fetchone()[0] == 1


def test_last_months_spend_does_not_count(conn):
    conn.execute(
        'INSERT INTO model_usage (id, provider, model, created_at, settled_at, reserved_microusd, cost_microusd,'
        ' outcome)'
        " VALUES (lower(hex(randomblob(18))), 'anthropic', 'm', '2000-01-15T00:00:00.000Z', '2000-01-15T00:00:00.000Z',"
        " 9000000, 9000000, 'ok')"
    )
    assert model_budget.month_spent_usd(conn) == Decimal('0')


def test_the_per_import_cap_refuses_before_anything_is_reserved(conn):
    # In micro-dollars: 10 000 x $4 + 16 000 x $20 = 360 000, and the fallback's 10 000 x $5 + 16 000 x $25 = 450 000.
    with pytest.raises(OverLimitError) as cost:
        model_budget.reserve(conn, budget(per_import='0.50'), OPUS, 'anthropic', 'claude-opus-5-5', 10_000, None)
    assert str(cost.value) == (
        'reading it could cost up to $0.81; one import may cost at most $0.50 (RECIPEASY_MODEL_IMPORT_CAP_USD)'
    )
    with pytest.raises(OverLimitError) as size:
        model_budget.reserve(conn, budget(max_input=5_000), OPUS, 'anthropic', 'claude-opus-5-5', 10_000, None)
    assert str(size.value) == (
        'the document is 10,000 tokens; one import may send at most 5,000 (RECIPEASY_MODEL_MAX_INPUT_TOKENS)'
    )
    assert conn.execute('SELECT count(*) FROM model_usage').fetchone()[0] == 0


def test_concurrent_reservations_never_pass_the_cap_together(data_dir):
    # $1 a month and eight callers at once, each on its own connection (a second process, say): exactly one fits.
    barrier = threading.Barrier(8)
    results: list[str] = []

    def call():
        conn = db.connect(data_dir / 'recipeasy.db')
        try:
            barrier.wait()
            model_budget.reserve(conn, budget(monthly='1'), OPUS, 'anthropic', 'claude-opus-5-5', 10_000, None)
            results.append('reserved')
        except BudgetExceededError:
            results.append('refused')
        except sqlite3.OperationalError as exc:  # a lock held too long would fail closed, never open
            results.append(f'error: {exc}')
        finally:
            conn.close()

    threads = [threading.Thread(target=call) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results.count('reserved') == 1
    assert results.count('refused') == 7


def test_a_call_left_pending_by_a_crash_is_settled_at_its_reservation(conn):
    model_budget.reserve(conn, budget(), OPUS, 'anthropic', 'claude-opus-5-5', 10_000, job_id=None)
    assert model_budget.settle_abandoned(conn) == 1
    [row] = conn.execute('SELECT outcome, cost_microusd FROM model_usage')
    assert tuple(row) == ('error', 810_000)
    assert model_budget.month_spent_usd(conn) == Decimal('0.81')


def test_a_call_still_running_elsewhere_is_never_settled_as_abandoned(conn, data_dir):
    # A batch run in another process holds the extraction lock mid-call: its pending row is not a crash's.
    from recipeasy import locks
    from recipeasy.services import model_extraction

    model_budget.reserve(conn, budget(), OPUS, 'anthropic', 'claude-opus-5-5', 10_000, job_id=None)
    with locks.exclusive_file(data_dir / model_extraction.LOCK_FILENAME):
        assert model_extraction.settle_abandoned(conn, data_dir) == 0
    assert conn.execute('SELECT outcome FROM model_usage').fetchone()[0] == 'pending'
    assert model_extraction.settle_abandoned(conn, data_dir) == 1
    assert conn.execute('SELECT outcome FROM model_usage').fetchone()[0] == 'error'


def test_a_split_left_by_a_crash_is_swept_at_start_only_while_nothing_extracts(conn, data_dir):
    from recipeasy import locks
    from recipeasy.services import model_extraction

    left = data_dir / '.pdf-abc'
    left.mkdir(parents=True)
    (left / 'in.pdf').write_bytes(b'%PDF-1.7 invented')
    with locks.exclusive_file(data_dir / model_extraction.LOCK_FILENAME):
        model_extraction.settle_abandoned(conn, data_dir)
    assert left.exists()  # another process may be splitting it now
    model_extraction.settle_abandoned(conn, data_dir)
    assert not left.exists()


def test_a_call_with_a_task_reserves_only_its_reply_limit(conn):
    # In micro-dollars: 1 000 x $4 + 4 000 x $20 = 84 000, and the fallback's 1 000 x $5 + 4 000 x $25 = 105 000.
    task = ModelTask(system='', instruction='', schema={}, max_tokens=4_000)
    model_budget.reserve(conn, budget(), OPUS, 'anthropic', 'invented', 1_000, None, task)
    assert model_budget.month_spent_usd(conn) == Decimal('0.189')
