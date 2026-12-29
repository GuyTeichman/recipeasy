"""A stand-in model provider for the extraction tests: it records what it was sent and answers as told.

Never a network: every reply here is invented, written in the shape `model_draft.OUTPUT_SCHEMA` asks for.
"""

import io
import json
import threading
from dataclasses import dataclass, field
from fractions import Fraction

from pypdf import PdfReader

from recipeasy.domain import step_input_reading, tag_suggestion
from recipeasy.domain.extractor import DocumentRefusedError, ExtractionFailedError, ModelDocument, ModelReply, Price
from recipeasy.services.readers import Reader, Readers

CARD = {
    'kind': 'recipe',
    'variant_of': None,
    'title': 'Invented honey cake',
    'description': None,
    'yield_text': None,
    'servings_text': 'Serves 6',
    'work_time_min': 15,
    'total_time_min': 60,
    'tin_size': None,
    'ingredient_groups': [{'label': None, 'lines': ['200 g flour', '3 eggs', '100 g honey']}],
    'steps': ['Whisk the eggs and honey until pale.', 'Fold in the flour and bake for 40 minutes.'],
    'notes': None,
    'changes': [],
    'starts_before_document': False,
    'continues_after_document': False,
    'unsure': ['ingredient_groups.0.lines.2'],
}
NO_RECIPE = '{"recipes": []}'


def card(**changes) -> str:
    """A reply holding the invented card alone, as JSON text, with `changes` applied to it."""
    return recipes(CARD | changes)


def step_photo(box: dict, step: int, *, best_guess: bool = False) -> dict:
    """A step's photo as a reply gives it (#310): `box` is a dish photo's, whose six numbers go in one list."""
    numbers = [box[name] for name in ('width', 'height', 'left', 'top', 'right', 'bottom')]
    return {'step': step, 'best_guess': best_guess, 'page': box['page'], 'box': numbers}


def recipes(*found: dict) -> str:
    """A reply holding these recipes, as JSON text."""
    return json.dumps({'recipes': list(found)}, ensure_ascii=False)


@dataclass
class FakeExtractor:
    """Answers each extract with the next of `replies` (a ModelReply, or an exception to raise)."""

    replies: list = field(default_factory=list)
    provider: str = 'anthropic'
    model: str = 'invented-model'
    local: bool = False
    refuse: str | None = None
    sent: list[ModelDocument] = field(default_factory=list)
    # Set to hold extract() until released, to test what happens while one runs.
    gate: threading.Event | None = None
    started: threading.Event = field(default_factory=threading.Event)
    # A paid provider's side (local=False): $1 in / $5 out per million tokens, no fallback, and the input it counts.
    price: Price = field(default_factory=lambda: Price(Fraction(1), Fraction(5)))
    fallback_price: Price | None = None
    input_tokens: int = 1000
    counted: list[ModelDocument] = field(default_factory=list)
    # A real PDF can be counted by its pages instead: so many tokens a page, and refused (as the API refuses a PDF
    # over its page limit) above `count_page_limit` pages.
    tokens_per_page: int | None = None
    count_page_limit: int | None = None
    max_pdf_pages: int = 100
    # The most PDF bytes one request may carry (Claude's 32 MB request, base64); None for no limit.
    max_pdf_bytes: int | None = None
    max_scan_pages: int = 10  # a local provider's side (local=True)
    # The step inputs asked of the model over a draft it read (#484): answered from these, apart from `replies`, and
    # recorded in `asked`; with none left, with no step's inputs, at no cost.
    step_replies: list = field(default_factory=list)
    asked: list[ModelDocument] = field(default_factory=list)

    def count_input_tokens(self, document: ModelDocument) -> int:
        if step_input_reading.is_task(document.task):
            return self.input_tokens  # counted as any call is; `counted` keeps the readings'
        self.counted.append(document)
        if self.tokens_per_page is None or document.kind != 'pdf':
            return self.input_tokens
        reader = PdfReader(io.BytesIO(document.data))
        if reader.is_encrypted:
            raise ExtractionFailedError('failed', 'The model refused the request (HTTP 400): encrypted')
        pages = len(reader.pages)
        if self.count_page_limit is not None and pages > self.count_page_limit:
            raise ExtractionFailedError('failed', f'The model refused the request (HTTP 400): {pages} pages')
        return pages * self.tokens_per_page

    def check(self, document: ModelDocument) -> None:
        if self.refuse is not None:
            raise DocumentRefusedError(self.refuse)
        if self.max_pdf_bytes is not None and document.kind == 'pdf' and document.size > self.max_pdf_bytes:
            raise DocumentRefusedError(f'the PDF is over {self.max_pdf_bytes} bytes')

    def extract(self, document: ModelDocument) -> ModelReply:
        if step_input_reading.is_task(document.task):
            self.asked.append(document)
            reply = self.step_replies.pop(0) if self.step_replies else no_step_inputs()
            if isinstance(reply, Exception):
                raise reply
            return reply
        self.sent.append(document)
        self.started.set()
        if self.gate is not None:
            self.gate.wait(10)
        reply = self.replies.pop(0) if self.replies else ok()
        if isinstance(reply, Exception):
            raise reply
        return reply


