import pytest

from audit.numbers import WEEKS_PER_MONTH, compute_build, compute_numbers
from audit.roles import assign_role
from audit.schemas import Facts, Judgement, Step


def J(**kw):
    base = dict(input="structured", criteria="rules", error_cost="low", authority=False, ready_made=False)
    return Judgement(**{**base, **kw})


def step(id, weight, rule_kwargs=None, share=1.0, ready_made=False, to_verify=False):
    if to_verify:
        return Step(id=id, title=id, quote="q", weight=weight, applies_to_share=share,
                    judgement=None, role=None, reason="r", to_verify=True)
    j = J(**{**(rule_kwargs or {}), "ready_made": ready_made})
    return Step(id=id, title=id, quote="q", weight=weight, applies_to_share=share,
                judgement=j, role=assign_role(j), reason="r")


def facts(volume, minutes, systems=("email", "price list", "management software"), docs=("quote", "price list")):
    return Facts(volume_per_week=volume, minutes_per_case=minutes,
                 systems=list(systems) if systems != "unknown" else "unknown",
                 document_types=list(docs))


def steps_b(s4_share=1.0, ready=()):
    return [
        step("s1", 6, dict(input="free", error_cost="medium"), ready_made="s1" in ready),
        step("s2", 5, {}, ready_made="s2" in ready),
        step("s3", 8, {}, ready_made="s3" in ready),
        step("s4", 3, dict(authority=True), share=s4_share),
        step("s5", 8, {}, ready_made="s5" in ready),
        step("s6", 5, {}, ready_made="s6" in ready),
    ]


def test_map_b_quote_requests():
    n = compute_numbers(facts(30, 35), steps_b())
    assert (n.volume_per_week, n.minutes_per_case) == (30.0, 35.0)
    assert n.cases_per_month == pytest.approx(30 * WEEKS_PER_MONTH)
    assert n.cases_per_month == pytest.approx(129.9)
    assert n.hours_today == pytest.approx(75.8, abs=0.1)
    assert n.hours_after_expected == pytest.approx(9.7, abs=0.2)
    assert n.hours_after_cautious == pytest.approx(13.0, abs=0.2)
    assert n.person_cases_share == pytest.approx(1.0)


def test_applies_to_share_reduces_minutes_and_person_share():
    n = compute_numbers(facts(30, 35), steps_b(s4_share=0.2))
    assert n.person_cases_share == pytest.approx(1 - (1 - 0.25) * (1 - 0.2))
    assert n.hours_today == pytest.approx(129.9 * (32 + 0.6) / 60, abs=0.1)


def test_cautious_doubles_and_caps_at_one():
    steps = [step("a", 50, dict(input="free", error_cost="high")), step("b", 50, dict(authority=True))]
    n = compute_numbers(facts(10, 60), steps)
    cases = 10 * WEEKS_PER_MONTH
    assert n.hours_after_expected == pytest.approx(cases * (30 * 0.40 + 30 * 1.0) / 60)
    assert n.hours_after_cautious == pytest.approx(cases * (30 * 0.80 + 30 * 1.0) / 60)


@pytest.mark.parametrize("vol,mins", [("unknown", 35), (35, "unknown"), (None, 35), (35, None),
                                      (0, 35), (-3, 35), (30, 0), (30, -1)])
def test_unknown_or_non_positive_gives_none(vol, mins):
    assert compute_numbers(facts(vol, mins), steps_b()) is None


def test_to_verify_steps_count_as_person():
    steps = [step("a", 50), step("b", 50, to_verify=True, share=0.5)]
    n = compute_numbers(facts(10, 60), steps)
    cases = 10 * WEEKS_PER_MONTH
    assert n.hours_after_expected == pytest.approx(cases * (30 * 0.5) / 60)
    assert n.hours_after_cautious == pytest.approx(cases * (30 * 0.5) / 60)
    assert n.person_cases_share == pytest.approx(0.5)
    b = compute_build(facts(10, 60, systems=[], docs=[]), steps)
    assert b.points == 1
    assert b.build_step_ids == ["a"] and b.buy_step_ids == []


def test_weights_not_summing_to_100_are_normalised():
    a = compute_numbers(facts(10, 60), [step("a", 10), step("b", 10, dict(authority=True))])
    b = compute_numbers(facts(10, 60), [step("a", 50), step("b", 50, dict(authority=True))])
    assert a.hours_today == pytest.approx(b.hours_today)
    assert a.hours_after_expected == pytest.approx(b.hours_after_expected)


def test_build_points_and_size():
    b = compute_build(facts(30, 35), steps_b())
    assert (b.points, b.size) == (13, "medium")


@pytest.mark.parametrize("docs,points,size", [(0, 8, "small"), (1, 9, "medium"), (8, 16, "medium"), (9, 17, "large")])
def test_build_size_boundaries(docs, points, size):
    steps = [step(f"s{i}", 20) for i in range(2)]  # 2 points
    f = facts(1, 1, systems=["a", "b", "c"], docs=[f"d{i}" for i in range(docs)])  # +6
    b = compute_build(f, steps)
    assert (b.points, b.size) == (points, size)


def test_buy_and_build_lists():
    b = compute_build(facts(30, 35), steps_b(ready=("s2", "s5", "s4")))
    assert b.buy_step_ids == ["s2", "s5"]
    assert b.build_step_ids == ["s1", "s3", "s6"]


def test_unknown_systems_count_zero():
    b = compute_build(facts(30, 35, systems="unknown", docs=()), steps_b())
    assert b.points == 5
    b2 = compute_build(Facts(), steps_b())
    assert b2.points == 5


def test_saved_minutes_per_case():
    from audit.numbers import saved_minutes_per_case
    steps = steps_b()
    saved = saved_minutes_per_case(facts(30, 35), steps)
    assert set(saved) == {s.id for s in steps}
    assert all(v >= 0 for v in saved.values())
    n = compute_numbers(facts(30, 35), steps)
    total = sum(saved.values()) * 30 * WEEKS_PER_MONTH / 60
    assert total == pytest.approx(n.hours_today - n.hours_after_expected)
    assert set(saved_minutes_per_case(facts("unknown", "unknown"), steps).values()) == {0.0}


# --- systems to connect ------------------------------------------------------------------------------

def test_build_lists_each_system_with_unknown_connection_by_default():
    b = compute_build(facts(30, 35, systems=["email", "Danea"], docs=()), steps_b())
    assert [(s.name, s.connection) for s in b.systems] == [("email", "unknown"), ("Danea", "unknown")]


def test_build_takes_the_connection_by_name_ignoring_case_and_unlisted_names():
    b = compute_build(facts(30, 35, systems=["email", "Danea"], docs=()), steps_b(),
                      connections={"danea ": "documented", "SAP": "files"})
    assert [(s.name, s.connection) for s in b.systems] == [("email", "unknown"), ("Danea", "documented")]


def test_connections_do_not_change_points_or_size():
    f = facts(30, 35, systems=["email", "Danea"], docs=())
    a, b = compute_build(f, steps_b()), compute_build(f, steps_b(), connections={"Danea": "documented"})
    assert (a.points, a.size) == (b.points, b.size)


def test_build_without_systems_has_an_empty_list_and_old_maps_still_load():
    from audit.schemas import Build
    assert compute_build(Facts(), steps_b()).systems == []
    assert Build.model_validate({"points": 3, "size": "small", "buy_step_ids": [], "build_step_ids": []}).systems == []
