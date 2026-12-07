"""Interview facts (spec §3): order, what is missing, when to stop."""
from audit.schemas import UNKNOWN, FactKey, Facts

FACT_ORDER: list[FactKey] = [
    "trigger", "people", "inputs", "decisions", "volume_per_week",
    "minutes_per_case", "heaviest_part", "errors", "delay_cost", "systems",
]
CORE_FACTS: tuple[FactKey, ...] = ("trigger", "inputs", "decisions")


def missing_facts(f: Facts) -> list[FactKey]:
    """Facts not asked or not found yet, in interview order."""
    return [k for k in FACT_ORDER if getattr(f, k) is None]


def unknown_facts(f: Facts) -> list[FactKey]:
    """Facts the visitor said they do not know."""
    return [k for k in FACT_ORDER if getattr(f, k) == UNKNOWN]


def interview_done(f: Facts, asked: int, max_questions: int) -> bool:
    return not missing_facts(f) or asked >= max_questions


def _real_text(v) -> bool:
    return isinstance(v, str) and v != UNKNOWN and bool(v.strip())


def enough_for_map(f: Facts) -> bool:
    """A map needs to know what starts the work, what arrives and what is decided."""
    return all(_real_text(getattr(f, k)) for k in CORE_FACTS)