class OnlyReader(Readers):
    """The app's readers with a fake in one's place, the default; the other, if given, stands for the other one."""

    def __init__(self, *extractors) -> None:
        self.extractors = extractors

    off = property(lambda self: not self.extractors)

    def default(self, conn):
        return self.extractors[0].provider if self.extractors else None

    def describe(self, conn):
        if not self.extractors:
            return None
        first = self.extractors[0]
        return Reader(first.provider, first.model, getattr(first, 'text_model', None), default=True)

    def get(self, conn, provider=None):
        if provider is None or len(self.extractors) < 2:  # one alone stands for whichever is asked for
            return self.extractors[0] if self.extractors else None
        return next(extractor for extractor in self.extractors if extractor.provider == provider)

    def all(self, conn, *, fresh=False):
        return [
            Reader(extractor.provider, extractor.model, None, default=n == 0)
            for n, extractor in enumerate(self.extractors)
        ]


def ok(text: str | None = None, **kwargs) -> ModelReply:
    return ModelReply(text=card() if text is None else text, stop='end', model='invented-model', **kwargs)


def no_step_inputs() -> ModelReply:
    """The step inputs a model read in no step (#484), at no cost: the rules' suggestions stand."""
    text = json.dumps({'steps': [], 'unused': []})
    return ModelReply(text=text, stop='end', model='invented-model', input_tokens=0, output_tokens=0)


def unreachable() -> ExtractionFailedError:
    return ExtractionFailedError('unreachable', 'The model could not be reached; try again')


def translated(*found: dict, language: str | None) -> str:
    """A translating reading's reply (#294): these recipes, and the language it says it translated from."""
    return json.dumps({'recipes': list(found), 'source_language': language}, ensure_ascii=False)


def tag_document(document: ModelDocument) -> dict:
    """What a type-tag call sent (#288): its tags as [number, name, above] and its recipes as [number, title, names]."""
    return json.loads(document.text.removeprefix('<document>\n').removesuffix('\n</document>'))


def tags_reply(document: ModelDocument, by_title: dict[str, list[str]], **kwargs) -> ModelReply:
    """The reply giving these tags, by name, to these recipes, by title, with the numbers `document` gave them; a
    recipe sent but not named gets none."""
    sent = tag_document(document)
    tag = {name: n for n, name, _ in sent['tags']}
    suggestions = [
        {'recipe': n, 'tags': [tag[name] for name in by_title.get(title, [])]} for n, title, _ in sent['recipes']
    ]
    return ok(json.dumps({'suggestions': suggestions}), **kwargs)


@dataclass
class TagModel(FakeExtractor):
    """A model asked for type tags in calls one after another: it answers each with `tags` (tag names by recipe title).

    `holds`: a call's number (from 1) to an event it waits on before answering; `reached` gets that call's number's
    event set as it starts. `instead`: a call's number to what it gives instead, a ModelReply or an exception raised.
    Anything else it is asked (an import's reading) it answers as `FakeExtractor` does, not counted in `calls`.
    """

    tags: dict = field(default_factory=dict)
    holds: dict = field(default_factory=dict)
    reached: dict = field(default_factory=dict)
    instead: dict = field(default_factory=dict)
    calls: int = 0
    output_tokens: int = 100

    def reach(self, n: int) -> threading.Event:
        """The event set as call `n` starts."""
        return self.reached.setdefault(n, threading.Event())

    def extract(self, document: ModelDocument) -> ModelReply:
        if document.task != tag_suggestion.TASK:
            return super().extract(document)
        self.calls += 1
        n = self.calls
        self.sent.append(document)
        self.started.set()
        self.reach(n).set()
        if n in self.holds:
            assert self.holds[n].wait(10), f'call {n} was held for good'
        if n in self.instead:
            given = self.instead[n]
            if isinstance(given, Exception):
                raise given
            return given
        return tags_reply(document, self.tags, input_tokens=self.input_tokens, output_tokens=self.output_tokens)
