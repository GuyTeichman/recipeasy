"""The most a request may send, for every route that sets no limit of its own (uploads do, with `max_body_size`)."""

from fastapi.responses import JSONResponse
from starlette.datastructures import Headers
from starlette.middleware.body_limit import MAX_BODY_SIZE_SCOPE_KEY, RequestBodyLimitMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# These bodies are JSON, read whole into memory. The largest the app sends is a draft: 200 steps of 10,000
# characters and 500 lines, about 4 MB in Hebrew; a recipe's steps hold half that (#365).
MAX_BODY_BYTES = 16 * 1024 * 1024


class DefaultBodyLimit:
    """Refuse a body over MAX_BODY_BYTES with a 413, by its Content-Length or while it streams in.

    A route's own `max_body_size` replaces the limit. (FastAPI's app-wide `max_body_size` would do the same but for
    the answer, which is plain text for a Content-Length too large; the API's errors are JSON.)
    """

    def __init__(self, app: ASGIApp) -> None:
        self.limit = MAX_BODY_BYTES
        self.app = RequestBodyLimitMiddleware(app, max_body_size=self.limit)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        replaced = False

        async def send_json(message: Message) -> None:
            nonlocal replaced
            if message['type'] == 'http.response.start':
                replaced = (
                    message['status'] == 413
                    and Headers(raw=message['headers']).get('content-type', '').startswith('text/plain')
                    # Not an upload route's refusal: the web app reads that plain text as "the file is too large".
                    and scope.get(MAX_BODY_SIZE_SCOPE_KEY) == self.limit
                )
                if replaced:
                    await JSONResponse(status_code=413, content={'detail': 'Content Too Large'})(scope, receive, send)
            if not replaced:
                await send(message)

        await self.app(scope, receive, send_json)
