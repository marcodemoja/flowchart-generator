"""Map generation (spec §4, §7). The LLM proposes steps, answers closed questions per step and
checks its own work; code validates drafts, assigns roles (roles.py) and computes numbers
(numbers.py)."""
import json
import logging
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict

from audit import i18n
from audit.facts import FACT_ORDER, enough_for_map
from audit.interview import AuditState
from audit.llm import LLM
from audit.numbers import compute_build, compute_numbers
from audit.prompts import (JUDGE_STEPS_SYSTEM, QUOTE_RETRY_ADDENDUM, REJUDGE_ADDENDUM,
                           REWRITE_FINDING_ADDENDUM, STEPS_SYSTEM, VERIFY_SYSTEM, render)
from audit.roles import assign_role
from audit.schemas import (UNKNOWN, Connection, FactKey, Judgement, ProcessMap, Step, StepDraft,
                           all_required)

log = logging.getLogger("audit.map")

MIN_STEPS = 3
MAX_STEPS = 12
MIN_QUOTE_CHARS = 8


class Insufficient(Exception):
    """Not enough real material to build a map without inventing steps."""


class StepsProposal(BaseModel):
    steps: list[StepDraft]
    main_finding: str


class JudgedStep(BaseModel):
    id: str
    judgement: Judgement
    reason: str


class SystemNote(BaseModel):
    name: str
    connection: Connection


class StepJudgements(BaseModel):
    model_config = ConfigDict(json_schema_extra=all_required)

    items: list[JudgedStep]
    main_finding: str = ""  # filled only when a rewrite of the finding is asked
    systems: list[SystemNote] = []  # how each tool in facts.systems connects; read from the first pass only


Claim = Literal["quote", "input", "criteria", "error_cost", "authority", "ready_made", "share", "reason"]
FindingProblem = Literal["none", "not_in_material", "number", "money"]


# What each rejected claim can cost a step. The role comes from the five answers and stands on the
# quote, so only those (or a flag with no claim) can take the role away. The share and the reason
# sentence do not decide the role: code corrects them and the step keeps its role.
NOT_ROLE_CLAIMS = {"share", "reason"}


class StepFlag(BaseModel):
    id: str
    claim: Claim  # the claim of the step the material supports least


class Verdict(BaseModel):
    model_config = ConfigDict(json_schema_extra=all_required)

    unsupported_step_ids: list[str]
    finding_supported: bool
    flags: list[StepFlag] = []  # why each step in unsupported_step_ids was flagged
    finding_problem: FindingProblem = "none"

    def flagged_ids(self) -> set[str]:
        """A step named in either list is flagged: a reason without its id still counts."""
        return set(self.unsupported_step_ids) | {f.id for f in self.flags}

    def claims(self) -> dict[str, Claim]:
        """The first claim given for each flagged step."""
        out: dict[str, Claim] = {}
        for f in self.flags:
            out.setdefault(f.id, f.claim)
        return out


# --- quote check -------------------------------------------------------------------------------

_SPACES = re.compile(r"\s+")
_EDGES = "\"'`«»“”‘’„.,;:!?…()[]-–— \t\n"


def _norm(text: str) -> str:
    text = text.lower().replace("’", "'").replace("‘", "'")
    return _SPACES.sub(" ", text).strip()


def _norm_quote(quote: str) -> str:
    return _norm(quote).strip(_EDGES)


def _haystack(state: AuditState) -> str:
    answers = [a for _, a in state.transcript]
    # "\x00" survives _norm, so a quote cannot match across two sources.
    return _norm("\x00".join([state.process_text, *answers, state.example_text]))


def _supported(quote: str, haystack: str) -> bool:
    q = _norm_quote(quote)
    return len(q) >= MIN_QUOTE_CHARS and "\x00" not in q and q in haystack


def _check_drafts(drafts: list[StepDraft], state: AuditState) -> tuple[list[StepDraft], list[str]]:
    """The drafts that pass (positive weight, verbatim quote, first of their id) and the quotes
    that were not found in the visitor's words."""
    haystack = _haystack(state)
    seen: set[str] = set()
    kept: list[StepDraft] = []
    rejected: list[str] = []
    for d in drafts:
        if not _supported(d.quote, haystack):
            rejected.append(d.quote)
            continue
        if d.weight <= 0 or d.id in seen:
            continue
        seen.add(d.id)
        kept.append(d)
    return kept, rejected


def _valid_drafts(drafts: list[StepDraft], state: AuditState) -> list[StepDraft]:
    kept, _ = _check_drafts(drafts, state)
    if len(kept) < MIN_STEPS:
        raise Insufficient(f"only {len(kept)} steps are supported by the visitor's words")
    if len(kept) > MAX_STEPS:
        heaviest = sorted(range(len(kept)), key=lambda i: (-kept[i].weight, i))[:MAX_STEPS]
        kept = [kept[i] for i in sorted(heaviest)]
    return kept


# --- payloads (visitor material and drafts only; instructions stay in the system prompt) -------

