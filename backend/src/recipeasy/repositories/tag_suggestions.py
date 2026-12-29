"""Tag suggestion runs and the suggestions they leave (#584): `tag_suggestion_run` and `tag_suggestion` (0037).

Each write is one short statement or transaction, never held across a model call. Not library data: nothing here is
exported, and no resolved row reads it.
"""

import json
import sqlite3
import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any, Literal, cast

from recipeasy import db
from recipeasy.domain.draft import clean_text
from recipeasy.domain.errors import NotFoundError
from recipeasy.domain.extractor import Provider

RunState = Literal['queued', 'running', 'done', 'stopped', 'failed']
GOING_ON: tuple[RunState, ...] = ('queued', 'running')
_GOING_ON = "('queued', 'running')"

MAX_ERROR = 1000
MAX_CODE = 40
MAX_MODEL = 200
# The runs kept that have ended: older ones go when a run is claimed, but for one whose suggestions still wait.
KEPT_RUNS = 20


@dataclass(frozen=True)
class Run:
    """One run of the model over untagged recipes, as stored."""

    id: str
    provider: Provider
    model: str
    state: RunState
    batches: list[list[str]]
    batches_done: int
    stop_requested: bool
    skipped: int
    failures: list[str]
    started_at: str
    finished_at: str | None
    error: str | None
    error_code: str | None

    @property
    def going_on(self) -> bool:
        """Whether it is queued or running."""
        return self.state in GOING_ON


@dataclass(frozen=True)
class Pending:
    """A suggestion waiting for the cook: the recipe as it was read (`revision`), and the tags suggested for it."""

    recipe_id: str
    revision: int
    tag_ids: list[str]
    run_id: str


@dataclass(frozen=True)
class Found:
    """One recipe's suggestion, to store with its batch."""

    recipe_id: str
    revision: int
    tag_ids: Sequence[str]


def _run(row: sqlite3.Row) -> Run:
    return Run(
        id=row['id'],
        provider=row['provider'],
        model=row['model'],
        state=row['state'],
        batches=json.loads(row['batches']),
        batches_done=row['batches_done'],
        stop_requested=bool(row['stop_requested']),
        skipped=row['skipped'],
        failures=json.loads(row['failures']),
        started_at=row['started_at'],
        finished_at=row['finished_at'],
        error=row['error'],
        error_code=row['error_code'],
    )


def claim_run(conn: sqlite3.Connection, provider: Provider, model: str, batches: Sequence[Sequence[str]]) -> str | None:
    """Claim a new run, `queued`, in one statement; its id, or None if one is queued or running already. Ended runs
    past the latest `KEPT_RUNS` go then, but for those with suggestions still waiting."""
    run_id = str(uuid.uuid4())
    try:
        with db.transaction(conn):
            cursor = conn.execute(
                'INSERT INTO tag_suggestion_run (id, provider, model, state, batches, started_at) '
                f"SELECT ?, ?, ?, 'queued', ?, {db.NOW} "
                f'WHERE NOT EXISTS (SELECT 1 FROM tag_suggestion_run WHERE state IN {_GOING_ON})',
                (run_id, provider, model[:MAX_MODEL], json.dumps([list(batch) for batch in batches])),
            )
            if cursor.rowcount != 1:
                return None
            conn.execute(
                f'DELETE FROM tag_suggestion_run WHERE state NOT IN {_GOING_ON} '
                'AND rowid NOT IN (SELECT rowid FROM tag_suggestion_run ORDER BY rowid DESC LIMIT ?) '
                'AND id NOT IN (SELECT run_id FROM tag_suggestion)',
                (KEPT_RUNS,),
            )
    except sqlite3.IntegrityError:  # another connection claimed one in between: the index holds to one
        return None
    return run_id


def latest_run(conn: sqlite3.Connection) -> Run | None:
    """The run claimed last, whatever its state; None if there was never one."""
    row = conn.execute('SELECT * FROM tag_suggestion_run ORDER BY rowid DESC LIMIT 1').fetchone()
    return None if row is None else _run(row)


def get_run(conn: sqlite3.Connection, run_id: str) -> Run:
    """The run; NotFoundError if there is no such run."""
    row = conn.execute('SELECT * FROM tag_suggestion_run WHERE id = ?', (run_id,)).fetchone()
    if row is None:
        raise NotFoundError(f'no tag suggestion run {run_id}')
    return _run(row)


def start_run(conn: sqlite3.Connection, run_id: str) -> bool:
    """Mark a queued run running; False if it is no longer queued (marked interrupted meanwhile)."""
    cursor = conn.execute(
        "UPDATE tag_suggestion_run SET state = 'running' WHERE id = ? AND state = 'queued'", (run_id,)
    )
    return cursor.rowcount == 1


