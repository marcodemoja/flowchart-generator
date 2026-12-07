import pytest

from audit.facts import FACT_ORDER, enough_for_map, interview_done, missing_facts, unknown_facts
from audit.schemas import UNKNOWN, Facts

FULL = dict(
    trigger="email", people="Anna", inputs="testo libero", decisions="sconto da listino",
    volume_per_week=30, minutes_per_case=35, heaviest_part="calcolo", errors="prezzi sbagliati",
    delay_cost="clienti persi", systems=["email"],
)


def test_fact_order_follows_spec():
    assert FACT_ORDER == ["trigger", "people", "inputs", "decisions", "volume_per_week",
                          "minutes_per_case", "heaviest_part", "errors", "delay_cost", "systems"]


def test_missing_facts_in_order():
    assert missing_facts(Facts()) == FACT_ORDER
    f = Facts(people="Anna", volume_per_week=UNKNOWN, systems=["email"])
    assert missing_facts(f) == ["trigger", "inputs", "decisions", "minutes_per_case",
                                "heaviest_part", "errors", "delay_cost"]
    assert missing_facts(Facts(**FULL)) == []


def test_unknown_facts():
    f = Facts(trigger=UNKNOWN, volume_per_week=UNKNOWN, systems=UNKNOWN, people="Anna")
    assert unknown_facts(f) == ["trigger", "volume_per_week", "systems"]
    assert unknown_facts(Facts()) == []


def test_interview_done_when_nothing_missing():
    assert interview_done(Facts(**FULL), asked=3, max_questions=10)


def test_interview_done_at_max_questions_even_with_missing():
    assert interview_done(Facts(), asked=10, max_questions=10)
    assert interview_done(Facts(), asked=11, max_questions=10)


def test_interview_not_done_otherwise():
    assert not interview_done(Facts(), asked=0, max_questions=10)
    assert not interview_done(Facts(trigger="email"), asked=9, max_questions=10)


def test_unknown_counts_as_answered():
    f = Facts(**{**FULL, "volume_per_week": UNKNOWN, "errors": UNKNOWN})
    assert interview_done(f, asked=2, max_questions=10)


def test_enough_for_map_with_real_text():
    assert enough_for_map(Facts(trigger="email", inputs="testo", decisions="listino"))


@pytest.mark.parametrize("key", ["trigger", "inputs", "decisions"])
@pytest.mark.parametrize("bad", [None, UNKNOWN, "", "   "])
def test_enough_for_map_false_without_core_facts(key, bad):
    f = Facts(**{"trigger": "email", "inputs": "testo", "decisions": "listino", key: bad})
    assert not enough_for_map(f)
