import re
from datetime import datetime, timedelta, timezone

import anthropic
import httpx
import pytest
from fastapi.testclient import TestClient

from audit.api import create_app
from audit.interview import FactsUpdate
from audit.llm import BudgetExceeded, BudgetMeter, LLMOutputError
from fakes import FakeLLM
from fakes import FakeMailer
from audit.mapper import JudgedStep, StepJudgements, StepsProposal, Verdict
from audit.schemas import Judgement, Question, StepDraft
from audit.store import MemoryStore

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
SITE = "http://site.test"

PROCESS = (
    "Riceviamo le richieste di preventivo via email dai clienti. Leggiamo la richiesta e copiamo i dati "
    "del cliente nel gestionale. Controlliamo il listino prezzi per ogni articolo richiesto. Calcoliamo il "
    "totale con gli sconti previsti dal listino. Se lo sconto supera il 10% serve l'approvazione del "
    "titolare. Prepariamo il preventivo in PDF dal gestionale."
)
FACTS = dict(
    trigger="richiesta di preventivo via email", people="Anna prepara, il titolare approva",
    inputs="email in testo libero", decisions="prezzo da listino, sconti oltre il 10%",
    volume_per_week=30, minutes_per_case=35, heaviest_part="calcolo del totale",
    errors="prezzi vecchi", delay_cost="clienti persi", document_types=["preventivo"],
)
DRAFTS = [
    StepDraft(id="s1", title="Leggere la richiesta", quote="Leggiamo la richiesta e copiamo i dati", weight=6),
    StepDraft(id="s2", title="Controllare il listino", quote="Controlliamo il listino prezzi", weight=5),
    StepDraft(id="s3", title="Calcolare il totale", quote="Calcoliamo il totale con gli sconti", weight=8),
    StepDraft(id="s4", title="Approvare lo sconto", quote="serve l'approvazione del titolare", weight=3),
    StepDraft(id="s5", title="Preparare il PDF", quote="Prepariamo il preventivo in PDF", weight=8),
]
FINDING = "Il tempo va soprattutto nel calcolo del totale e nella preparazione del PDF."


def J(**kw):
    base = dict(input="structured", criteria="rules", error_cost="low", authority=False, ready_made=False)
    return Judgement(**{**base, **kw})


JUDGED = StepJudgements(items=[
    JudgedStep(id="s1", judgement=J(input="free", error_cost="medium"), reason="testo libero"),
    JudgedStep(id="s2", judgement=J(), reason="regole"),
    JudgedStep(id="s3", judgement=J(), reason="regole"),
    JudgedStep(id="s4", judgement=J(authority=True), reason="decide il titolare"),
    JudgedStep(id="s5", judgement=J(), reason="regole"),
])
OK = Verdict(unsupported_step_ids=[], finding_supported=True)
QUESTION = Question(fact="systems", text="Quali sistemi usi?", input="text")


class Clock:
    def __init__(self, now=NOW):
        self.now = now

    def __call__(self):
        return self.now


class FailingMailer(FakeMailer):
    def __init__(self):
        super().__init__()
        self.fail = False

    def send(self, **kw):
        if self.fail:
            raise OSError("smtp down")
        super().send(**kw)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def cfg(settings):
    return settings.model_copy(update={
        "allowed_origins": [SITE],
        "partners": {"2m": {"name": "2M Edizioni", "audits": 5}},
    })


@pytest.fixture
def store(clock):
    return MemoryStore(clock=clock)


@pytest.fixture
def llm():
    return FakeLLM({})


@pytest.fixture
def mailer():
    return FailingMailer()


@pytest.fixture
def client(cfg, store, llm, mailer, clock):
    return TestClient(create_app(settings=cfg, store=store, llm=llm, mailer=mailer, clock=clock))


def queue(llm, *items):
    for item in items:
        schema = type(item)
        if isinstance(item, Exception):
            raise TypeError("use queue_error for exceptions")
        llm.replies.setdefault(schema, []).append(item)


def queue_error(llm, schema, exc):
    llm.replies.setdefault(schema, []).append(exc)


def login(client, mailer, email="ana@acme.it", partner=None, ip="1.2.3.4") -> str:
    r = client.post("/access/code", json={"email": email, "lang": "it"},
                    headers={"X-Forwarded-For": ip})
    assert r.status_code == 204, r.text
    code = re.search(r"\((\d{6})\)", mailer.sent[-1]["subject"]).group(1)
    body = {"email": email, "code": code}
    if partner:
        body["partner"] = partner
    r = client.post("/access/verify", json=body)
    assert r.status_code == 200, r.text
    return r.json()["token"]


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def start_audit(client, llm, token, **facts) -> str:
    queue(llm, FactsUpdate(**{**FACTS, **facts}), QUESTION)
    r = client.post("/audits", json={"process_text": PROCESS, "sector": "distribuzione",
                                     "size": "10-49", "lang": "it"}, headers=auth(token))
    assert r.status_code == 200, r.text
    assert r.json()["question"]["fact"] == "systems"
    return r.json()["audit_id"]


def finish_interview(client, llm, token, audit_id):
    queue(llm, FactsUpdate(systems=["email", "gestionale"]))
    r = client.post(f"/audits/{audit_id}/answers", json={"answer": "email e gestionale"},
                    headers=auth(token))
    assert r.status_code == 200, r.text
    assert r.json() == {"question": None}


def queue_map(llm):
    queue(llm, StepsProposal(steps=list(DRAFTS), main_finding=FINDING), JUDGED, OK)


def built_audit(client, llm, token) -> str:
    audit_id = start_audit(client, llm, token)
    finish_interview(client, llm, token, audit_id)
    queue_map(llm)
    r = client.post(f"/audits/{audit_id}/map", headers=auth(token))
    assert r.status_code == 200, r.text
    return audit_id


def test_interview_and_map_calls_use_separate_llms(cfg, store, mailer, clock):
    interview, mapper = FakeLLM({}), FakeLLM({})
    c = TestClient(create_app(settings=cfg, store=store, llm=interview, map_llm=mapper,
                              mailer=mailer, clock=clock))
    token = login(c, mailer)
    audit_id = start_audit(c, interview, token)
    finish_interview(c, interview, token, audit_id)
    queue_map(mapper)
    r = c.post(f"/audits/{audit_id}/map", headers=auth(token))
    assert r.status_code == 200, r.text
    assert {call[0] for call in interview.calls} == {FactsUpdate, type(QUESTION)}
    assert {call[0] for call in mapper.calls} >= {StepsProposal}
    assert not {call[0] for call in mapper.calls} & {FactsUpdate, type(QUESTION)}
    assert not any(call[0] is StepsProposal for call in interview.calls)


# --- happy path ---------------------------------------------------------------------------------

def test_health(client):
    assert client.get("/health").json() == {"ok": True}