def _material(state: AuditState) -> dict:
    return {
        "process_text": state.process_text,
        "sector": state.sector,
        "size": state.size,
        "transcript": [{"question": q, "answer": a} for q, a in state.transcript],
        "example_text": state.example_text,
        "facts": state.facts.model_dump(mode="json"),
    }


def _dumps(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False)


def _draft_json(d: StepDraft) -> dict:
    return {"id": d.id, "title": d.title, "quote": d.quote, "weight": d.weight}


def _judge(state: AuditState, drafts: list[StepDraft], llm: LLM,
           key: str) -> tuple[dict[str, JudgedStep], dict[str, Connection]]:
    ids = {d.id for d in drafts}
    out = llm.ask(system=render(JUDGE_STEPS_SYSTEM, state.lang),
                  user=_dumps({**_material(state), "steps": [_draft_json(d) for d in drafts]}),
                  schema=StepJudgements, audit_id=key)
    return {j.id: j for j in out.items if j.id in ids}, {s.name: s.connection for s in out.systems}


def _rejudge(state: AuditState, drafts: list[StepDraft], judged: dict[str, JudgedStep],
             finding: str, rewrite_finding: bool, llm: LLM, key: str,
             claims: dict[str, Claim] | None = None) -> StepJudgements:
    previous = [judged[d.id].model_dump(mode="json") for d in drafts if d.id in judged]
    system = render(JUDGE_STEPS_SYSTEM, state.lang) + render(REJUDGE_ADDENDUM, state.lang)
    if rewrite_finding:
        system += render(REWRITE_FINDING_ADDENDUM, state.lang)
    user = _dumps({**_material(state), "steps": [_draft_json(d) for d in drafts],
                   "previous": previous, "main_finding": finding,
                   "unsupported_claims": [{"id": d.id, "claim": (claims or {}).get(d.id, "unknown")}
                                          for d in drafts]})
    return llm.ask(system=system, user=user, schema=StepJudgements, audit_id=key)


def _verify(state: AuditState, drafts: list[StepDraft], judged: dict[str, JudgedStep],
            finding: str, llm: LLM, key: str) -> Verdict:
    steps = [{**_draft_json(d), "applies_to_share": d.applies_to_share, "some_cases": d.some_cases,
              "judgement": judged[d.id].judgement.model_dump(mode="json"),
              "reason": judged[d.id].reason}
             for d in drafts if d.id in judged]
    return llm.ask(system=render(VERIFY_SYSTEM, state.lang),
                   user=_dumps({**_material(state), "main_finding": finding, "steps": steps}),
                   schema=Verdict, audit_id=key)


# --- assembly ----------------------------------------------------------------------------------

def _share_rejected(drafts: list[StepDraft], ids: set[str]) -> list[StepDraft]:
    """The check did not accept the share of these steps. A second judgement cannot change a share,
    so code settles it: the step is marked as happening only in some cases and a share the visitor
    did not state goes back to 1 (never a guessed number). The step keeps its role."""
    if not ids:
        return drafts
    return [d.model_copy(update={"some_cases": True, "applies_to_share": 1.0}) if d.id in ids else d
            for d in drafts]


def _step(d: StepDraft, j: JudgedStep | None) -> Step:
    if j is None:
        return Step(id=d.id, title=d.title, quote=d.quote, weight=d.weight,
                    applies_to_share=d.applies_to_share, judgement=None, role=None,
                    reason="", to_verify=True, some_cases=d.some_cases)
    return Step(id=d.id, title=d.title, quote=d.quote, weight=d.weight,
                applies_to_share=d.applies_to_share, judgement=j.judgement,
                role=assign_role(j.judgement), reason=j.reason, some_cases=d.some_cases)


# --- diagnostics -------------------------------------------------------------------------------
# One line per check and per step, with closed answers and ids only: never the visitor's words, nor
# titles, quotes or reasons (they are built from them). The stored map keeps no judgement for a step
# that ended "to verify"; the log does.

def _log_check(audit_id: str, n: int, verdict: Verdict, known: set[str]) -> None:
    flagged = sorted(i for i in verdict.flagged_ids() if i in known)
    claims = verdict.claims()
    why = ",".join(f"{i}:{claims.get(i, 'unknown')}" for i in flagged) or "-"
    problem = verdict.finding_problem
    if not verdict.finding_supported and problem == "none":
        problem = "unknown"
    log.info("map_check audit=%s pass=%d flagged=%s claims=%s finding_ok=%s finding_problem=%s",
             audit_id, n, ",".join(flagged) or "-", why, verdict.finding_supported,
             problem if not verdict.finding_supported else "none")


def _log_step(audit_id: str, step: Step, outcome: str, j: Judgement | None) -> None:
    answers = (j.input, j.criteria, j.error_cost, j.authority, j.ready_made) if j else ("-",) * 5
    r = step.role
    role = (r.rule, r.main, r.also, r.check) if r else ("-",) * 4
    log.info("map_step audit=%s step=%s outcome=%s input=%s criteria=%s error_cost=%s authority=%s "
             "ready_made=%s rule=%s main=%s also=%s check=%s some_cases=%s", audit_id, step.id, outcome,
             *answers, *role, step.some_cases)


