"""LLM adapter: Claude through the Anthropic SDK, fixed output shapes, token budgets."""

import logging
import re
from datetime import date, datetime, timezone
from typing import Literal, Protocol, TypeVar

import anthropic
from pydantic import BaseModel, ValidationError

from audit.config import Settings
from audit.prompts import DATA_RULE

T = TypeVar("T", bound=BaseModel)

log = logging.getLogger("audit.llm")

# The default model thinks adaptively and thinking counts against max_tokens.
MAX_TOKENS = 6000
EFFORT = "low"

MAP_SUFFIX = ":map"  # usage key suffix for map building: `<audit_id>:map`

_WRAPPER_TAG = re.compile(r"<\s*(/?)\s*visitor_text", re.IGNORECASE)


class LLMOutputError(Exception):
    """The model output did not match the schema, even after one retry."""


class BudgetExceeded(Exception):
    def __init__(self, scope: Literal["audit", "day"]):
        super().__init__(f"{scope} budget exceeded")
        self.scope = scope


class Usage(BaseModel):
    calls: int = 0
    tokens: int = 0


class UsageStore(Protocol):
    def add_usage(self, audit_id: str, tokens: int) -> None: ...
    def get_usage(self, audit_id: str) -> Usage: ...
    def tokens_today(self) -> int: ...


class LLM(Protocol):
    def ask(self, *, system: str, user: str, schema: type[T], audit_id: str) -> T: ...


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def billed_tokens(input_tokens: int, output_tokens: int, cache_read: int, cache_write: int) -> int:
    """Tokens counted against the budgets. `input_tokens` excludes cached tokens, so cache writes
    count in full and cache reads at a tenth (their price is a tenth of normal input)."""
    return input_tokens + output_tokens + cache_write + -(-cache_read // 10)


class BudgetMeter:
    def __init__(self, store: UsageStore, settings: Settings, clock=_utc_now):
        self.store = store
        self.settings = settings
        self.clock = clock
        self._warned_on: date | None = None  # the UTC day the half-budget warning was logged

    def check(self, audit_id: str) -> None:
        if self.store.tokens_today() >= self.settings.daily_token_budget:
            raise BudgetExceeded("day")
        usage = self.store.get_usage(audit_id)
        if audit_id.endswith(MAP_SUFFIX):  # map building has its own budget
            calls, tokens = self.settings.map_call_budget, self.settings.map_token_budget
        else:
            calls, tokens = self.settings.audit_call_budget, self.settings.audit_token_budget
        if usage.calls >= calls or usage.tokens >= tokens:
            raise BudgetExceeded("audit")

    def record(self, audit_id: str, tokens: int) -> None:
        self.store.add_usage(audit_id, tokens)
        today = self.clock().astimezone(timezone.utc).date()
        if self._warned_on == today:
            return
        used, budget = self.store.tokens_today(), self.settings.daily_token_budget
        if used * 2 >= budget:
            self._warned_on = today
            log.warning("daily token use passed 50%% of the budget: %d of %d", used, budget)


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


class AnthropicLLM:
    def __init__(self, settings: Settings, meter: BudgetMeter, model: str, client=None):
        self.settings = settings
        self.model = model
        self.meter = meter
        # 90 s per request and one SDK retry: a hung call must end well before a map build looks
        # stale to a second request (store.BUILD_STALE_AFTER).
        self.client = client or anthropic.Anthropic(
            api_key=settings.anthropic_api_key or None, timeout=90.0, max_retries=1,
        )

    def ask(self, *, system: str, user: str, schema: type[T], audit_id: str) -> T:
        # Neutralise only tag-like text so visitor text cannot close the wrapper;
        # everything else stays verbatim (quotes are matched against it later).
        safe_user = _WRAPPER_TAG.sub(r"<\1visitor-text", user)
        request = dict(
            model=self.model,
            max_tokens=MAX_TOKENS,
            system=[
                {
                    "type": "text",
                    "text": f"{DATA_RULE}\n\n{system}",
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            messages=[
                {
                    "role": "user",
                    "content": f"<visitor_text>{safe_user}</visitor_text>",
                }
            ],
            output_config={
                "effort": EFFORT,
                "format": {
                    "type": "json_schema",
                    "schema": anthropic.transform_schema(schema),
                }
            },
        )
        last_error: Exception | None = None
        for _ in range(2):  # first try + one retry on invalid output
            self.meter.check(audit_id)
            response = self.client.messages.create(**request)
            usage = response.usage
            cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
            cache_write = getattr(usage, "cache_creation_input_tokens", 0) or 0
            self.meter.record(audit_id, billed_tokens(usage.input_tokens, usage.output_tokens,
                                                      cache_read, cache_write))
            log.info(
                "llm_call kind=%s model=%s in=%d out=%d cache_read=%d cache_write=%d audit=%s",
                schema.__name__, self.model, usage.input_tokens, usage.output_tokens,
                cache_read, cache_write, audit_id,
            )
            if response.stop_reason == "refusal":
                raise LLMOutputError(f"model refused for {schema.__name__}")
            if response.stop_reason == "max_tokens":  # truncated: invalid output
                last_error = ValueError("output truncated at max_tokens")
                continue
            text = "".join(b.text for b in response.content if b.type == "text")
            try:
                return schema.model_validate_json(text)
            except ValidationError as exc:
                last_error = exc
        raise LLMOutputError(f"invalid output for {schema.__name__}") from last_error
