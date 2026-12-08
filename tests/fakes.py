"""Test doubles for the AI and the mail (kept out of the production modules)."""
from typing import TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class FakeLLM:
    """Test double: replies are consumed in order per schema; Exceptions are raised."""

    def __init__(self, replies: dict[type, list[BaseModel | Exception]]):
        self.replies = {k: list(v) for k, v in replies.items()}
        self.calls: list[tuple[type, str, str]] = []

    def ask(self, *, system: str, user: str, schema: type[T], audit_id: str) -> T:
        self.calls.append((schema, system, user))
        queue = self.replies.get(schema)
        if not queue:
            raise AssertionError(f"FakeLLM has no reply left for {schema.__name__}")
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item  # type: ignore[return-value]


class FakeMailer:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    def send(self, *, to, subject, text, attachments=()):
        self.sent.append(
            {"to": to, "subject": subject, "text": text, "attachments": list(attachments)}
        )
