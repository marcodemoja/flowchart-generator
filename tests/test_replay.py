import json

import pytest

from audit import replay
from audit.mapper import StepJudgements, StepsProposal, Verdict
from fakes import FakeLLM
from test_mapper import DRAFTS, FINDING, OK, judged, state


def llm():
    return FakeLLM({StepsProposal: [StepsProposal(steps=list(DRAFTS), main_finding=FINDING)],
                    StepJudgements: [judged()], Verdict: [OK]})


@pytest.mark.parametrize("wrap", [
    lambda s: s,                                              # the state itself
    lambda s: {"state": s, "map": None},                      # a row
    lambda s: [{"state": json.dumps(s), "map": "null"}],      # a query result pasted as is
])
def test_replay_builds_the_map_from_a_state_file_and_prints_the_steps(tmp_path, capsys, monkeypatch, wrap):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "state.json"
    path.write_text(json.dumps(wrap(state().model_dump(mode="json"))))
    assert replay.main(["--state", str(path)], llm=llm()) == 0
    out = capsys.readouterr().out
    assert " 1. Leggere la richiesta  ->  ai (rule 4, also rules_check, check person_uncertain)" in out
    assert "[free, rules, medium, authority=False]" in out
    assert f"finding: {FINDING}" in out and "systems: email: unknown" in out


def test_replay_needs_exactly_one_source(capsys):
    with pytest.raises(SystemExit):
        replay.main([])
    with pytest.raises(SystemExit):
        replay.main(["a1", "--state", "x.json"])


def test_dotenv_fills_only_missing_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("KEPT", "from-env")
    monkeypatch.delenv("ADDED", raising=False)
    env = tmp_path / ".env"
    env.write_text("# comment\nKEPT=from-file\nADDED='from-file'\nnot a line\n")
    replay._load_dotenv(env)
    import os
    assert os.environ["KEPT"] == "from-env" and os.environ["ADDED"] == "from-file"
    monkeypatch.delenv("ADDED")
