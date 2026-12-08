"""Hours, person share and build size (spec §6). AI produces no number."""
from audit.schemas import UNKNOWN, Build, Connection, Facts, Numbers, Step, SystemLink

WEEKS_PER_MONTH = 4.33
_SAMPLE_P = {"none": 0.0, "rules": 0.0, "person_sample": 0.05, "person_uncertain": 0.25, "person_all": 1.0}


def _positive(v) -> float | None:
    if v is None or v == UNKNOWN or isinstance(v, str):
        return None
    return float(v) if v > 0 else None


def _fractions(steps: list[Step]) -> list[float]:
    total = sum(s.weight for s in steps)
    if total <= 0:
        return [1 / len(steps)] * len(steps) if steps else []
    return [s.weight / total for s in steps]


def _remaining(s: Step) -> float:
    return 1.0 if s.role is None else s.role.remaining_share


def _person_p(s: Step) -> float:
    if s.role is None or s.role.main == "person":
        return s.applies_to_share
    if s.role.rule == 3:
        return 0.0
    return s.applies_to_share * _SAMPLE_P[s.role.check]


def compute_numbers(facts: Facts, steps: list[Step]) -> Numbers | None:
    volume = _positive(facts.volume_per_week)
    minutes = _positive(facts.minutes_per_case)
    if volume is None or minutes is None or not steps:
        return None
    cases = volume * WEEKS_PER_MONTH
    today = expected = cautious = 0.0
    no_person = 1.0
    for s, frac in zip(steps, _fractions(steps)):
        m = minutes * frac * s.applies_to_share
        r = _remaining(s)
        today += m
        expected += m * r
        cautious += m * min(1.0, 2 * r)
        no_person *= 1 - _person_p(s)
    return Numbers(
        volume_per_week=volume,
        minutes_per_case=minutes,
        cases_per_month=cases,
        hours_today=cases * today / 60,
        hours_after_expected=cases * expected / 60,
        hours_after_cautious=cases * cautious / 60,
        person_cases_share=1 - no_person,
    )


def compute_build(facts: Facts, steps: list[Step],
                  connections: dict[str, Connection] | None = None) -> Build:
    """`connections`: what is known about how each named system connects (by name, case ignored).
    It is shown to the visitor only: points and size do not depend on it."""
    counted = [s for s in steps if s.role is not None and s.role.main != "person"]
    systems = facts.systems if isinstance(facts.systems, list) else []
    points = len(counted) + 2 * len(systems) + len(facts.document_types)
    size = "small" if points <= 8 else "medium" if points <= 16 else "large"
    buy = [s.id for s in counted if s.judgement is not None and s.judgement.ready_made]
    build = [s.id for s in counted if s.id not in buy]
    known = {k.strip().lower(): v for k, v in (connections or {}).items()}
    links = [SystemLink(name=name, connection=known.get(name.strip().lower(), "unknown")) for name in systems]
    return Build(points=points, size=size, buy_step_ids=buy, build_step_ids=build, systems=links)


def saved_minutes_per_case(facts: Facts, steps: list[Step]) -> dict[str, float]:
    """Minutes per case saved at each step (today minus expected after); 0 for all when minutes are unknown."""
    minutes = _positive(facts.minutes_per_case)
    if minutes is None:
        return {s.id: 0.0 for s in steps}
    return {
        s.id: minutes * frac * s.applies_to_share * (1 - _remaining(s))
        for s, frac in zip(steps, _fractions(steps))
    }
