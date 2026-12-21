"""The batch import's run (#45): resume, dedupe, a cap stop, failures that don't stop it, and the dry run.

The library here is a fake that keeps jobs in memory, so the run's own decisions are tested alone; the real
services under it are covered in test_batch_cli.py. Every file and URL is invented.
"""

import hashlib

from recipeasy import batch_import
from recipeasy.batch_import import Extraction, Item, JobState, StopRun


class FakeLibrary(batch_import.Library):
    """Jobs in memory. A page whose URL holds 'recipe' has recipe data; a file starting 'TWO' holds two recipes."""

    def __init__(self, *, cap_usd=1.0, cost_usd=0.4):
        self.jobs: dict[str, dict] = {}
        self.cap_usd, self.cost_usd, self.spent_usd = cap_usd, cost_usd, 0.0
        self.calls: list[tuple[str, str]] = []

    def _state(self, job_id):
        job = self.jobs[job_id]
        return JobState(job_id, job['draft'], job['model_tried'])

    def _find(self, key, value):
        return next((self._state(i) for i, job in self.jobs.items() if job[key] == value), None)

    def job_for_url(self, url):
        return self._find('url', url)

    def job_for_file(self, sha256):
        return self._find('sha256', sha256)

    def job(self, job_id):
        return self._state(job_id)

    def _new(self, **fields):
        job_id = f'job-{len(self.jobs) + 1}'
        self.jobs[job_id] = {'url': None, 'sha256': None, 'draft': False, 'model_tried': False, **fields}
        return job_id

    def capture_file(self, data, name):
        self.calls.append(('capture_file', name))
        if data.startswith(b'BAD'):
            raise ValueError('the file is not a PDF, JPEG, PNG or WebP image')
        return self._new(sha256=hashlib.sha256(data).hexdigest(), data=data)

    def capture_url(self, url):
        self.calls.append(('capture_url', url))
        if 'private' in url:
            raise ValueError('the address is not public')
        job_id = self._new(url=url, draft='recipe' in url)
        if 'ctrl-c' in url:  # stopped while its photo was fetched, after the job was stored
            raise batch_import.CaptureInterrupted(job_id)
        return job_id

    def extract(self, job_id):
        self.calls.append(('extract', job_id))
        if self.spent_usd + self.cost_usd > self.cap_usd:
            raise StopRun(f'the monthly cap of ${self.cap_usd:.2f} is reached')
        self.spent_usd += self.cost_usd
        job = self.jobs[job_id]
        job['model_tried'] = True
        if job.get('data', b'').startswith(b'NONE'):
            return Extraction([], 'the model found no recipe in this file')
        job['draft'] = True
        if job.get('data', b'').startswith(b'TWO'):
            return Extraction([job_id, self._new(draft=True, model_tried=True)])
        return Extraction([job_id])

    def estimate_file_usd(self, data):
        return 0.25

    def month_spent_usd(self):
        return self.spent_usd


def files(tmp_path, **contents):
    paths = {}
    for name, data in contents.items():
        path = tmp_path / f'{name}.pdf'
        path.write_bytes(data)
        paths[name] = Item('file', str(path))
    return paths


def results(report):
    return [(o.item.source.rsplit('\\', 1)[-1].rsplit('/', 1)[-1], o.result, o.detail) for o in report.outcomes]


def test_without_extract_files_are_captured_to_wait_and_pages_drafted_by_their_recipe_data(tmp_path):
    f = files(tmp_path, card=b'%PDF-card')
    items = [f['card'], Item('url', 'https://cakes.example/recipe/lemon'), Item('url', 'https://cakes.example/blog')]
    library = FakeLibrary()

    report = batch_import.run(items, library, extract=False, dry_run=False)

    assert results(report) == [
        ('card.pdf', 'waiting', 'captured; waiting for extraction'),
        ('lemon', 'drafted', 'drafted from its recipe data'),
        ('blog', 'waiting', 'no recipe data on the page; waiting for extraction'),
    ]
    assert report.drafts == 1
    assert not any(call[0] == 'extract' for call in library.calls)


