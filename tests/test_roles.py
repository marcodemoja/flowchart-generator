import itertools

import pytest

from audit.roles import REMAINING, assign_role
from audit.schemas import Judgement


def J(**kw):
    base = dict(input="structured", criteria="rules", error_cost="low", authority=False, ready_made=False)
    return Judgement(**{**base, **kw})


def test_rule1_authority_wins_over_everything():
    r = assign_role(J(authority=True, criteria="rules"))
    assert (r.rule, r.main, r.also, r.check, r.remaining_share) == (1, "person", "ai_prepares", "none", 1.0)


def test_rule2_judgement_high_is_person_with_draft():
    r = assign_role(J(criteria="judgement", error_cost="high"))
    assert (r.rule, r.main, r.also, r.remaining_share) == (2, "person", "ai_draft", 1.0)


def test_rule3_structured_rules_is_rules():
    r = assign_role(J(error_cost="high"))
    assert (r.rule, r.main, r.also, r.check, r.remaining_share) == (3, "rules", "none", "none", 0.0)


@pytest.mark.parametrize("inp", ["known_layout", "free"])
def test_rule4_unstructured_rules_is_ai_with_rules_check(inp):
    r = assign_role(J(input=inp, error_cost="medium"))
    assert (r.rule, r.main, r.also, r.check, r.remaining_share) == (4, "ai", "rules_check", "person_uncertain", 0.25)


def test_rule5_structured_exceptions_is_rules_plus_ai():
    r = assign_role(J(criteria="rules_with_exceptions", error_cost="medium"))
    assert (r.rule, r.main, r.also, r.check, r.remaining_share) == (5, "rules", "ai_exceptions", "person_uncertain", 0.25)


@pytest.mark.parametrize("inp", ["known_layout", "free"])
def test_rule4_unstructured_exceptions_is_ai_with_rules_check(inp):
    # A hand-written email cannot be read by fixed rules, whatever the criteria.
    r = assign_role(J(input=inp, criteria="rules_with_exceptions", error_cost="medium"))
    assert (r.rule, r.main, r.also, r.check, r.remaining_share) == (4, "ai", "rules_check", "person_uncertain", 0.25)


def test_rules_never_lead_on_unstructured_input():
    for inp, criteria, cost in itertools.product(["known_layout", "free"],
                                                 ["rules", "rules_with_exceptions", "judgement"],
                                                 ["low", "medium", "high"]):
        assert assign_role(J(input=inp, criteria=criteria, error_cost=cost)).main != "rules"


@pytest.mark.parametrize("cost,check,share", [("low", "person_sample", 0.05), ("medium", "person_uncertain", 0.25)])
def test_rule6_judgement_low_medium_is_ai_checked(cost, check, share):
    r = assign_role(J(criteria="judgement", error_cost=cost))
    assert (r.rule, r.main, r.check, r.remaining_share) == (6, "ai", check, share)


def test_high_cost_on_ai_step_means_person_confirms_all():
    r = assign_role(J(input="free", error_cost="high"))
    assert (r.check, r.remaining_share) == ("person_all", 0.40)


def test_every_combination_gets_exactly_one_rule():
    for combo in itertools.product(["structured", "known_layout", "free"],
                                   ["rules", "rules_with_exceptions", "judgement"],
                                   ["low", "medium", "high"], [True, False]):
        r = assign_role(J(input=combo[0], criteria=combo[1], error_cost=combo[2], authority=combo[3]))
        assert 1 <= r.rule <= 6


def test_ready_made_does_not_change_the_role():
    assert assign_role(J(ready_made=True)) == assign_role(J(ready_made=False))


def test_remaining_constants():
    assert REMAINING == {"low": 0.05, "medium": 0.25, "high": 0.40}
