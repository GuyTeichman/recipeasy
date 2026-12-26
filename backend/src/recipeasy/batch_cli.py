"""`recipeasy-batch-import`: import a folder of PDFs and photos, a Chrome bookmarks folder, or a list of URLs (#45).

    recipeasy-batch-import --folder "D:\\Cards" --dry-run --extract
    recipeasy-batch-import --folder "D:\\Cards" --extract
    recipeasy-batch-import --bookmarks-folder "Bookmarks bar/Recipes"
    recipeasy-batch-import --urls urls.txt --extract

Every item becomes an import job in review, exactly as the app's Import page makes one; nothing is saved as a
recipe. Run it again at any time: what is already imported is skipped. It works on the configured data dir
(RECIPEASY_DATA_DIR, or `--data-dir`), and the server may be running at the same time.
"""

import argparse
import sqlite3
import sys
import time
from collections.abc import Callable
from pathlib import Path

from recipeasy import batch_import, db, fetcher, logs
from recipeasy.batch_import import GatherError, Item, Library, Outcome, Report, printable
from recipeasy.config import Settings
from recipeasy.domain.extractor import ExtractionFailedError, Extractor, PaidExtractor, Provider
from recipeasy.services import import_capture, model_budget, model_extraction, photo_suggestion
from recipeasy.services.readers import Readers

PROG = 'recipeasy-batch-import'
BUSY_WAIT_S = 10
MAX_BUSY_WAIT_S = 60
# While the server extracts this run waits, checking every 10 s, then fails the item (a later run picks it up).
RUNNING_WAIT_S = 10
RUNNING_TRIES = 15


READERS: dict[str, Provider] = {'claude': 'anthropic', 'local': 'ollama'}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description='Import many recipes at once, each as a draft to review. Any mix of the sources may be given.',
    )
    parser.add_argument(
        '--folder',
        type=Path,
        action='append',
        default=[],
        help='A folder whose PDFs and JPEG, PNG and WebP photos are imported, at any depth.',
    )
    parser.add_argument(
        '--bookmarks-folder',
        action='append',
        default=[],
        metavar='PATH',
        help='A Chrome bookmarks folder, e.g. "Recipes" or "Bookmarks bar/Recipes"; its subfolders too.',
    )
    parser.add_argument(
        '--bookmarks-file', type=Path, help="Chrome's Bookmarks file; defaults to the default profile's."
    )
    parser.add_argument(
        '--urls',
        type=Path,
        action='append',
        default=[],
        metavar='FILE',
        help='A text file of URLs, one a line (# starts a comment).',
    )
    parser.add_argument(
        '--extract',
        action='store_true',
        help='Have the model read files, and pages with no recipe data (this costs money with a '
        'cloud model). Without it they are captured and wait for the Extract button.',
    )
    parser.add_argument(
        '--reader',
        choices=sorted(READERS),
        help='Which model reads with --extract: claude, or local for the ones on this PC (free, slower, and with more '
        "mistakes to check). Defaults to the app's own choice, in Settings.",
    )
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='List what would happen, and the estimated cost, without importing anything.',
    )
    parser.add_argument('--data-dir', type=Path, help='The data dir; defaults to the configured RECIPEASY_DATA_DIR.')
    return parser  # fmt: skip


def gather(args: argparse.Namespace) -> batch_import.Gathered:
    """Every item the arguments name, each once, in the order given; GatherError if a source can't be read."""
    gathered = batch_import.Gathered()
    for folder in args.folder:
        _add(gathered, batch_import.folder_items(folder))
    if args.bookmarks_folder:
        path = args.bookmarks_file or batch_import.default_bookmarks_file()
        for name in args.bookmarks_folder:
            urls = batch_import.read_bookmarks(path, name)
            _add(gathered, batch_import.Gathered(items=[Item('url', url) for url in urls]))
    for path in args.urls:
        _add(gathered, batch_import.url_list_items(path))
    return gathered