def request_stop(conn: sqlite3.Connection, run_id: str) -> bool:
    """Note that the cook asked the run to stop; False if it is not going on."""
    cursor = conn.execute(
        f'UPDATE tag_suggestion_run SET stop_requested = 1 WHERE id = ? AND state IN {_GOING_ON}', (run_id,)
    )
    return cursor.rowcount == 1


def store_batch(conn: sqlite3.Connection, run_id: str, found: Sequence[Found], *, skipped: int) -> None:
    """Keep one batch's suggestions and count the batch done, in one transaction. A recipe deleted since is left out
    (its suggestion would go with it); one suggested before is suggested anew."""
    with db.transaction(conn):
        conn.executemany(
            'INSERT OR REPLACE INTO tag_suggestion (recipe_id, revision, tag_ids, run_id, created_at) '
            f'SELECT ?, ?, ?, ?, {db.NOW} WHERE EXISTS (SELECT 1 FROM recipe WHERE id = ?)',
            [(f.recipe_id, f.revision, json.dumps(list(f.tag_ids)), run_id, f.recipe_id) for f in found],
        )
        conn.execute(
            'UPDATE tag_suggestion_run SET batches_done = batches_done + 1, skipped = skipped + ? '
            f'WHERE id = ? AND state IN {_GOING_ON}',
            (skipped, run_id),
        )


def batch_unusable(conn: sqlite3.Connection, run_id: str, problem: str) -> None:
    """Count a batch done whose reply could not be used, and say why (each reason once)."""
    problem = clean_text(problem)[:MAX_ERROR]
    conn.execute(
        'UPDATE tag_suggestion_run SET batches_done = batches_done + 1, failures = CASE '
        'WHEN EXISTS (SELECT 1 FROM json_each(failures) WHERE value = ?) THEN failures '
        "ELSE json_insert(failures, '$[#]', ?) END "
        f'WHERE id = ? AND state IN {_GOING_ON}',
        (problem, problem, run_id),
    )


def end_run(
    conn: sqlite3.Connection, run_id: str, state: RunState, *, code: str | None = None, error: str | None = None
) -> bool:
    """End a run going on: done, stopped, or failed with a code and why; False if it had ended already."""
    if (state == 'failed') != (code is not None) or state in GOING_ON:
        raise ValueError('a run ends done or stopped, or failed with a code')
    cursor = conn.execute(
        f'UPDATE tag_suggestion_run SET state = ?, finished_at = {db.NOW}, error_code = ?, error = ? '
        f'WHERE id = ? AND state IN {_GOING_ON}',
        (
            state,
            None if code is None else code[:MAX_CODE],
            None if code is None else clean_text(error or '')[:MAX_ERROR] or None,
            run_id,
        ),
    )
    return cursor.rowcount == 1


def interrupt_runs(conn: sqlite3.Connection, code: str, error: str) -> int:
    """Mark every run still queued or running failed, with why (a stop or a crash ended it); how many."""
    cursor = conn.execute(
        f"UPDATE tag_suggestion_run SET state = 'failed', finished_at = {db.NOW}, error_code = ?, error = ? "
        f'WHERE state IN {_GOING_ON}',
        (code[:MAX_CODE], clean_text(error)[:MAX_ERROR]),
    )
    return cursor.rowcount


def pending(conn: sqlite3.Connection) -> list[Pending]:
    """Every suggestion waiting for the cook, in no particular order."""
    rows = conn.execute('SELECT recipe_id, revision, tag_ids, run_id FROM tag_suggestion').fetchall()
    found: list[Pending] = []
    for row in rows:
        tag_ids = cast(list[Any], json.loads(row['tag_ids']))  # stored by store_batch: a list of ids
        found.append(Pending(row['recipe_id'], row['revision'], [str(t) for t in tag_ids], row['run_id']))
    return found


def pending_ids(conn: sqlite3.Connection) -> set[str]:
    """The recipes with a suggestion waiting."""
    return {row[0] for row in conn.execute('SELECT recipe_id FROM tag_suggestion')}


def delete(conn: sqlite3.Connection, recipe_ids: Collection[str]) -> int:
    """Let these recipes' suggestions go (accepted, skipped, or tagged since); how many there were."""
    cursor = conn.execute(
        'DELETE FROM tag_suggestion WHERE recipe_id IN (SELECT value FROM json_each(?))',
        (json.dumps(sorted(set(recipe_ids))),),
    )
    return cursor.rowcount


def delete_all(conn: sqlite3.Connection) -> int:
    """Let every suggestion go; how many there were."""
    return conn.execute('DELETE FROM tag_suggestion').rowcount