def test_full_visit_happy_path(client, llm, mailer, store, cfg):
    token = login(client, mailer, partner="2m")
    audit_id = start_audit(client, llm, token)
    finish_interview(client, llm, token, audit_id)
    queue_map(llm)
    r = client.post(f"/audits/{audit_id}/map", headers=auth(token))
    assert r.status_code == 200
    m = r.json()
    assert m["audit_id"] == audit_id
    assert m["main_finding"] == FINDING
    assert m["partner"] == "2M Edizioni"
    assert [s["id"] for s in m["steps"]] == ["s1", "s2", "s3", "s4", "s5"]
    assert store.load_audit(audit_id).partner == "2m"
    assert store.audits_used("ana@acme.it") == 1

    before = len(mailer.sent)
    r = client.post(f"/audits/{audit_id}/report",
                    json={"name": "Ana", "company": "Acme Srl", "consent": True}, headers=auth(token))
    assert r.status_code == 202, r.text
    sent = mailer.sent[before:]
    assert len(sent) == 2
    visitor, notify = sent
    assert visitor["to"] == "ana@acme.it"
    (fname, pdf, mime), = visitor["attachments"]
    assert mime == "application/pdf" and pdf.startswith(b"%PDF")
    req = store.report_request_for_audit(audit_id)
    link = f"{cfg.public_base_url}/reports/{req.token}"
    assert link in visitor["text"]
    assert notify["to"] == cfg.notify_email
    for part in ("ana@acme.it", "Ana", "Acme Srl", "2M Edizioni", link, FINDING,
                 "Settore: distribuzione", "Dimensione: 10-49 persone"):
        assert part in notify["text"]


def test_get_audit_returns_status_question_and_map(client, llm, mailer):
    token = login(client, mailer)
    audit_id = start_audit(client, llm, token)
    r = client.get(f"/audits/{audit_id}", headers=auth(token))
    assert r.json() == {"status": "interview", "question": QUESTION.model_dump(), "map": None}
    finish_interview(client, llm, token, audit_id)
    queue_map(llm)
    client.post(f"/audits/{audit_id}/map", headers=auth(token))
    body = client.get(f"/audits/{audit_id}", headers=auth(token)).json()
    assert body["status"] == "done" and body["question"] is None
    assert body["map"]["main_finding"] == FINDING


def test_verify_returns_audits_left(client, mailer, llm):
    token = login(client, mailer)
    built_audit(client, llm, token)
    r = client.post("/access/code", json={"email": "ana@acme.it", "lang": "it"})
    code = re.search(r"\((\d{6})\)", mailer.sent[-1]["subject"]).group(1)
    r = client.post("/access/verify", json={"email": "ana@acme.it", "code": code})
    assert r.json()["audits_left"] == 1


# --- access -------------------------------------------------------------------------------------

def test_access_errors_have_codes(client, mailer):
    r = client.post("/access/code", json={"email": "not-an-email", "lang": "it"})
    assert (r.status_code, r.json()) == (422, {"error": "invalid_email"})
    client.post("/access/code", json={"email": "ana@acme.it", "lang": "it"})
    r = client.post("/access/verify", json={"email": "ana@acme.it", "code": "000000"})
    if r.status_code == 200:  # the one-in-a-million real code
        return
    assert (r.status_code, r.json()) == (400, {"error": "wrong_code"})


def test_too_many_attempts_is_429(client, mailer):
    client.post("/access/code", json={"email": "ana@acme.it", "lang": "it"})
    real = re.search(r"\((\d{6})\)", mailer.sent[-1]["subject"]).group(1)
    wrong = "111111" if real != "111111" else "222222"
    codes = [client.post("/access/verify", json={"email": "ana@acme.it", "code": wrong}).status_code
             for _ in range(6)]
    assert codes[-1] == 429
    r = client.post("/access/verify", json={"email": "ana@acme.it", "code": real})
    assert (r.status_code, r.json()) == (429, {"error": "too_many_attempts"})


def test_client_ip_is_rightmost_forwarded_for_entry(client, mailer):
    # The proxy appends the real address on the right; the left entries are written by the client.
    for i in range(10):
        r = client.post("/access/code", json={"email": f"u{i}@acme.it", "lang": "it"},
                        headers={"X-Forwarded-For": f"6.6.6.{i}, 9.9.9.9"})
        assert r.status_code == 204
    r = client.post("/access/code", json={"email": "u10@acme.it", "lang": "it"},
                    headers={"X-Forwarded-For": "7.7.7.7 ,  9.9.9.9 "})
    assert (r.status_code, r.json()) == (429, {"error": "too_many_codes"})
    r = client.post("/access/code", json={"email": "u11@acme.it", "lang": "it"},
                    headers={"X-Forwarded-For": "9.9.9.9, 8.8.8.8"})
    assert r.status_code == 204


def test_client_ip_falls_back_to_peer_address():
    from starlette.requests import Request

    from audit.http import client_ip

    def req(headers, peer=("5.5.5.5", 1234)):
        return Request({"type": "http", "headers": [(k.encode(), v.encode()) for k, v in headers],
                        "client": peer})

    assert client_ip(req([])) == "5.5.5.5"
    assert client_ip(req([("x-forwarded-for", " , ")])) == "5.5.5.5"
    assert client_ip(req([("x-forwarded-for", "1.1.1.1, 2.2.2.2")])) == "2.2.2.2"


def test_code_mail_failure_is_502(client, mailer):
    mailer.fail = True
    r = client.post("/access/code", json={"email": "ana@acme.it", "lang": "it"})
    assert (r.status_code, r.json()) == (502, {"error": "mail_failed"})


def test_code_mail_refusal_logs_the_server_reply_without_addresses(client, mailer, monkeypatch, caplog):
    import smtplib

    def refuse(**kw):
        raise smtplib.SMTPSenderRefused(530, b"5.7.0 Authentication Required. Sender <me@gmail.com>",
                                        "me@gmail.com")
    monkeypatch.setattr(mailer, "send", refuse)
    r = client.post("/access/code", json={"email": "ana@acme.it", "lang": "it"})
    assert r.status_code == 502
    assert "code mail failed: SMTPSenderRefused 530 5.7.0 Authentication Required." in caplog.text
    assert "gmail.com" not in caplog.text and "ana@acme.it" not in caplog.text


def test_audit_requires_session(client, llm, mailer):
    body = {"process_text": PROCESS, "sector": "x", "size": "y", "lang": "it"}
    r = client.post("/audits", json=body)
    assert (r.status_code, r.json()) == (401, {"error": "session"})
    r = client.post("/audits", json=body, headers=auth("forged.token"))
    assert (r.status_code, r.json()) == (401, {"error": "session"})
    token = login(client, mailer)
    audit_id = start_audit(client, llm, token)
    assert client.get(f"/audits/{audit_id}").status_code == 401
    assert client.post(f"/audits/{audit_id}/map").status_code == 401