def _add(into: batch_import.Gathered, found: batch_import.Gathered) -> None:
    seen = set(into.items)
    into.items.extend(item for item in found.items if item not in seen and not seen.add(item))
    into.skipped.extend(found.skipped)
    into.ignored += found.ignored


def main(argv: list[str] | None = None, *, library_factory: Callable[..., Library] | None = None, out=None) -> int:
    """Run `recipeasy-batch-import`; return the exit code: 0 if every item was done or skipped, 1 otherwise."""
    out = out or sys.stdout
    args = _parser().parse_args(argv)
    if not (args.folder or args.bookmarks_folder or args.urls):
        _parser().error('give at least one of --folder, --bookmarks-folder or --urls')
    if args.reader and not args.extract:
        _parser().error('--reader says which model reads: give --extract too')
    settings = Settings()
    data_dir = args.data_dir if args.data_dir is not None else settings.data_dir
    try:
        gathered = gather(args)
    except GatherError as exc:
        print(f'{PROG}: {exc}', file=sys.stderr)
        return 1
    if not (data_dir / db.DATABASE_FILENAME).is_file():
        # Like recipeasy-user: never create a library by accident in a mistyped data dir.
        print(
            f'{PROG}: no Recipeasy database in {data_dir.resolve()}; start Recipeasy there once first', file=sys.stderr
        )
        return 1
    factory = library_factory or _real_library
    try:
        conn = db.open_database(data_dir)
    except (OSError, sqlite3.Error, db.MigrationError) as exc:
        print(f'{PROG}: {exc}', file=sys.stderr)
        return 1
    try:
        try:
            library = factory(conn, data_dir, settings, extract=args.extract, reader=READERS.get(args.reader))
        except batch_import.StopRun as exc:
            print(f'{PROG}: {exc}', file=sys.stderr)
            return 1
        mode = ' (dry run: nothing is imported)' if args.dry_run else ''
        print(f'{len(gathered.items)} item(s) to import into {data_dir.resolve()}{mode}', file=out)

        def progress(done: int, total: int, outcome: Outcome) -> None:
            print(f'[{done}/{total}] {_shown(outcome)}', file=out, flush=True)

        with logs.logging_a_command(data_dir):
            report = batch_import.run(
                gathered.items, library, extract=args.extract, dry_run=args.dry_run, progress=progress
            )
        print_summary(report, gathered, library, dry_run=args.dry_run, extract=args.extract, out=out)
    finally:
        conn.close()
    return 1 if report.of('failed') or report.stopped else 0


def _shown(outcome: Outcome) -> str:
    return f'{printable(outcome.item.source)}: {printable(outcome.detail)}'


def print_summary(
    report: Report, gathered: batch_import.Gathered, library: Library, *, dry_run: bool, extract: bool, out
) -> None:
    """The end-of-run summary: drafts, skips, failures with reasons, what is left, and the model's spend."""
    print('', file=out)
    print('Summary', file=out)
    if dry_run:
        planned = report.of('planned')
        print(f'  Would import: {len(planned)}', file=out)
        if extract:
            files = [o for o in planned if o.item.kind == 'file']
            pages = len(planned) - len(files)
            estimates = [o.estimate_usd for o in files]
            if None in estimates:
                print(f'  Estimated model cost for {len(files)} file(s): no estimate (no price set)', file=out)
            else:
                estimate = sum(e for e in estimates if e is not None)
                print(f'  Estimated model cost for {len(files)} file(s): about ${estimate:.2f} (rough)', file=out)
            if pages:
                print(f'  {pages} page(s) cost nothing unless they hold no recipe data', file=out)
    else:
        print(f'  Drafts created: {report.drafts}', file=out)
        waiting = report.of('waiting')
        if waiting:
            print(f'  Captured with no draft yet: {len(waiting)} (in the Import list; extract or fill in by hand)',
                  file=out)  # fmt: skip
    skipped = report.of('skipped')
    print(f'  Skipped, already imported: {len(skipped)}', file=out)
    if gathered.skipped:
        print(f'  Skipped, not importable: {len(gathered.skipped)}', file=out)
        for source, reason in gathered.skipped:
            print(f'    - {printable(source)}: {printable(reason)}', file=out)
    if gathered.ignored:
        print(f'  Other files ignored: {gathered.ignored}', file=out)
    failed = report.of('failed')
    print(f'  Failed: {len(failed)}', file=out)
    for outcome in failed:
        print(f'    - {_shown(outcome)}', file=out)
    if report.stopped is not None:
        left = len(report.of('not_reached'))
        print(f'  Stopped: {report.stopped}. {left} item(s) left; run the same command again to resume.', file=out)
    spent = library.month_spent_usd()
    if spent is not None:
        print(f'  Model spend this month: ${spent:.2f}', file=out)


