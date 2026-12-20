"""A stand-in model provider for the extraction tests: it records what it was sent and answers as told.

Never a network: every reply here is invented, written in the shape `model_draft.OUTPUT_SCHEMA` asks for.
"""

import json
import threading
from dataclasses import dataclass, field

from recipeasy.domain.extractor import DocumentRefusedError, ExtractionFailedError, ModelDocument, ModelReply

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

    def check(self, document: ModelDocument) -> None:
        if self.refuse is not None:
            raise DocumentRefusedError(self.refuse)

    def extract(self, document: ModelDocument) -> ModelReply:
        self.sent.append(document)
        self.started.set()
        if self.gate is not None:
            self.gate.wait(10)
        reply = self.replies.pop(0) if self.replies else ok()
        if isinstance(reply, Exception):
            raise reply
        return reply


def ok(text: str | None = None, **kwargs) -> ModelReply:
    return ModelReply(text=card() if text is None else text, stop='end', model='invented-model', **kwargs)


def unreachable() -> ExtractionFailedError:
    return ExtractionFailedError('unreachable', 'The model could not be reached; try again')