def test_other_visitor_cannot_read_audit(client, llm, mailer):
    owner = login(client, mailer, "ana@acme.it")
    other = login(client, mailer, "bob@beta.it")
    audit_id = start_audit(client, llm, owner)
    calls = len(llm.calls)
    for method, path, body in [
        ("get", f"/audits/{audit_id}", None),
        ("post", f"/audits/{audit_id}/answers", {"answer": "email"}),
        ("post", f"/audits/{audit_id}/example", {"example_text": "testo"}),
        ("post", f"/audits/{audit_id}/map", None),
        ("post", f"/audits/{audit_id}/report", {"name": "B", "company": "C", "consent": True}),
        ("get", "/audits/does-not-exist", None),
    ]:
        r = client.request(method, path, json=body, headers=auth(other))
        assert (r.status_code, r.json()) == (404, {"error": "not_found"}), path
    assert len(llm.calls) == calls


# --- quota --------------------------------------------------------------------------------------

def test_quota_403_after_two_built_maps(client, llm, mailer):
    token = login(client, mailer)
    built_audit(client, llm, token)
    done = built_audit(client, llm, token)
    calls = len(llm.calls)
    assert client.post(f"/audits/{done}/map", headers=auth(token)).status_code == 200  # stored map
    r = client.post("/audits", json={"process_text": PROCESS, "sector": "x", "size": "y", "lang": "it"},
                    headers=auth(token))
    assert (r.status_code, r.json()) == (403, {"error": "quota"})
    assert len(llm.calls) == calls


def test_partner_raises_quota(client, llm, mailer):
    token = login(client, mailer, partner="2m")
    for _ in range(3):
        built_audit(client, llm, token)
    start_audit(client, llm, token)  # third built map, fourth audit still allowed (quota 5)


def test_unbuilt_audit_does_not_use_quota(client, llm, mailer, store):
    token = login(client, mailer)
    start_audit(client, llm, token)
    assert store.audits_used("ana@acme.it") == 0
    built_audit(client, llm, token)
    built_audit(client, llm, token)
    assert store.audits_used("ana@acme.it") == 2


def test_unbuilt_interviews_are_capped(client, llm, mailer):
    token = login(client, mailer)
    for _ in range(3):  # quota 2 + 1
        start_audit(client, llm, token)
    r = client.post("/audits", json={"process_text": PROCESS, "sector": "x", "size": "y", "lang": "it"},
                    headers=auth(token))
    assert (r.status_code, r.json()) == (403, {"error": "quota"})


def test_audits_per_network_address_are_capped_per_day(client, llm, mailer, store, clock):
    body = {"process_text": PROCESS, "sector": "x", "size": "y", "lang": "it"}
    for i in range(6):
        token = login(client, mailer, email=f"u{i}@acme.it", ip=f"3.3.3.{i}")
        queue(llm, FactsUpdate(**FACTS), QUESTION)
        r = client.post("/audits", json=body, headers={**auth(token), "X-Forwarded-For": "4.4.4.4"})
        assert r.status_code == 200, r.text
    token = login(client, mailer, email="u6@acme.it", ip="3.3.3.6")
    calls = len(llm.calls)
    r = client.post("/audits", json=body, headers={**auth(token), "X-Forwarded-For": "4.4.4.4"})
    assert (r.status_code, r.json()) == (429, {"error": "too_many_audits"})
    assert len(llm.calls) == calls
    assert store.audits_started("u6@acme.it") == 0
    queue(llm, FactsUpdate(**FACTS), QUESTION)
    r = client.post("/audits", json=body, headers={**auth(token), "X-Forwarded-For": "4.4.4.5"})
    assert r.status_code == 200
    clock.now = NOW + timedelta(days=1)
    token = login(client, mailer, email="u7@acme.it", ip="3.3.3.7")
    queue(llm, FactsUpdate(**FACTS), QUESTION)
    r = client.post("/audits", json=body, headers={**auth(token), "X-Forwarded-For": "4.4.4.4"})
    assert r.status_code == 200


def test_map_refused_when_quota_used_by_other_audits(client, llm, mailer):
    token = login(client, mailer)
    waiting = start_audit(client, llm, token)
    finish_interview(client, llm, token, waiting)
    built_audit(client, llm, token)
    built_audit(client, llm, token)
    r = client.post(f"/audits/{waiting}/map", headers=auth(token))
    assert (r.status_code, r.json()) == (403, {"error": "quota"})


def test_failed_start_creates_no_audit(client, llm, mailer, store):
    token = login(client, mailer)
    queue_error(llm, FactsUpdate, LLMOutputError("bad"))
    r = client.post("/audits", json={"process_text": PROCESS, "sector": "x", "size": "y", "lang": "it"},
                    headers=auth(token))
    assert (r.status_code, r.json()) == (502, {"error": "ai_unavailable"})
    assert store.audits_started("ana@acme.it") == 0


# --- map: idempotence and concurrency (Review Focus 4) -----------------------------------------

def test_map_is_idempotent(client, llm, mailer, store):
    token = login(client, mailer)
    audit_id = start_audit(client, llm, token)
    finish_interview(client, llm, token, audit_id)
    queue_map(llm)
    first = client.post(f"/audits/{audit_id}/map", headers=auth(token))
    calls = len(llm.calls)
    second = client.post(f"/audits/{audit_id}/map", headers=auth(token))
    assert second.status_code == 200
    assert second.json() == first.json()
    assert len(llm.calls) == calls
    assert store.audits_used("ana@acme.it") == 1


def test_map_while_building_returns_409(client, llm, mailer, store):
    token = login(client, mailer)
    audit_id = start_audit(client, llm, token)
    finish_interview(client, llm, token, audit_id)
    assert store.claim_map_build(audit_id)  # a first request is still running
    calls = len(llm.calls)
    r = client.post(f"/audits/{audit_id}/map", headers=auth(token))
    assert (r.status_code, r.json()) == (409, {"error": "building"})
    assert len(llm.calls) == calls
    assert client.get(f"/audits/{audit_id}", headers=auth(token)).json()["status"] == "building"


# --- failures and budgets (Review Focus 5) ------------------------------------------------------

def test_llm_failure_during_map_releases_claim_and_quota(client, llm, mailer, store):
    token = login(client, mailer)
    audit_id = start_audit(client, llm, token)
    finish_interview(client, llm, token, audit_id)
    queue_error(llm, StepsProposal, LLMOutputError("bad output"))
    r = client.post(f"/audits/{audit_id}/map", headers=auth(token))
    assert (r.status_code, r.json()) == (502, {"error": "ai_unavailable"})
    assert store.load_audit(audit_id).status == "interview"
    assert store.audits_used("ana@acme.it") == 0
    queue_map(llm)
    r = client.post(f"/audits/{audit_id}/map", headers=auth(token))
    assert r.status_code == 200
    assert store.audits_used("ana@acme.it") == 1


def test_api_error_during_map_is_502(client, llm, mailer, store):
    token = login(client, mailer)
    audit_id = start_audit(client, llm, token)
    finish_interview(client, llm, token, audit_id)
    err = anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.test"))
    queue_error(llm, StepsProposal, err)
    r = client.post(f"/audits/{audit_id}/map", headers=auth(token))
    assert (r.status_code, r.json()) == (502, {"error": "ai_unavailable"})
    assert store.load_audit(audit_id).status == "interview"