class DatabaseLibrary(Library):
    """The real library: the database, the API's capture service, and model extraction with its caps."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        data_dir: Path,
        settings: Settings,
        *,
        extract: bool,
        extractor: Extractor | None = None,
        reader: Provider | None = None,
        fetch_page: Callable[[str], fetcher.FetchedPage] = fetcher.fetch_page,
        fetch_image: Callable[[str], fetcher.FetchedPage] = photo_suggestion.fetch_page_photo,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.conn, self.data_dir = conn, data_dir
        try:
            self.extractor = (extractor or Readers(settings).get(conn, reader)) if extract else None
        except ExtractionFailedError as exc:
            raise batch_import.StopRun(exc.for_server) from exc
        if extract and self.extractor is None:
            raise batch_import.StopRun('model extraction is off: set RECIPEASY_EXTRACT_PROVIDER to use --extract')
        # One extraction at a time in this process; the run is sequential, so it is never contended here. Across
        # processes (the server) extract_job's lock file keeps it to one.
        self.slot = model_extraction.ExtractionSlot()
        # The cloud's caps, the same as the server's: each call is reserved against them before it is sent.
        self.budget = model_budget.Budget.from_settings(settings)
        self.fetch_page = fetch_page
        # The photo a page names (#220), offered in review as the app's URL import offers it (#250).
        self.fetch_image = fetch_image
        self.sleep = sleep

    def _state(self, where: str, *params: str) -> batch_import.JobState | None:
        # Prefer a job with a draft or a recipe, then the oldest: a re-run must see the most finished import.
        row = self.conn.execute(
            "SELECT id, status = 'saved' OR draft IS NOT NULL OR draft_raw IS NOT NULL AS done, "
            f'model_outcome IS NOT NULL AS tried FROM import_job WHERE {where} '
            'ORDER BY done DESC, created_at, rowid LIMIT 1',
            params,
        ).fetchone()
        return None if row is None else batch_import.JobState(row['id'], bool(row['done']), bool(row['tried']))

    def job_for_url(self, url: str) -> batch_import.JobState | None:
        return self._state('source_url = ? OR final_url = ?', url, url)

    def job_for_file(self, sha256: str) -> batch_import.JobState | None:
        return self._state('sha256 = ?', sha256)

    def job(self, job_id: str) -> batch_import.JobState:
        state = self._state('id = ?', job_id)
        assert state is not None, job_id  # noqa: S101 - just captured
        return state

    def capture_file(self, data: bytes, name: str) -> str:
        return import_capture.capture_file(self.conn, self.data_dir, data, name)

    def capture_url(self, url: str) -> str:
        """Capture the page and offer its photo; CaptureInterrupted on Ctrl-C during the photo's fetch (#250)."""
        interrupted = False

        def fetch_image(image_url: str) -> fetcher.FetchedPage:
            nonlocal interrupted
            if interrupted:  # Ctrl-C at the dish's photo: the steps' are not fetched
                raise fetcher.FetchError('the batch import was stopped')
            # The job is already stored when its photo is fetched (up to 30 s): a Ctrl-C there leaves a note on it and
            # lets the run report the item as captured before it stops, so a rerun's skip is the right one.
            try:
                return self.fetch_image(image_url)
            except KeyboardInterrupt:
                interrupted = True
                raise fetcher.FetchError('the batch import was stopped before it was fetched') from None

        try:
            job_id = import_capture.capture_url(
                self.conn, self.data_dir, url, fetch_page=self.fetch_page, fetch_image=fetch_image
            )
        except KeyboardInterrupt:  # e.g. while waiting for the step photos, which are fetched on other threads (#310)
            stored = self.job_for_url(url)
            if stored is None:
                raise
            raise batch_import.CaptureInterrupted(stored.id) from None
        if interrupted:
            raise batch_import.CaptureInterrupted(job_id)
        return job_id

    def extract(self, job_id: str) -> batch_import.Extraction:
        assert self.extractor is not None  # noqa: S101 - only called with --extract
        try:
            extracted = self._extract_once(job_id)
        except ExtractionFailedError as exc:
            if exc.kind != 'busy':
                raise
            # Rate-limited: wait as told (at most a minute) and try once more; a second refusal fails the item.
            self.sleep(min(exc.retry_after_s or BUSY_WAIT_S, MAX_BUSY_WAIT_S))
            extracted = self._extract_once(job_id)
        if extracted.outcome == 'ok':
            return batch_import.Extraction(list(extracted.job_ids))
        return batch_import.Extraction([], extracted.problem)

    def _extract_once(self, job_id: str) -> model_extraction.Extracted:
        assert self.extractor is not None  # noqa: S101 - only called with --extract
        try:
            for _ in range(RUNNING_TRIES - 1):
                try:
                    return self._extract_job(job_id)
                except model_extraction.ExtractionRunningError:
                    self.sleep(RUNNING_WAIT_S)  # the server is extracting something: wait for it to finish
            return self._extract_job(job_id)
        except model_budget.BudgetExceededError as exc:  # the month's cap: every further call would be refused
            raise batch_import.StopRun(str(exc)) from exc
        except ExtractionFailedError as exc:
            if exc.kind == 'auth':  # every further call would be refused too; the terminal is the server's
                raise batch_import.StopRun(exc.for_server) from exc
            raise

    def _extract_job(self, job_id: str) -> model_extraction.Extracted:
        """One extraction; a file over the per-import cap raises model_budget.OverLimitError, failing that item."""
        assert self.extractor is not None  # noqa: S101 - only called with --extract
        return model_extraction.extract_job(
            self.conn, self.data_dir, job_id, self.extractor, slot=self.slot, budget=self.budget
        )

    def _paid(self) -> PaidExtractor | None:
        if self.extractor is None or self.extractor.local:
            return None
        return self.extractor  # type: ignore[return-value]

    def estimate_file_usd(self, data: bytes) -> float | None:
        """The likely cost of reading a file: its locally estimated input and a typical reply; nothing is sent."""
        paid = self._paid()
        if paid is None:
            return 0.0  # a local model, or no model: free
        pricing = model_budget.CallPricing(paid.price, paid.fallback_price)
        tokens = batch_import.estimate_input_tokens(data)
        # The reading, then the step inputs asked over its draft (#484).
        likely = model_budget.likely_microusd(pricing, tokens) + model_budget.likely_step_inputs_microusd(paid.price)
        return float(model_budget.usd(likely))

    def month_spent_usd(self) -> float | None:
        """This month's cloud spend, settled and reserved; None when no cloud model is used."""
        if self._paid() is None:
            return None
        return float(model_budget.month_spent_usd(self.conn))


def _real_library(
    conn: sqlite3.Connection, data_dir: Path, settings: Settings, *, extract: bool, reader: Provider | None
) -> Library:
    return DatabaseLibrary(conn, data_dir, settings, extract=extract, reader=reader)
