"""The import review, as a cook works it (#376): each line is shown read, and its inputs open when asked."""

import time

from playwright.sync_api import Locator, Page

READ_TIMEOUT_S = 20


def line(page: Page, number: int) -> Locator:
    return page.get_by_role('listitem', name=f'Ingredient {number}', exact=True)


def edit_line(page: Page, number: int) -> Locator:
    """Open a line's inputs; the line."""
    line(page, number).get_by_role('button', name=f'Edit line {number}: ').click()
    return line(page, number)


def read_with_model(server, job_id: str, query: str = 'reader=ollama') -> dict:
    """Have the model read an import through the API, as a background job (#360): 202, then its state polled until it
    ends. The import as that reading left it."""
    started = server.api.post(f'/api/imports/{job_id}/extract?{query}')
    assert started.status_code == 202, started.text
    deadline = time.monotonic() + READ_TIMEOUT_S
    while server.api.get(f'/api/imports/{job_id}/reading').json()['state'] in ('queued', 'running'):
        assert time.monotonic() < deadline, 'the reading did not end'
        time.sleep(0.1)
    job = server.api.get(f'/api/imports/{job_id}').json()
    assert job['reading']['state'] == 'done', job['reading']
    return job
