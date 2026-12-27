"""The states of an import's background reading (#360), through the repository: claim, run, keep a reply, end.

Jobs are made through the real capture; invented content only.
"""

import pytest

from recipeasy import db, imports
from recipeasy.domain.errors import ImportReadingError
from recipeasy.domain.extractor import ExtractionFailedError, ModelDocument, ModelReply
from recipeasy.repositories import imports as imports_repo
from recipeasy.services import import_capture, model_budget, model_extraction, reading_jobs


@pytest.fixture
def conn(data_dir):
    connection = db.open_database(data_dir)
    yield connection
    connection.close()


@pytest.fixture
def job_id(conn, data_dir):
    return import_capture.capture_text(conn, data_dir, 'Invented honey cake\n\nIngredients\n200 g flour\n3 eggs\n')


def state(conn, job_id):
    return imports_repo.get_reading(conn, job_id).state


def test_a_reading_goes_queued_running_done(conn, job_id):
    assert state(conn, job_id) is None
    assert imports_repo.claim_reading(conn, job_id, 'ollama', replace=True, retry=False)
    reading = imports_repo.get_reading(conn, job_id)
    assert (reading.state, reading.provider, reading.replace, reading.finished_at) == ('queued', 'ollama', True, None)
    assert reading.started_at is not None
    assert imports_repo.start_reading(conn, job_id)
    assert state(conn, job_id) == 'running'
    with db.transaction(conn):
        imports_repo.finish_reading(conn, job_id)
    reading = imports_repo.get_reading(conn, job_id)
    assert (reading.state, reading.error) == ('done', None)
    assert imports_repo.kept_replies(conn, job_id) == {}
    assert reading.finished_at is not None


def test_one_reading_per_import_a_second_claim_finds_it_queued_or_running(conn, job_id):
    assert imports_repo.claim_reading(conn, job_id, 'ollama', replace=False, retry=False)
    assert not imports_repo.claim_reading(conn, job_id, 'anthropic', replace=False, retry=False)
    imports_repo.start_reading(conn, job_id)
    assert not imports_repo.claim_reading(conn, job_id, 'anthropic', replace=False, retry=False)
    assert imports_repo.get_reading(conn, job_id).provider == 'ollama'  # the first one's, untouched


def test_a_claim_after_one_ended_starts_afresh_and_only_a_retry_keeps_its_replies(conn, job_id):
    imports_repo.claim_reading(conn, job_id, 'anthropic', replace=False, retry=False)
    imports_repo.start_reading(conn, job_id)
    imports_repo.keep_reply(conn, job_id, 'a' * 64, {'text': '{}'})
    imports_repo.fail_reading(conn, job_id, 'failed', 'Invented failure')
    assert imports_repo.claim_reading(conn, job_id, 'anthropic', replace=False, retry=False)
    # Claimed afresh: its replies are let go, and its error.
    reading = imports_repo.get_reading(conn, job_id)
    assert (reading.state, reading.error, reading.error_code) == ('queued', None, None)
    assert imports_repo.kept_replies(conn, job_id) == {}

    imports_repo.start_reading(conn, job_id)
    imports_repo.keep_reply(conn, job_id, 'b' * 64, {'text': '{}'})
    imports_repo.fail_reading(conn, job_id, 'failed', 'Invented failure')
    assert imports_repo.claim_reading(conn, job_id, 'anthropic', replace=False, retry=True)
    assert imports_repo.kept_replies(conn, job_id) == {'b' * 64: {'text': '{}'}}


def test_only_a_failed_reading_may_be_claimed_to_retry(conn, job_id):
    assert not imports_repo.claim_reading(conn, job_id, 'ollama', replace=False, retry=True)  # none ran
    imports_repo.claim_reading(conn, job_id, 'ollama', replace=False, retry=False)
    imports_repo.start_reading(conn, job_id)
    with db.transaction(conn):
        imports_repo.finish_reading(conn, job_id)
    assert not imports_repo.claim_reading(conn, job_id, 'ollama', replace=False, retry=True)  # it ended well


def test_a_reading_stopped_meanwhile_is_not_finished_and_its_store_is_refused(conn, job_id):
    imports_repo.claim_reading(conn, job_id, 'ollama', replace=False, retry=False)
    imports_repo.start_reading(conn, job_id)
    assert imports_repo.interrupt_readings(conn, 'interrupted', 'Invented stop') == 1
    with pytest.raises(imports_repo.ReadingStoppedError), db.transaction(conn):
        imports_repo.finish_reading(conn, job_id)
    reading = imports_repo.get_reading(conn, job_id)
    assert (reading.state, reading.error_code, reading.error) == ('failed', 'interrupted', 'Invented stop')
    assert not imports_repo.start_reading(conn, job_id)  # a queued one stopped never runs either


def test_a_failure_is_kept_cleaned_and_cut_to_its_columns(conn, job_id):
    imports_repo.claim_reading(conn, job_id, 'ollama', replace=False, retry=False)
    imports_repo.fail_reading(conn, job_id, 'x' * 60, 'Invented\u202e failure ' + 'y' * 2000)
    reading = imports_repo.get_reading(conn, job_id)
    assert reading.error_code == 'x' * 40
    assert len(reading.error) == 1000 and '\u202e' not in reading.error
    assert not imports_repo.fail_reading(conn, job_id, 'failed', 'again')  # it already ended


