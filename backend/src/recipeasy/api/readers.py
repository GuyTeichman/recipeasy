"""REST endpoints for the models that read imports and suggest tags (#442): what each is, and which is the default."""

from typing import Annotated, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from recipeasy.api.auth import Owner
from recipeasy.api.deps import Connection
from recipeasy.api.errors import CodedError, CodedMessage
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.services.readers import Readers

router = APIRouter(prefix='/api/readers', tags=['imports'])

ReaderName = Literal['anthropic', 'ollama']
ModelName = Annotated[str, Field(min_length=1, max_length=200)]


class ReaderOut(BaseModel):
    """One of the two readers: Claude, or the models on this PC."""

    provider: ReaderName
    model: str = Field(description='The model that reads; on this PC, the one that reads pictures')
    text_model: str | None = Field(
        description='On this PC, the model that reads and translates text (perhaps the same); null for Claude'
    )
    local: bool = Field(description='True: runs on this machine, so nothing leaves it and nothing is charged')
    default: bool = Field(description='Used unless another is chosen for a reading')
    problem: str | None = Field(description='Why it cannot be used now, in plain words; null if it can')
    picture_problem: str | None = Field(
        description='Why it cannot read pictures and scans now, though it reads text and suggests tags; null if it can'
    )
    note: str | None = Field(description='What is not as set up, though it can be used; null if nothing')


class InstalledModelOut(BaseModel):
    """A model Ollama has on this PC."""

    name: str
    size_gb: float | None = Field(
        description='Its size as Ollama gives it, in GB (10^9 bytes): at least the memory it needs, '
        "the graphics card's and RAM together. Null if Ollama does not say"
    )


class ReadersOut(BaseModel):
    """The readers there are, the default first; none when model extraction is off."""

    readers: list[ReaderOut]
    installed: list[InstalledModelOut] | None = Field(
        description='The models Ollama on this PC has, by name; null when it does not answer, or when off'
    )


class ReadersIn(BaseModel):
    """What to change of the default reader and the models on this PC: what is left out stays as it is now, whatever
    the page last saw. The server's own value, sent back, is stored as no choice."""

    model_config = ConfigDict(extra='forbid')

    reader: ReaderName | None = None
    image_model: ModelName | None = None
    text_model: ModelName | None = None


def _out(readers: Readers, conn: Connection, *, fresh: bool = False) -> ReadersOut:
    found = readers.all(conn, fresh=fresh)
    installed = next((reader.installed for reader in found if reader.installed is not None), None)
    return ReadersOut(
        readers=[
            ReaderOut(
                provider=reader.provider,
                model=reader.model,
                text_model=reader.text_model,
                local=reader.local,
                default=reader.default,
                problem=reader.problem,
                picture_problem=reader.picture_problem,
                note=reader.note,
            )
            for reader in found
        ],
        installed=None
        if installed is None
        else [
            InstalledModelOut(name=name, size_gb=None if size is None else round(size / 1e9, 1))
            for name, size in sorted(installed.items())
        ],
    )


@router.get('', dependencies=[Owner])
def list_readers(request: Request, conn: Connection, fresh: bool = False) -> ReadersOut:
    """Which models can read, and why one cannot. Nothing is sent to read and nothing is charged.

    Claude is checked for credentials on this server, and Ollama is asked, on this machine only, which models it has.
    What was found holds for 30 seconds unless `fresh`.
    """
    return _out(request.app.state.readers, conn, fresh=fresh)


@router.put(
    '',
    dependencies=[Owner],
    responses={503: {'model': CodedMessage, 'description': '`extraction_off`: no model is set up on the server'}},
)
def put_readers(request: Request, conn: Connection, body: ReadersIn) -> ReadersOut:
    """Choose the default reader and the models on this PC, for later readings. 422 for a model not installed.

    A model already in use may stay although it is not installed, so that the default can be changed meanwhile.
    """
    readers: Readers = request.app.state.readers
    if readers.off:
        raise CodedError(503, 'extraction_off', 'Model extraction is off: set RECIPEASY_EXTRACT_PROVIDER to turn it on')
    missing = readers.choose(conn, reader=body.reader, image_model=body.image_model, text_model=body.text_model)
    if missing is not None:
        field, model = missing
        raise InvalidFieldError((field,), f'{model} is not among the models on this PC')
    return _out(readers, conn)
