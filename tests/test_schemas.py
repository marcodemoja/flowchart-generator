import pytest
from pydantic import ValidationError

from audit.schemas import Facts, Question, StepDraft


def test_facts_default_all_none():
    f = Facts()
    for k, v in f.model_dump().items():
        if k == "document_types":
            assert v == []
        else:
            assert v is None


def test_question_choice_requires_options():
    with pytest.raises(ValidationError):
        Question(fact="trigger", text="x", input="choice", options=["a"])
    with pytest.raises(ValidationError):
        Question(fact="trigger", text="x", input="choice")
    with pytest.raises(ValidationError):
        Question(fact="trigger", text="x", input="choice", options=list("abcdef"))
    q = Question(fact="trigger", text="x", input="choice", options=["a", "b"])
    assert q.options == ["a", "b"]
    t = Question(fact="trigger", text="x", input="text", options=["a", "b"])
    assert t.options == []


@pytest.mark.parametrize("share", [-0.1, 1.1])
def test_stepdraft_share_bounds(share):
    with pytest.raises(ValidationError):
        StepDraft(id="s1", title="t", quote="q", weight=10, applies_to_share=share)
    assert StepDraft(id="s1", title="t", quote="q", weight=10).applies_to_share == 1.0