def test_while_queued_or_running_the_cooks_writes_are_refused(conn, job_id, data_dir):
    imports_repo.claim_reading(conn, job_id, 'ollama', replace=False, retry=False)
    draft = imports_repo.get_job(conn, job_id).draft
    for write in (
        lambda: imports_repo.update_draft(conn, job_id, draft),
        lambda: imports_repo.discard_job(conn, job_id),
        lambda: imports_repo.set_photo(conn, job_id, None),
        lambda: imports_repo.check_in_review(conn, job_id),
    ):
        with pytest.raises(ImportReadingError):
            write()
    imports_repo.start_reading(conn, job_id)
    with pytest.raises(ImportReadingError):
        imports_repo.discard_job(conn, job_id)
    imports_repo.fail_reading(conn, job_id, 'failed', 'Invented failure')
    assert imports_repo.discard_job(conn, job_id).original is not None  # once it failed, it can go


def test_kept_replies_are_the_same_request_only(conn, job_id):
    imports_repo.claim_reading(conn, job_id, 'ollama', replace=False, retry=False)
    imports_repo.start_reading(conn, job_id)
    kept = model_extraction.KeptReplies(conn, job_id)

    class Reader:
        provider, model, text_model = 'ollama', 'invented:7b', None

    document = ModelDocument('text', 'text/plain', text='<document>Invented</document>')
    reply = ModelReply(text='{"recipes": []}', stop='end', model='invented:7b', translated_by=('invented:12b',))
    kept.put(Reader(), document, reply)

    again = model_extraction.KeptReplies(conn, job_id)  # read back from the import
    assert again.get(Reader(), document) == reply
    assert again.get(Reader(), ModelDocument('text', 'text/plain', text='<document>Other</document>')) is None
    assert again.get(Reader(), ModelDocument('text', 'text/plain', text=document.text, translate=True)) is None
    other = type('Other', (), {'provider': 'ollama', 'model': 'invented:3b', 'text_model': None})()
    assert again.get(other, document) is None


class Reader:
    provider, model, text_model = 'anthropic', 'invented-model-1', None


def test_a_retry_is_free_only_when_every_reply_it_needs_is_kept_for_the_same_reader_and_prompt(conn, job_id):
    imports_repo.claim_reading(conn, job_id, 'anthropic', replace=False, retry=False)
    imports_repo.start_reading(conn, job_id)
    kept = model_extraction.KeptReplies(conn, job_id)
    sends = model_extraction.KeptReplies.retry_sends
    parts = [ModelDocument('pdf', 'application/pdf', data=bytes([n]) * 8, translate=True) for n in (1, 2)]
    reply = ModelReply(text='{"recipes": []}', stop='end', model='invented-model-1')
    assert sends(imports_repo.kept_replies(conn, job_id), Reader(), True) == 'original'  # nothing planned

    kept.plan(Reader(), True, parts)
    kept.put(Reader(), parts[0], reply)
    assert sends(imports_repo.kept_replies(conn, job_id), Reader(), True) == 'original'  # a part not answered
    kept.put(Reader(), parts[1], reply)
    assert sends(imports_repo.kept_replies(conn, job_id), Reader(), True) == 'steps'  # the step question is left
    kept.steps_asked()
    replies = imports_repo.kept_replies(conn, job_id)
    assert sends(replies, Reader(), True) == 'nothing'
    # Asked otherwise now, the kept replies are not this request's: it is sent again.
    assert sends(replies, Reader(), False) == 'original'  # translating turned off
    other = type('Other', (), {'provider': 'anthropic', 'model': 'invented-model-2', 'text_model': None})()
    assert sends(replies, other, True) == 'original'  # another model chosen


@pytest.mark.parametrize(
    ('exc', 'code'),
    [
        (model_budget.BudgetExceededError('over'), 'over_budget'),
        (model_budget.OverLimitError('over'), 'over_import_cap'),
        (ExtractionFailedError('unreachable', 'gone'), 'model_unreachable'),
        (ExtractionFailedError('busy', 'busy'), 'model_busy'),
        (model_extraction.ChangedError('changed'), 'changed'),
        (model_extraction.ExtractionRunningError('running'), 'extraction_running'),
    ],
)
def test_a_failure_keeps_the_code_the_request_would_have_answered(exc, code):
    assert reading_jobs.failure_of(exc) == (code, str(exc))


def test_a_fault_on_the_server_keeps_its_own_words_never_the_exceptions():
    fault = ValueError('the reply said: invented secret')
    assert reading_jobs.failure_of(fault) == ('failed', reading_jobs.FAILED_TEXT)


def test_capture_leaves_no_reading(conn, job_id, data_dir):
    assert imports.locate(data_dir, imports_repo.get_job(conn, job_id).original_path) is not None
    assert imports_repo.get_job(conn, job_id).reading == imports_repo.Reading()