def test_llm_failure_during_answer_keeps_state_for_retry(client, llm, mailer, store):
    token = login(client, mailer)
    audit_id = start_audit(client, llm, token)
    before = store.load_audit(audit_id).state
    queue_error(llm, FactsUpdate, LLMOutputError("bad output"))
    r = client.post(f"/audits/{audit_id}/answers", json={"answer": "email e gestionale"},
                    headers=auth(token))
    assert (r.status_code, r.json()) == (502, {"error": "ai_unavailable"})
    assert store.load_audit(audit_id).state == before
    finish_interview(client, llm, token, audit_id)  # same answer again works


def test_audit_budget_hit_in_interview_closes_interview(client, llm, mailer, store):
    token = login(client, mailer)
    audit_id = start_audit(client, llm, token)
    queue_error(llm, FactsUpdate, BudgetExceeded("audit"))
    r = client.post(f"/audits/{audit_id}/answers", json={"answer": "email e gestionale"},
                    headers=auth(token))
    assert (r.status_code, r.json()) == (200, {"question": None})
    state = store.load_audit(audit_id).state
    assert state.pending is None
    assert state.transcript[-1] == (QUESTION.text, "email e gestionale")
    queue_map(llm)
    r = client.post(f"/audits/{audit_id}/map", headers=auth(token))
    assert r.status_code == 200
    assert "systems" in r.json()["missing"]


class MeteredFake:
    """FakeLLM behind the real BudgetMeter: every call is checked and costs 100 tokens."""

    def __init__(self, fake, store, settings):
        self.fake, self.meter = fake, BudgetMeter(store, settings)
        self.keys = []

    def ask(self, *, system, user, schema, audit_id):
        self.meter.check(audit_id)
        out = self.fake.ask(system=system, user=user, schema=schema, audit_id=audit_id)
        self.meter.record(audit_id, 100)
        self.keys.append(audit_id)
        return out


def metered_client(cfg, store, llm, mailer, clock, **update):
    cfg = cfg.model_copy(update=update)
    metered = MeteredFake(llm, store, cfg)
    return TestClient(create_app(settings=cfg, store=store, llm=metered, mailer=mailer, clock=clock)), metered


def test_interview_usage_over_audit_budget_still_builds_map(cfg, store, llm, mailer, clock):
    client, metered = metered_client(cfg, store, llm, mailer, clock, audit_call_budget=2)
    token = login(client, mailer)
    audit_id = start_audit(client, llm, token)
    finish_interview(client, llm, token, audit_id)  # 2 calls used: the interview budget is spent
    assert store.get_usage(audit_id).calls >= 2
    queue_map(llm)
    r = client.post(f"/audits/{audit_id}/map", headers=auth(token))
    assert r.status_code == 200, r.text
    assert set(metered.keys[2:]) == {f"{audit_id}:map"}
    assert store.get_usage(f"{audit_id}:map").calls == 3


def test_map_budget_exhausted_is_502_and_releases_claim(cfg, store, llm, mailer, clock):
    client, _ = metered_client(cfg, store, llm, mailer, clock, map_call_budget=1)
    token = login(client, mailer)
    audit_id = start_audit(client, llm, token)
    finish_interview(client, llm, token, audit_id)
    queue_map(llm)
    r = client.post(f"/audits/{audit_id}/map", headers=auth(token))
    assert (r.status_code, r.json()) == (502, {"error": "ai_unavailable"})
    assert store.load_audit(audit_id).status == "interview"
    assert store.audits_used("ana@acme.it") == 0


def test_save_map_failure_releases_claim(cfg, store, llm, mailer, clock, monkeypatch):
    client = TestClient(create_app(settings=cfg, store=store, llm=llm, mailer=mailer, clock=clock),
                        raise_server_exceptions=False)
    token = login(client, mailer)
    audit_id = start_audit(client, llm, token)
    finish_interview(client, llm, token, audit_id)
    queue_map(llm)

    def boom(*a, **k):
        raise RuntimeError("secret visitor text")

    monkeypatch.setattr(store, "save_map", boom)
    r = client.post(f"/audits/{audit_id}/map", headers=auth(token))
    assert (r.status_code, r.json()) == (500, {"error": "internal"})
    assert "secret" not in r.text
    assert store.load_audit(audit_id).status == "interview"


def test_unhandled_error_logs_only_type(cfg, store, llm, mailer, clock, monkeypatch, caplog):
    client = TestClient(create_app(settings=cfg, store=store, llm=llm, mailer=mailer, clock=clock),
                        raise_server_exceptions=False)
    token = login(client, mailer)
    monkeypatch.setattr(store, "load_audit", lambda *_: (_ for _ in ()).throw(KeyError("visitor text")))
    r = client.get("/audits/x", headers=auth(token))
    assert (r.status_code, r.json()) == (500, {"error": "internal"})
    assert "KeyError" in caplog.text and "visitor text" not in caplog.text
    assert "GET /audits/{audit_id}" in caplog.text and "test_api.py:" in caplog.text  # where it happened


def test_done_audit_map_readable_when_quota_used(client, llm, mailer, store):
    token = login(client, mailer)
    first = built_audit(client, llm, token)
    built_audit(client, llm, token)  # quota (2) now used
    r = client.post(f"/audits/{first}/map", headers=auth(token))
    assert r.status_code == 200 and r.json()["audit_id"] == first


def test_lost_claim_returns_stored_map_when_done(client, llm, mailer, store, monkeypatch):
    token = login(client, mailer)
    audit_id = built_audit(client, llm, token)
    stale = store.load_audit(audit_id)
    stale.status, stale.map = "interview", None  # the route's first read saw an unfinished audit
    real = store.load_audit
    calls = []

    def load(aid):
        calls.append(aid)
        return stale if len(calls) == 1 else real(aid)

    monkeypatch.setattr(store, "load_audit", load)
    r = client.post(f"/audits/{audit_id}/map", headers=auth(token))
    assert r.status_code == 200 and r.json()["audit_id"] == audit_id


def test_daily_budget_returns_503_daily_limit(client, llm, mailer, store, cfg):
    token = login(client, mailer)
    audit_id = start_audit(client, llm, token)
    finish_interview(client, llm, token, audit_id)
    store.add_usage("someone-else", cfg.daily_token_budget)
    calls = len(llm.calls)
    r = client.post("/audits", json={"process_text": PROCESS, "sector": "x", "size": "y", "lang": "it"},
                    headers=auth(token))
    assert (r.status_code, r.json()) == (503, {"error": "daily_limit"})
    r = client.post(f"/audits/{audit_id}/map", headers=auth(token))
    assert (r.status_code, r.json()) == (503, {"error": "daily_limit"})
    assert len(llm.calls) == calls
    assert store.load_audit(audit_id).status == "interview"


