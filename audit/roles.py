"""Role table (spec §5). First matching rule wins. AI never picks a role."""
from typing import Callable

from audit.schemas import Judgement, RoleAssignment

REMAINING = {"low": 0.05, "medium": 0.25, "high": 0.40}
_CHECK = {"low": "person_sample", "medium": "person_uncertain", "high": "person_all"}


def _checked(rule: int, main: str, also: str, j: Judgement) -> RoleAssignment:
    return RoleAssignment(rule=rule, main=main, also=also,
                          check=_CHECK[j.error_cost], remaining_share=REMAINING[j.error_cost])


_RULES: list[tuple[Callable[[Judgement], bool], Callable[[Judgement], RoleAssignment]]] = [
    (lambda j: j.authority,
     lambda j: RoleAssignment(rule=1, main="person", also="ai_prepares", check="none", remaining_share=1.0)),
    (lambda j: j.criteria == "judgement" and j.error_cost == "high",
     lambda j: RoleAssignment(rule=2, main="person", also="ai_draft", check="none", remaining_share=1.0)),
    (lambda j: j.input == "structured" and j.criteria == "rules",
     lambda j: RoleAssignment(rule=3, main="rules", also="none", check="none", remaining_share=0.0)),
    # Free text, images and documents are never read by fixed rules: AI reads, rules check.
    (lambda j: j.input != "structured" and j.criteria in ("rules", "rules_with_exceptions"),
     lambda j: _checked(4, "ai", "rules_check", j)),
    (lambda j: j.criteria == "rules_with_exceptions",  # structured input, by the rule above
     lambda j: _checked(5, "rules", "ai_exceptions", j)),
    (lambda j: j.criteria == "judgement" and j.error_cost in ("low", "medium"),
     lambda j: _checked(6, "ai", "none", j)),
]


def assign_role(j: Judgement) -> RoleAssignment:
    for matches, build in _RULES:
        if matches(j):
            return build(j)
    raise AssertionError(f"role table is not total: {j!r}")