def test_with_extract_the_model_reads_only_what_the_free_paths_could_not(tmp_path):
    f = files(tmp_path, card=b'%PDF-card', pair=b'TWO-recipes')
    items = [f['card'], f['pair'], Item('url', 'https://cakes.example/recipe/lemon'), Item('url', 'https://x.example/')]
    library = FakeLibrary(cap_usd=10)

    report = batch_import.run(items, library, extract=True, dry_run=False)

    assert results(report) == [
        ('card.pdf', 'drafted', 'drafted by the model'),
        ('pair.pdf', 'drafted', '2 drafts by the model'),
        ('lemon', 'drafted', 'drafted from its recipe data'),
        ('', 'drafted', 'drafted by the model'),
    ]
    assert report.drafts == 5
    assert [c for c in library.calls if c[0] == 'extract'] == [('extract', 'job-1'), ('extract', 'job-2'),
                                                                 ('extract', 'job-5')]  # fmt: skip


def test_a_second_run_skips_everything_already_imported(tmp_path):
    f = files(tmp_path, card=b'%PDF-card')
    items = [f['card'], Item('url', 'https://cakes.example/recipe/lemon')]
    library = FakeLibrary()
    batch_import.run(items, library, extract=True, dry_run=False)
    library.calls.clear()

    report = batch_import.run(items, library, extract=True, dry_run=False)

    assert results(report) == [
        ('card.pdf', 'skipped', 'already imported'),
        ('lemon', 'skipped', 'already imported'),
    ]
    assert library.calls == []
    assert len(library.jobs) == 2


def test_the_same_file_twice_in_one_run_is_imported_once(tmp_path):
    (tmp_path / 'a').mkdir()
    (tmp_path / 'a' / 'card.pdf').write_bytes(b'%PDF-same')
    (tmp_path / 'b.pdf').write_bytes(b'%PDF-same')
    library = FakeLibrary()

    report = batch_import.run(batch_import.folder_items(tmp_path).items, library, extract=False, dry_run=False)

    assert results(report) == [
        ('b.pdf', 'waiting', 'captured; waiting for extraction'),
        ('card.pdf', 'skipped', 'already imported, waiting for extraction'),
    ]
    assert len(library.jobs) == 1


def test_a_job_captured_earlier_is_extracted_on_a_later_run_with_extract_without_capturing_again(tmp_path):
    f = files(tmp_path, card=b'%PDF-card')
    library = FakeLibrary()
    batch_import.run([f['card']], library, extract=False, dry_run=False)
    library.calls.clear()

    report = batch_import.run([f['card']], library, extract=True, dry_run=False)

    assert results(report) == [('card.pdf', 'drafted', 'drafted by the model')]
    assert library.calls == [('extract', 'job-1')]


def test_a_file_the_model_found_nothing_in_is_never_sent_again(tmp_path):
    f = files(tmp_path, blank=b'NONE-here')
    library = FakeLibrary()
    first = batch_import.run([f['blank']], library, extract=True, dry_run=False)
    library.calls.clear()

    again = batch_import.run([f['blank']], library, extract=True, dry_run=False)

    assert results(first) == [('blank.pdf', 'waiting', 'the model found no recipe in this file')]
    assert results(again) == [('blank.pdf', 'skipped', 'already imported; the model found no recipe in it')]
    assert library.calls == []
    assert library.spent_usd == 0.4


def test_reaching_the_cap_stops_cleanly_and_a_later_run_resumes_where_it_stopped(tmp_path):
    f = files(tmp_path, a=b'%PDF-a', b=b'%PDF-b', c=b'%PDF-c')
    items = [f['a'], f['b'], f['c']]
    library = FakeLibrary(cap_usd=1.0, cost_usd=0.4)  # room for two

    report = batch_import.run(items, library, extract=True, dry_run=False)

    stop = 'the monthly cap of $1.00 is reached'
    assert results(report) == [
        ('a.pdf', 'drafted', 'drafted by the model'),
        ('b.pdf', 'drafted', 'drafted by the model'),
        ('c.pdf', 'not_reached', stop),
    ]
    assert report.stopped == stop
    # c was captured before the cap refused its extraction; after the cap stop nothing more is called.
    assert library.calls[-2:] == [('capture_file', 'c.pdf'), ('extract', 'job-3')]

    library.cap_usd = 2.0  # next month, or a raised cap
    library.calls.clear()
    resumed = batch_import.run(items, library, extract=True, dry_run=False)

    assert results(resumed) == [
        ('a.pdf', 'skipped', 'already imported'),
        ('b.pdf', 'skipped', 'already imported'),
        ('c.pdf', 'drafted', 'drafted by the model'),
    ]
    assert library.calls == [('extract', 'job-3')]