def test_daily_budget_hit_inside_map_releases_claim(client, llm, mailer, store):
    token = login(client, mailer)
    audit_id = start_audit(client, llm, token)
    finish_interview(client, llm, token, audit_id)
    queue_error(llm, StepsProposal, BudgetExceeded("day"))
    r = client.post(f"/audits/{audit_id}/map", headers=auth(token))
    assert (r.status_code, r.json()) == (503, {"error": "daily_limit"})
    assert store.load_audit(audit_id).status == "interview"
    assert store.audits_used("ana@acme.it") == 0


def test_daily_budget_hit_during_answer(client, llm, mailer, store):
    token = login(client, mailer)
    audit_id = start_audit(client, llm, token)
    queue_error(llm, FactsUpdate, BudgetExceeded("day"))
    r = client.post(f"/audits/{audit_id}/answers", json={"answer": "email"}, headers=auth(token))
    assert (r.status_code, r.json()) == (503, {"error": "daily_limit"})
    assert store.load_audit(audit_id).state.pending == QUESTION


def test_insufficient_returns_422_and_no_quota_use(client, llm, mailer, store):
    token = login(client, mailer)
    queue(llm, FactsUpdate(**{**FACTS, "decisions": "unknown", "systems": "unknown"}))
    r = client.post("/audits", json={"process_text": "boh, non saprei bene cosa dire qui",
                                     "sector": "x", "size": "y", "lang": "it"}, headers=auth(token))
    assert r.status_code == 200 and r.json()["question"] is None
    audit_id = r.json()["audit_id"]
    calls = len(llm.calls)
    r = client.post(f"/audits/{audit_id}/map", headers=auth(token))
    assert (r.status_code, r.json()) == (422, {"error": "insufficient"})
    assert len(llm.calls) == calls
    assert store.load_audit(audit_id).status == "interview"
    assert store.audits_used("ana@acme.it") == 0


# --- answers and example ------------------------------------------------------------------------

def test_answer_without_pending_question_409(client, llm, mailer):
    token = login(client, mailer)
    audit_id = start_audit(client, llm, token)
    finish_interview(client, llm, token, audit_id)
    r = client.post(f"/audits/{audit_id}/answers", json={"answer": "ancora"}, headers=auth(token))
    assert (r.status_code, r.json()) == (409, {"error": "no_question"})


def test_example_text_on_create_and_route(client, llm, mailer, store):
    token = login(client, mailer)
    queue(llm, FactsUpdate(**FACTS), QUESTION)
    r = client.post("/audits", json={"process_text": PROCESS, "sector": "x", "size": "y", "lang": "it",
                                     "example_text": "Buongiorno, vorrei un preventivo"},
                    headers=auth(token))
    audit_id = r.json()["audit_id"]
    assert store.load_audit(audit_id).state.example_text == "Buongiorno, vorrei un preventivo"
    queue(llm, FactsUpdate())
    r = client.post(f"/audits/{audit_id}/example", json={"example_text": "Gentili, chiedo 3 sedie"},
                    headers=auth(token))
    assert r.status_code == 204
    assert store.load_audit(audit_id).state.example_text == "Gentili, chiedo 3 sedie"
    finish_interview(client, llm, token, audit_id)
    queue_map(llm)
    client.post(f"/audits/{audit_id}/map", headers=auth(token))
    assert "Gentili, chiedo 3 sedie" in llm.calls[-1][2]  # the map saw the example
    r = client.post(f"/audits/{audit_id}/example", json={"example_text": "tardi"}, headers=auth(token))
    assert (r.status_code, r.json()) == (409, {"error": "map_built"})


def test_example_after_interview_runs_fact_extraction(client, llm, mailer, store):
    token = login(client, mailer)
    audit_id = start_audit(client, llm, token)
    finish_interview(client, llm, token, audit_id)
    queue(llm, FactsUpdate(document_types=["ordine"]))
    r = client.post(f"/audits/{audit_id}/example", json={"example_text": "Allego l'ordine n. 12"},
                    headers=auth(token))
    assert r.status_code == 204
    state = store.load_audit(audit_id).state
    assert state.example_text == "Allego l'ordine n. 12"
    assert state.facts.document_types == ["preventivo", "ordine"]
    assert llm.calls[-1][0] is FactsUpdate and "Allego l'ordine n. 12" in llm.calls[-1][2]