def _missing(state: AuditState) -> list[FactKey]:
    return [k for k in FACT_ORDER if getattr(state.facts, k) in (None, UNKNOWN)]


def build_map(state: AuditState, llm: LLM, partner_name: str | None, *,
              budget_key: str | None = None) -> ProcessMap:
    """Build the process map. LLM usage is metered under `budget_key` (default: the audit id). Raises Insufficient when the material cannot support a map;
    LLMOutputError and BudgetExceeded propagate. `state` is not changed."""
    key = budget_key or state.audit_id
    if not enough_for_map(state.facts):
        raise Insufficient("trigger, inputs and decisions are needed")

    system = render(STEPS_SYSTEM, state.lang)
    proposal = llm.ask(system=system, user=_dumps(_material(state)), schema=StepsProposal, audit_id=key)
    kept, rejected = _check_drafts(proposal.steps, state)
    retry = len(kept) < MIN_STEPS
    log.info("map_quotes audit=%s proposed=%d kept=%d rejected=%d retry=%s",
             state.audit_id, len(proposal.steps), len(kept), len(rejected), retry)
    if retry:  # the model trimmed or reworded quotes: ask once more, then give up
        proposal = llm.ask(system=system + render(QUOTE_RETRY_ADDENDUM, state.lang),
                           user=_dumps({**_material(state), "rejected_quotes": rejected}),
                           schema=StepsProposal, audit_id=key)
    drafts = _valid_drafts(proposal.steps, state)
    finding = proposal.main_finding.strip()

    judged, connections = _judge(state, drafts, llm, key)
    known = {d.id for d in drafts if d.id in judged}  # steps without a judgement are to_verify
    # For the log only: how each step ended, and the last judgement of a step that lost it.
    outcome = {d.id: "ok" if d.id in known else "not_judged" for d in drafts}
    last = {i: j.judgement for i, j in judged.items()}

    first = _verify(state, drafts, judged, finding, llm, key)
    _log_check(state.audit_id, 1, first, known)
    c1 = first.claims()
    drafts = _share_rejected(drafts, {i for i in first.flagged_ids() if c1.get(i) == "share"})
    # A rejected share is corrected above; every other flagged step is judged once more.
    flagged = [d for d in drafts if d.id in known and d.id in first.flagged_ids() and c1.get(d.id) != "share"]
    finding_ok = first.finding_supported and bool(finding)

    if flagged or not finding_ok:
        first_ok = finding_ok
        redo = _rejudge(state, flagged, judged, finding, not finding_ok, llm, key, c1)
        flagged_ids = {d.id for d in flagged}
        for j in redo.items:
            if j.id in flagged_ids:
                judged[j.id] = j
                last[j.id] = j.judgement
                outcome[j.id] = "rejudged"
        for d in flagged:  # a flagged step the second pass left out cannot be trusted
            if not any(j.id == d.id for j in redo.items):
                judged.pop(d.id, None)
                outcome[d.id] = "dropped_not_rejudged"
        rewritten = not first_ok and bool(redo.main_finding.strip())
        if rewritten:
            finding = redo.main_finding.strip()
        second = _verify(state, drafts, judged, finding, llm, key)
        _log_check(state.audit_id, 2, second, known)
        c2 = second.claims()
        drafts = _share_rejected(drafts, {i for i in second.flagged_ids() if c2.get(i) == "share"})
        for step_id in flagged_ids & second.flagged_ids():
            claim = c2.get(step_id)
            if claim == "share" or step_id not in judged:
                continue
            if claim == "reason":  # the answers stand; the sentence that claimed too much goes
                judged[step_id] = judged[step_id].model_copy(update={"reason": ""})
                outcome[step_id] = "reason_removed"
            else:  # one of the five answers or the quote, rejected twice (or no claim given)
                judged.pop(step_id)
                outcome[step_id] = "dropped_flagged_twice"
        # Fall back only when unsupported on both checks: a finding the first check supported
        # stays unless the second pass rewrote it and the rewrite is unsupported.
        finding_ok = (second.finding_supported if rewritten or not first_ok else True) and bool(finding)

    if not finding_ok:
        finding = i18n.t(state.lang, "finding_fallback")

    steps = [_step(d, judged.get(d.id)) for d in drafts]
    for step in steps:
        _log_step(state.audit_id, step, outcome[step.id], last.get(step.id))
    build = compute_build(state.facts, steps, connections)
    found = [s.connection for s in build.systems]
    log.info("map_systems audit=%s documented=%d files=%d unknown=%d", state.audit_id,
             found.count("documented"), found.count("files"), found.count("unknown"))
    return ProcessMap(
        audit_id=state.audit_id,
        lang=state.lang,
        main_finding=finding,
        steps=steps,
        numbers=compute_numbers(state.facts, steps),
        build=build,
        missing=_missing(state),
        partner=partner_name,
    )
