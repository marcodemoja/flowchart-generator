"""The interview (spec §3): one question at a time until the facts are in or 10 questions are asked.

The LLM writes question wording and reads facts from answers; code decides which fact is asked,
which input control a number needs, when to stop, and what a "don't know" means.
Both entry points change `state` only when they succeed: on any exception it is left as it was.
"""
import json
import math
import re
from typing import Literal

from pydantic import BaseModel, Field

from audit.facts import FACT_ORDER, interview_done, missing_facts
from audit.llm import LLM
from audit.prompts import EXTRACT_SYSTEM, FACT_GUIDE, QUESTION_SYSTEM, fact_list, render
from audit.schemas import NUMERIC_FACTS, UNKNOWN, FactKey, Facts, Lang, Question

MAX_QUESTIONS = 10

DONT_KNOW = {
    "", "non lo so", "non so", "boh", "nessuna idea", "non saprei",
    "don't know", "dont know", "i don't know", "no idea", "not sure", "?",
}
_TRAILING_PUNCT = re.compile(r"[\s.!?,;:…]+$")


class AuditState(BaseModel):
    audit_id: str
    lang: Lang
    process_text: str
    sector: str
    size: str
    example_text: str = ""
    facts: Facts = Field(default_factory=Facts)
    asked: int = 0
    transcript: list[tuple[str, str]] = Field(default_factory=list)  # (question text, answer)
    pending: Question | None = None


class FactsUpdate(BaseModel):
    """What the extraction model read; every field optional, None = nothing stated."""

    trigger: str | None = None
    people: str | None = None
    inputs: str | None = None
    decisions: str | None = None
    volume_per_week: float | Literal["unknown"] | None = None
    minutes_per_case: float | Literal["unknown"] | None = None
    heaviest_part: str | None = None
    errors: str | None = None
    delay_cost: str | None = None
    systems: list[str] | Literal["unknown"] | None = None
    document_types: list[str] | None = None


def is_dont_know(answer: str) -> bool:
    norm = _TRAILING_PUNCT.sub("", answer.strip().lower().replace("’", "'"))
    return norm in DONT_KNOW


def _is_unknown(v) -> bool:
    return isinstance(v, str) and v.strip().lower() == UNKNOWN


def _clean_list(values: list[str]) -> list[str]:
    out: list[str] = []
    for v in values:
        v = v.strip()
        if v and not _is_unknown(v) and v.lower() not in (o.lower() for o in out):
            out.append(v)
    return out


def merge_facts(facts: Facts, update: FactsUpdate) -> Facts:
    """Apply an extraction to the facts. Real values may replace older ones; "unknown" or an
    invalid number never erases a value already known."""
    data = facts.model_dump()
    for key in FACT_ORDER:
        new = getattr(update, key)
        old = data[key]
        if new is None:
            continue
        if _is_unknown(new):
            if old is None:
                data[key] = UNKNOWN
        elif key in NUMERIC_FACTS:
            if isinstance(new, (int, float)) and math.isfinite(new) and new > 0:
                data[key] = float(new)
            elif old is None or old == UNKNOWN:
                data[key] = UNKNOWN
        elif key == "systems":
            if isinstance(new, list):
                merged = _clean_list((old if isinstance(old, list) else []) + new)
                if merged:
                    data[key] = merged
        elif isinstance(new, str) and new.strip():
            data[key] = new.strip()
    if update.document_types:
        data["document_types"] = _clean_list(data["document_types"] + update.document_types)
    return Facts.model_validate(data)


def _visitor_material(state: AuditState) -> dict:
    return {
        "process_text": state.process_text,
        "sector": state.sector,
        "size": state.size,
        "example_text": state.example_text,
    }


def _facts_json(facts: Facts) -> dict:
    return facts.model_dump(mode="json")


def _next_question(state: AuditState, facts: Facts, asked: int, llm: LLM,
                   max_questions: int) -> Question | None:
    if interview_done(facts, asked, max_questions):
        return None
    fact: FactKey = missing_facts(facts)[0]
    user = json.dumps({
        **_visitor_material(state),
        "facts": _facts_json(facts),
        "transcript": [{"question": q, "answer": a} for q, a in state.transcript],
    }, ensure_ascii=False)
    system = render(QUESTION_SYSTEM, state.lang, fact=fact, fact_goal=FACT_GUIDE[fact])
    q = llm.ask(system=system, user=user, schema=Question, audit_id=state.audit_id)
    if fact in NUMERIC_FACTS:
        return Question(fact=fact, text=q.text, input="number")
    if q.input == "number":
        return Question(fact=fact, text=q.text, input="text")
    return Question(fact=fact, text=q.text, input=q.input, options=q.options)


def _extract(state: AuditState, payload: dict, llm: LLM) -> FactsUpdate:
    system = render(EXTRACT_SYSTEM, state.lang, fact_list=fact_list())
    user = json.dumps(payload, ensure_ascii=False)
    return llm.ask(system=system, user=user, schema=FactsUpdate, audit_id=state.audit_id)


def _commit(state: AuditState, facts: Facts, asked: int, question: Question | None) -> Question | None:
    state.facts = facts
    state.pending = question
    state.asked = asked + (1 if question is not None else 0)
    return question


def start(state: AuditState, llm: LLM, *, max_questions: int = MAX_QUESTIONS) -> Question | None:
    """Read facts from the description (and example), then ask the first missing one."""
    update = _extract(state, {**_visitor_material(state), "facts": _facts_json(state.facts)}, llm)
    facts = merge_facts(state.facts, update)
    question = _next_question(state, facts, state.asked, llm, max_questions)
    return _commit(state, facts, state.asked, question)


def absorb_answer(state: AuditState, answer: str, llm: LLM, *,
                  max_questions: int = MAX_QUESTIONS) -> Question | None:
    """Store the answer to the pending question; return the next question, None when done.
    BudgetExceeded and LLMOutputError propagate; the state is then unchanged."""
    pending = state.pending
    if pending is None:
        return None
    fact = pending.fact
    if is_dont_know(answer):
        facts = state.facts.model_copy(update={fact: UNKNOWN})
    else:
        update = _extract(state, {
            "question": pending.text,
            "fact": fact,
            "answer": answer,
            "facts": _facts_json(state.facts),
        }, llm)
        facts = merge_facts(state.facts, update)
        if getattr(facts, fact) is None:  # nothing read for the asked fact: never ask it again
            facts = facts.model_copy(update={fact: UNKNOWN})
    transcript = [*state.transcript, (pending.text, answer)]
    probe = state.model_copy(update={"transcript": transcript})
    question = _next_question(probe, facts, state.asked, llm, max_questions)
    state.transcript = transcript
    return _commit(state, facts, state.asked, question)


def absorb_example(state: AuditState, example_text: str, llm: LLM) -> None:
    """Store an example added after the questions and read facts from it (document types, channel,
    input form). BudgetExceeded and LLMOutputError propagate; the state is then unchanged."""
    update = _extract(state, {"example_text": example_text, "facts": _facts_json(state.facts)}, llm)
    state.facts = merge_facts(state.facts, update)
    state.example_text = example_text
