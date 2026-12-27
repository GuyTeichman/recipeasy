"""Reading an import with a model through the API (#360): the request answers 202, the reading runs in the background.

The helpers start one and wait for it the way a test can (the app's own thread), then read what it left.
"""

WAIT_S = 30


def finish(client) -> None:
    """Wait until the reading started last has ended."""
    assert client.app.state.readings.wait(WAIT_S), 'the reading did not end'


def start(client, path: str, params: dict | None = None, *, status: int = 202) -> dict:
    """POST `path` (`/api/imports/{id}/extract?reader=...`, or `.../extract/retry`); its answer, checked."""
    response = client.post(path, params=params)
    assert response.status_code == status, response.text
    return response.json()


def read(client, path: str, params: dict | None = None, *, state: str = 'done') -> dict:
    """Start a reading at `path` and wait for it: the import as it is then, its reading checked to be in `state`."""
    start(client, path, params)
    finish(client)
    job_id = path.split('/api/imports/')[1].split('/')[0]
    job = client.get(f'/api/imports/{job_id}').json()
    assert job['reading']['state'] == state, job['reading']
    return job


def failed(client, path: str, params: dict | None = None) -> dict:
    """Start a reading at `path` that is to fail: its reading once it has, with `error` and `error_code`."""
    return read(client, path, params, state='failed')['reading']


# What a failed reading's code was answered with when the reading ran inside its request, before #360.
STATUS_BEFORE = {
    'over_budget': 402,
    'over_import_cap': 422,
    'document_refused': 422,
    'model_unreachable': 502,
    'model_auth': 502,
    'model_failed': 502,
    'model_busy': 503,
    'not_found': 404,
    'failed': 500,
}
# Answered with no code of their own then.
UNCODED = ('not_found', 'conflict', 'newer_draft', 'failed')


class AsBefore:
    """A test client on which `POST .../extract` starts the reading, waits for it, and answers as the request did when
    it read inside it (#45): 200 with the import, or the failure's status and code. For the tests of what a reading
    makes of a reply, written before readings ran in the background (#360); the rest is the client as it is."""

    def __init__(self, client) -> None:
        self._client = client

    def __getattr__(self, name: str):
        return getattr(self._client, name)

    def post(self, url: str, *args, **kwargs):
        import httpx

        response = self._client.post(url, *args, **kwargs)
        path = url.split('?')[0]
        if response.status_code != 202 or not path.endswith('/extract'):
            return response
        finish(self._client)
        job_id = path.split('/api/imports/')[1].split('/')[0]
        job = self._client.get(f'/api/imports/{job_id}')
        if job.status_code == 404:  # gone meanwhile
            return job
        reading = job.json()['reading']
        if reading['state'] == 'done':
            return httpx.Response(200, json=job.json(), request=response.request)
        code = reading['error_code']
        body = {'detail': reading['error']} | ({} if code in UNCODED else {'code': code})
        return httpx.Response(STATUS_BEFORE.get(code, 409), json=body, request=response.request)