@pytest.mark.parametrize("exc", [LLMOutputError("bad"), BudgetExceeded("audit"), BudgetExceeded("day"),
                                 anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.test"))])
def test_example_saved_when_extraction_fails(client, llm, mailer, store, exc):
    token = login(client, mailer)
    audit_id = start_audit(client, llm, token)
    finish_interview(client, llm, token, audit_id)
    facts = store.load_audit(audit_id).state.facts
    queue_error(llm, FactsUpdate, exc)
    r = client.post(f"/audits/{audit_id}/example", json={"example_text": "Allego l'ordine"},
                    headers=auth(token))
    assert r.status_code == 204
    state = store.load_audit(audit_id).state
    assert state.example_text == "Allego l'ordine"
    assert state.facts == facts


def test_unsupported_quotes_twice_leave_audit_open_for_an_example(client, llm, mailer, store):
    token = login(client, mailer)
    audit_id = start_audit(client, llm, token)
    finish_interview(client, llm, token, audit_id)
    bad = [d.model_copy(update={"quote": "parole che il visitatore non ha scritto " + d.id}) for d in DRAFTS]
    queue(llm, StepsProposal(steps=bad, main_finding=FINDING), StepsProposal(steps=bad, main_finding=FINDING))
    r = client.post(f"/audits/{audit_id}/map", headers=auth(token))
    assert (r.status_code, r.json()) == (422, {"error": "insufficient"})
    assert store.load_audit(audit_id).status == "interview"
    assert store.audits_used("ana@acme.it") == 0
    queue(llm, FactsUpdate())
    r = client.post(f"/audits/{audit_id}/example", json={"example_text": "Gentili, chiedo 3 sedie"},
                    headers=auth(token))
    assert r.status_code == 204
    queue_map(llm)
    r = client.post(f"/audits/{audit_id}/map", headers=auth(token))
    assert r.status_code == 200
    assert store.audits_used("ana@acme.it") == 1


# --- report -------------------------------------------------------------------------------------

def test_report_requires_consent_true(client, llm, mailer):
    token = login(client, mailer)
    audit_id = built_audit(client, llm, token)
    for body in ({"name": "Ana", "company": "Acme", "consent": False}, {"name": "Ana", "company": "Acme"}):
        r = client.post(f"/audits/{audit_id}/report", json=body, headers=auth(token))
        assert r.status_code == 422


def test_report_before_map_is_409(client, llm, mailer):
    token = login(client, mailer)
    audit_id = start_audit(client, llm, token)
    r = client.post(f"/audits/{audit_id}/report", json={"name": "Ana", "company": "Acme", "consent": True},
                    headers=auth(token))
    assert (r.status_code, r.json()) == (409, {"error": "no_map"})


def test_report_token_link_serves_html_and_pdf(client, llm, mailer, store):
    token = login(client, mailer)
    audit_id = built_audit(client, llm, token)
    client.post(f"/audits/{audit_id}/report", json={"name": "Ana", "company": "<b>Acme</b>", "consent": True},
                headers=auth(token))
    tok = store.report_request_for_audit(audit_id).token
    r = client.get(f"/reports/{tok}")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert "&lt;b&gt;Acme&lt;/b&gt;" in r.text and "<b>Acme</b>" not in r.text
    assert FINDING in r.text
    assert r.headers["cache-control"] == "private, no-store"
    assert r.headers["x-robots-tag"] == "noindex"
    assert r.headers["content-security-policy"] == (
        "default-src 'none'; style-src 'unsafe-inline'; img-src data:; frame-ancestors 'none'")
    r = client.get(f"/reports/{tok}.pdf")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    assert r.headers["cache-control"] == "private, no-store"
    assert r.headers["x-robots-tag"] == "noindex"


def test_unknown_report_token_404(client):
    assert client.get("/reports/nope").status_code == 404
    r = client.get("/reports/nope.pdf")
    assert (r.status_code, r.json()) == (404, {"error": "not_found"})


def test_second_report_request_reuses_token(client, llm, mailer, store):
    token = login(client, mailer)
    audit_id = built_audit(client, llm, token)
    body = {"name": "Ana", "company": "Acme", "consent": True}
    client.post(f"/audits/{audit_id}/report", json=body, headers=auth(token))
    first = store.report_request_for_audit(audit_id).token
    before = len(mailer.sent)
    r = client.post(f"/audits/{audit_id}/report", json=body, headers=auth(token))
    assert r.status_code == 202
    (resent,) = mailer.sent[before:]  # the visitor only: the owner is notified once
    assert resent["to"] == "ana@acme.it"
    assert f"/reports/{first}" in resent["text"]
    assert store.report_request_by_token(first) is not None


def test_report_sends_capped_at_three(client, llm, mailer, store, cfg):
    token = login(client, mailer)
    audit_id = built_audit(client, llm, token)
    body = {"name": "Ana", "company": "Acme", "consent": True}
    before = len(mailer.sent)
    for _ in range(3):
        assert client.post(f"/audits/{audit_id}/report", json=body, headers=auth(token)).status_code == 202
    r = client.post(f"/audits/{audit_id}/report", json=body, headers=auth(token))
    assert (r.status_code, r.json()) == (429, {"error": "too_many_reports"})
    sent = mailer.sent[before:]
    assert [m["to"] for m in sent].count(cfg.notify_email) == 1
    assert [m["to"] for m in sent].count("ana@acme.it") == 3


def test_report_mail_failure_returns_502_and_keeps_request(client, llm, mailer, store):
    token = login(client, mailer)
    audit_id = built_audit(client, llm, token)
    mailer.fail = True
    r = client.post(f"/audits/{audit_id}/report", json={"name": "Ana", "company": "Acme", "consent": True},
                    headers=auth(token))
    assert (r.status_code, r.json()) == (502, {"error": "mail_failed"})
    req = store.report_request_for_audit(audit_id)
    assert req is not None
    assert client.get(f"/reports/{req.token}").status_code == 200


def test_owner_notified_once_after_first_successful_visitor_mail(client, llm, mailer, store, cfg):
    token = login(client, mailer)
    audit_id = built_audit(client, llm, token)
    body = {"name": "Ana", "company": "Acme", "consent": True}
    before = len(mailer.sent)
    mailer.fail = True
    assert client.post(f"/audits/{audit_id}/report", json=body, headers=auth(token)).status_code == 502
    mailer.fail = False
    assert len(mailer.sent) == before  # nobody was mailed, the owner neither
    assert store.bump_report_sends(audit_id) == 1  # the failed attempt did not count
    store.unbump_report_sends(audit_id)
    assert client.post(f"/audits/{audit_id}/report", json=body, headers=auth(token)).status_code == 202
    assert client.post(f"/audits/{audit_id}/report", json=body, headers=auth(token)).status_code == 202
    sent = [m["to"] for m in mailer.sent[before:]]
    assert sent.count(cfg.notify_email) == 1
    assert sent.count("ana@acme.it") == 2
    assert store.report_request_for_audit(audit_id).notified is True


def test_owner_mail_failure_keeps_flag_false_and_is_retried(client, llm, mailer, store, cfg):
    token = login(client, mailer)
    audit_id = built_audit(client, llm, token)
    body = {"name": "Ana", "company": "Acme", "consent": True}
    real = mailer.send

    def owner_down(**kw):
        if kw["to"] == cfg.notify_email:
            raise OSError("smtp down")
        real(**kw)

    mailer.send = owner_down
    assert client.post(f"/audits/{audit_id}/report", json=body, headers=auth(token)).status_code == 202
    assert store.report_request_for_audit(audit_id).notified is False
    mailer.send = real
    before = len(mailer.sent)
    assert client.post(f"/audits/{audit_id}/report", json=body, headers=auth(token)).status_code == 202
    assert [m["to"] for m in mailer.sent[before:]].count(cfg.notify_email) == 1
    assert store.report_request_for_audit(audit_id).notified is True


# --- admin and jobs -----------------------------------------------------------------------------

def test_admin_requires_token(client, llm, mailer):
    assert client.get("/admin/audits").status_code == 401
    r = client.get("/admin/audits", headers={"X-Admin-Token": "wrong"})
    assert (r.status_code, r.json()) == (401, {"error": "unauthorized"})
    token = login(client, mailer)
    audit_id = built_audit(client, llm, token)
    r = client.get("/admin/audits", headers={"X-Admin-Token": "admin-test-token-0123456789abcdefghij"})
    assert r.status_code == 200
    (row,) = r.json()
    assert row["audit_id"] == audit_id and row["status"] == "done"
    assert row["main_finding"] == FINDING and row["has_report"] is False


def test_cleanup_requires_token_and_deletes_only_old_unrequested(client, llm, mailer, store, clock):
    token = login(client, mailer)
    old = start_audit(client, llm, token)
    reported = built_audit(client, llm, token)
    client.post(f"/audits/{reported}/report", json={"name": "Ana", "company": "Acme", "consent": True},
                headers=auth(token))
    clock.now = NOW + timedelta(days=91)
    token = login(client, mailer)
    recent = start_audit(client, llm, token)
    assert client.post("/jobs/cleanup").status_code == 401
    assert client.post("/jobs/cleanup", headers={"X-Jobs-Token": "admin-test-token-0123456789abcdefghij"}).status_code == 401
    r = client.post("/jobs/cleanup", headers={"X-Jobs-Token": "jobs-test-token-0123456789abcdefghijk"})
    assert r.json() == {"deleted": 1}
    assert store.load_audit(old) is None
    assert store.load_audit(reported) is not None
    assert store.load_audit(recent) is not None


def test_cleanup_deletes_reported_audits_after_twelve_months(client, llm, mailer, store, clock):
    token = login(client, mailer)
    reported = built_audit(client, llm, token)
    client.post(f"/audits/{reported}/report", json={"name": "Ana", "company": "Acme", "consent": True},
                headers=auth(token))
    tok = store.report_request_for_audit(reported).token
    clock.now = NOW + timedelta(days=364)
    assert client.post("/jobs/cleanup", headers={"X-Jobs-Token": "jobs-test-token-0123456789abcdefghijk"}).json() == {"deleted": 0}
    clock.now = NOW + timedelta(days=366)
    assert client.post("/jobs/cleanup", headers={"X-Jobs-Token": "jobs-test-token-0123456789abcdefghijk"}).json() == {"deleted": 1}
    assert store.load_audit(reported) is None
    assert client.get(f"/reports/{tok}").status_code == 404
    assert not store.contact_exists("ana@acme.it")


def test_partner_without_audits_falls_back_to_default_quota(cfg, store, llm, mailer, clock):
    cfg = cfg.model_copy(update={"partners": {"np": {"name": "No Audits"}}})
    client = TestClient(create_app(settings=cfg, store=store, llm=llm, mailer=mailer, clock=clock))
    token = login(client, mailer, partner="np")
    assert client.post("/access/code", json={"email": "ana@acme.it", "lang": "it"}).status_code == 204
    code = re.search(r"\((\d{6})\)", mailer.sent[-1]["subject"]).group(1)
    r = client.post("/access/verify", json={"email": "ana@acme.it", "code": code, "partner": "np"})
    assert r.json()["audits_left"] == cfg.audits_per_email
    audit_id = built_audit(client, llm, token)
    assert client.get(f"/audits/{audit_id}", headers=auth(token)).json()["map"]["partner"] == "No Audits"


@pytest.mark.parametrize("field,value", [("name", "Ana\r\nBcc: x@y.it"), ("company", "Acme\nSrl"),
                                         ("company", "Acme\x00"), ("name", "Ana\tB")])
def test_report_rejects_control_characters(client, llm, mailer, field, value):
    token = login(client, mailer)
    audit_id = built_audit(client, llm, token)
    body = {"name": "Ana", "company": "Acme", "consent": True, field: value}
    r = client.post(f"/audits/{audit_id}/report", json=body, headers=auth(token))
    assert (r.status_code, r.json()) == (422, {"error": "invalid_request"})


def test_notification_subject_is_one_line():
    from audit.http import one_line

    assert one_line("Acme\r\nBcc: x@y.it") == "Acme Bcc: x@y.it"
    assert one_line("Rossi & Figli Srl") == "Rossi & Figli Srl"


def test_mail_from_required_with_smtp_host(cfg, store, llm):
    with pytest.raises(RuntimeError, match="MAIL_FROM"):
        create_app(settings=cfg.model_copy(update={"smtp_host": "smtp.test"}), store=store, llm=llm)


# --- edge ---------------------------------------------------------------------------------------

def test_length_limits_rejected(client, llm, mailer):
    token = login(client, mailer)
    base = {"process_text": PROCESS, "sector": "x", "size": "y", "lang": "it"}
    for over in ({"process_text": "x" * 5000}, {"process_text": "troppo corto"},
                 {"example_text": "x" * 6001}, {"lang": "fr"}):
        r = client.post("/audits", json={**base, **over}, headers=auth(token))
        assert (r.status_code, r.json()) == (422, {"error": "invalid_request"}), over
    audit_id = start_audit(client, llm, token)
    r = client.post(f"/audits/{audit_id}/answers", json={"answer": "x" * 2001}, headers=auth(token))
    assert r.status_code == 422
    r = client.post(f"/audits/{audit_id}/example", json={"example_text": "x" * 6001}, headers=auth(token))
    assert r.status_code == 422
    finish_interview(client, llm, token, audit_id)
    queue_map(llm)
    client.post(f"/audits/{audit_id}/map", headers=auth(token))
    r = client.post(f"/audits/{audit_id}/report", json={"name": "x" * 121, "company": "Acme", "consent": True},
                    headers=auth(token))
    assert r.status_code == 422


def test_cors_rejects_unknown_origin(client):
    r = client.get("/health", headers={"Origin": "http://evil.test"})
    assert "access-control-allow-origin" not in r.headers
    r = client.options("/audits", headers={"Origin": "http://evil.test",
                                           "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in r.headers
    r = client.get("/health", headers={"Origin": SITE})
    assert r.headers["access-control-allow-origin"] == SITE
    r = client.options("/audits", headers={"Origin": SITE, "Access-Control-Request-Method": "POST",
                                           "Access-Control-Request-Headers": "authorization,content-type"})
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == SITE


def test_create_app_refuses_without_api_key_or_mailer(cfg, store, llm, mailer):
    with pytest.raises(RuntimeError):
        create_app(settings=cfg, store=store, mailer=mailer)
    with pytest.raises(RuntimeError):
        create_app(settings=cfg, store=store, llm=llm)
    keyed = cfg.model_copy(update={"anthropic_api_key": "sk-test", "smtp_host": "smtp.test",
                                   "mail_from": "audit@example.test"})
    assert create_app(settings=keyed, store=store) is not None  # builds, sends nothing


# --- review fixes: proxy hops, body size, configuration ----------------------------------------

def test_client_ip_with_two_proxy_hops():
    from starlette.requests import Request as StarletteRequest

    from audit.http import client_ip

    def req(headers):
        return StarletteRequest({"type": "http", "headers": [(k.encode(), v.encode()) for k, v in headers],
                                 "client": ("5.5.5.5", 1)})

    two = [("x-forwarded-for", "6.6.6.6, 1.1.1.1, 2.2.2.2")]
    assert client_ip(req(two), 2) == "1.1.1.1"  # the proxy in front of Render wrote 2.2.2.2
    assert client_ip(req([("x-forwarded-for", "2.2.2.2")]), 2) == "5.5.5.5"  # too short: the peer


def test_admin_client_ip_shows_what_the_service_receives(client):
    assert client.get("/admin/client-ip").status_code == 401
    r = client.get("/admin/client-ip", headers={"X-Admin-Token": "admin-test-token-0123456789abcdefghij",
                                                 "X-Forwarded-For": "1.2.3.4, 9.9.9.9"})
    assert r.json() == {"x_forwarded_for": "1.2.3.4, 9.9.9.9", "peer": "testclient",
                        "proxy_hops": 1, "chosen": "9.9.9.9"}


def test_body_over_64_kb_refused_with_content_length(client):
    big = b'{"email": "' + b"a" * (65 * 1024) + b'@x.it", "lang": "it"}'
    r = client.post("/access/code", content=big, headers={"Content-Type": "application/json",
                                                          "Origin": SITE})
    assert (r.status_code, r.json()) == (413, {"error": "too_large"})
    assert r.headers["access-control-allow-origin"] == SITE  # the page can read the error


def test_body_over_64_kb_refused_when_streamed(client):
    def chunks():  # no Content-Length: sent chunked
        for _ in range(80):
            yield b"x" * 1024

    r = client.post("/access/code", content=chunks(), headers={"Content-Type": "application/json"})
    assert (r.status_code, r.json()) == (413, {"error": "too_large"})


def test_body_under_limit_still_reaches_the_route(client, mailer):
    assert login(client, mailer)  # an ordinary request is replayed intact


def test_create_app_refuses_memory_store_unless_allowed(cfg, llm, mailer):
    from audit.config import ConfigError

    with pytest.raises(ConfigError, match="DATABASE_URL"):
        create_app(settings=cfg, llm=llm, mailer=mailer)
    dev = cfg.model_copy(update={"allow_memory_store": True})
    assert create_app(settings=dev, llm=llm, mailer=mailer) is not None


def test_app_from_env_stops_with_short_message(monkeypatch, capsys):
    import logging

    from audit import api

    for k in ("SESSION_SECRET", "ADMIN_TOKEN", "JOBS_TOKEN", "PUBLIC_BASE_URL", "NOTIFY_EMAIL",
              "DATABASE_URL", "ANTHROPIC_API_KEY", "SMTP_HOST", "MAIL_FROM"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SESSION_SECRET", "short-but-secret")
    monkeypatch.setenv("SMTP_PORT", "")
    logger = logging.getLogger("audit")
    monkeypatch.setattr(logger, "handlers", [])
    monkeypatch.setattr(logger, "propagate", True)
    monkeypatch.setattr(logger, "level", logger.level)
    with pytest.raises(SystemExit) as info:
        api.app_from_env()
    assert info.value.code == 1
    err = capsys.readouterr().err
    assert err.startswith("The service cannot start:")
    assert "SESSION_SECRET: is too short" in err and "ADMIN_TOKEN: is not set" in err
    assert "short-but-secret" not in err and "Traceback" not in err


def test_unreachable_database_reported_without_the_url(cfg, llm, mailer, monkeypatch):
    import psycopg

    from audit.config import ConfigError
    from audit.store import PgStore

    url = "postgresql://user:hunter2@127.0.0.1:1/nodb"

    def fail(self):  # what the driver says may quote the connection string
        raise psycopg.OperationalError(f"connection failed: {url}")

    monkeypatch.setattr(PgStore, "apply_schema", fail)
    app = create_app(settings=cfg.model_copy(update={"database_url": url}), llm=llm, mailer=mailer)
    with pytest.raises(ConfigError) as info:
        with TestClient(app):
            pass
    assert "DATABASE_URL: cannot reach the database" in str(info.value)
    assert "hunter2" not in str(info.value)


def test_parallel_map_builds_cannot_pass_the_quota(client, llm, mailer, store):
    token = login(client, mailer)
    ids = [start_audit(client, llm, token) for _ in range(3)]  # quota 2 + one unbuilt
    for audit_id in ids:
        finish_interview(client, llm, token, audit_id)
    assert store.claim_map_build(ids[0]) and store.claim_map_build(ids[1])  # two builds running
    r = client.post(f"/audits/{ids[2]}/map", headers=auth(token))
    assert (r.status_code, r.json()) == (403, {"error": "quota"})
    assert store.load_audit(ids[2]).status == "interview"


def test_alias_shares_the_quota(client, llm, mailer):
    token = login(client, mailer, email="ana@acme.it")
    built_audit(client, llm, token)
    built_audit(client, llm, token)
    alias = login(client, mailer, email="ana+2@acme.it", ip="1.2.3.5")
    r = client.post("/audits", json={"process_text": PROCESS, "sector": "x", "size": "y", "lang": "it"},
                    headers=auth(alias))
    assert (r.status_code, r.json()) == (403, {"error": "quota"})


def test_report_page_headers(client, llm, mailer):
    from audit.routes.report_routes import REPORT_HEADERS

    assert REPORT_HEADERS["Referrer-Policy"] == "no-referrer"
    assert "frame-ancestors 'none'" in REPORT_HEADERS["Content-Security-Policy"]


# --- admin: rebuild a stored audit's map from the same answers --------------------------------------

ADMIN = {"X-Admin-Token": "admin-test-token-0123456789abcdefghij"}


def test_rebuild_requires_the_admin_token_and_a_known_audit(client, llm, mailer):
    token = login(client, mailer)
    audit_id = built_audit(client, llm, token)
    assert client.post(f"/admin/audits/{audit_id}/rebuild").status_code == 401
    assert client.post(f"/admin/audits/{audit_id}/rebuild", headers={"X-Admin-Token": "wrong"}).status_code == 401
    assert client.post(f"/admin/audits/{audit_id}/rebuild", headers=auth(token)).status_code == 401
    assert client.post("/admin/audits/nope/rebuild", headers=ADMIN).status_code == 404


def test_rebuild_returns_the_new_map_and_leaves_the_stored_one_and_the_quota_alone(client, llm, mailer, store):
    token = login(client, mailer)
    audit_id = built_audit(client, llm, token)
    before = store.load_audit(audit_id)
    used = store.audits_used("ana@acme.it")
    keys, ask = set(), llm.ask
    llm.ask = lambda **kw: (keys.add(kw["audit_id"]), ask(**kw))[1]
    queue_map(llm)
    r = client.post(f"/admin/audits/{audit_id}/rebuild", headers=ADMIN)
    assert r.status_code == 200
    body = r.json()
    assert body["before"] == before.map.model_dump(mode="json")
    assert body["after"]["audit_id"] == audit_id and len(body["after"]["steps"]) >= 3
    assert all(s["role"] is None or 1 <= s["role"]["rule"] <= 6 for s in body["after"]["steps"])
    after = store.load_audit(audit_id)
    assert after.map == before.map and after.status == "done" and after.state == before.state
    assert store.audits_used("ana@acme.it") == used
    # its own usage key each time: the first build's map budget does not block a rebuild
    assert len(keys) == 1 and next(iter(keys)).startswith(f"{audit_id}:rebuild-") and next(iter(keys)).endswith(":map")


def test_rebuild_of_an_unfinished_audit_works_from_its_state(client, llm, mailer, store):
    token = login(client, mailer)
    audit_id = start_audit(client, llm, token)
    finish_interview(client, llm, token, audit_id)
    queue_map(llm)
    r = client.post(f"/admin/audits/{audit_id}/rebuild", headers=ADMIN)
    assert r.status_code == 200 and r.json()["before"] is None
    assert store.load_audit(audit_id).status == "interview"


def test_rebuild_ai_failure_is_502(client, llm, mailer):
    token = login(client, mailer)
    audit_id = built_audit(client, llm, token)
    queue_error(llm, StepsProposal, LLMOutputError("bad output"))
    r = client.post(f"/admin/audits/{audit_id}/rebuild", headers=ADMIN)
    assert r.status_code == 502 and r.json()["error"] == "ai_unavailable"