def test_after_a_stop_no_further_item_is_touched(tmp_path):
    f = files(tmp_path, a=b'%PDF-a', b=b'%PDF-b')
    library = FakeLibrary(cap_usd=0.1)

    report = batch_import.run([f['a'], f['b'], Item('url', 'https://x.example/')], library, extract=True,
                              dry_run=False)  # fmt: skip

    assert [o.result for o in report.outcomes] == ['not_reached', 'not_reached', 'not_reached']
    assert library.calls == [('capture_file', 'a.pdf'), ('extract', 'job-1')]


def test_ctrl_c_after_a_capture_reports_the_item_as_captured_and_stops_the_run(tmp_path):
    library = FakeLibrary()
    items = [
        Item('url', 'https://cakes.example/ctrl-c-recipe'),  # has recipe data: drafted
        Item('url', 'https://cakes.example/later-recipe'),
    ]

    report = batch_import.run(items, library, extract=True, dry_run=False)

    assert report.stopped == 'interrupted'
    assert [(o.result, o.detail, o.job_ids) for o in report.outcomes] == [
        ('drafted', 'drafted from its recipe data', ('job-1',)),
        ('not_reached', 'interrupted', ()),
    ]
    assert report.drafts == 1


def test_ctrl_c_after_capturing_a_page_with_no_recipe_data_sends_nothing_and_a_rerun_extracts_it(tmp_path):
    library = FakeLibrary()
    stopped = Item('url', 'https://cakes.example/ctrl-c-blog')

    report = batch_import.run([stopped], library, extract=True, dry_run=False)

    assert report.stopped == 'interrupted'
    assert [(o.result, o.detail, o.job_ids) for o in report.outcomes] == [
        ('waiting', 'no recipe data on the page; waiting for extraction', ('job-1',)),
    ]
    assert ('extract', 'job-1') not in library.calls

    report = batch_import.run([stopped], library, extract=True, dry_run=False)  # Ctrl-C was the user's, not the page's
    assert report.stopped is None
    assert [(o.result, o.job_ids) for o in report.outcomes] == [('drafted', ('job-1',))]
    assert library.calls.count(('capture_url', 'https://cakes.example/ctrl-c-blog')) == 1


def test_a_failed_item_is_reported_and_the_run_goes_on(tmp_path):
    f = files(tmp_path, bad=b'BAD-bytes', good=b'%PDF-good')
    missing = Item('file', str(tmp_path / 'gone.pdf'))
    items = [f['bad'], Item('url', 'https://private.example/'), missing, f['good']]
    library = FakeLibrary()

    report = batch_import.run(items, library, extract=False, dry_run=False)

    outcomes = results(report)
    assert outcomes[0] == ('bad.pdf', 'failed', 'the file is not a PDF, JPEG, PNG or WebP image')
    assert outcomes[1] == ('', 'failed', 'the address is not public')
    assert outcomes[2][:2] == ('gone.pdf', 'failed')
    assert outcomes[3] == ('good.pdf', 'waiting', 'captured; waiting for extraction')
    assert report.stopped is None


def test_a_dry_run_lists_what_would_happen_and_its_estimate_and_changes_nothing(tmp_path):
    f = files(tmp_path, done=b'%PDF-done', new=b'%PDF-new', later=b'%PDF-later')
    library = FakeLibrary()
    batch_import.run([f['done']], library, extract=True, dry_run=False)  # imported and drafted
    batch_import.run([f['later']], library, extract=False, dry_run=False)  # captured, waiting
    library.calls.clear()
    before = dict(library.jobs)

    items = [f['done'], f['new'], f['later'], Item('url', 'https://cakes.example/blog')]
    report = batch_import.run(items, library, extract=True, dry_run=True)

    assert results(report) == [
        ('done.pdf', 'skipped', 'already imported'),
        ('new.pdf', 'planned', 'would capture the file and have the model read it'),
        ('later.pdf', 'planned', 'would have the model read the import already captured'),
        ('blog', 'planned', 'would fetch the page; the model reads it only if it holds no recipe data'),
    ]
    assert [o.estimate_usd for o in report.outcomes] == [0.0, 0.25, 0.25, 0.0]
    assert library.calls == []
    assert library.jobs == before


def test_a_dry_run_without_extract_estimates_nothing(tmp_path):
    f = files(tmp_path, new=b'%PDF-new')
    report = batch_import.run([f['new'], Item('url', 'https://x.example/')], FakeLibrary(), extract=False,
                              dry_run=True)  # fmt: skip
    assert results(report) == [
        ('new.pdf', 'planned', 'would capture the file, to extract later'),
        ('', 'planned', 'would fetch the page'),
    ]
    assert [o.estimate_usd for o in report.outcomes] == [0.0, 0.0]
