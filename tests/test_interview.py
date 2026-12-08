import pytest

from audit.facts import enough_for_map, missing_facts
from audit.interview import AuditState, FactsUpdate, absorb_answer, absorb_example, start
from audit.llm import BudgetExceeded
from fakes import FakeLLM
from audit.schemas import UNKNOWN, Facts, Question

PROCESS = ("Riceviamo le richieste di preventivo via email. Le legge Anna e prepara il preventivo "
           "con il listino.")


def state(**kw) -> AuditState:
    base = dict(audit_id="a1", lang="it", process_text=PROCESS, sector="distribuzione", size="10-49")
    return AuditState(**{**base, **kw})


def Q(fact="trigger", input="text", options=None, text="Come ti arriva la richiesta?"):
    return Question(fact=fact, text=text, input=input, options=options or [])


def schemas(llm: FakeLLM) -> list[type]:
    return [c[0] for c in llm.calls]


def test_start_fills_facts_from_description_and_asks_first_missing():
    s = state(example_text="Buongiorno, vorrei un preventivo per 20 sedie.")
    llm = FakeLLM({
        FactsUpdate: [FactsUpdate(trigger="richiesta via email", people="Anna")],
        Question: [Q(fact="inputs", text="Cosa c'è scritto di solito nella richiesta?")],
    })
    q = start(s, llm)
    assert s.facts.trigger == "richiesta via email"
    assert s.facts.people == "Anna"
    assert q.fact == missing_facts(s.facts)[0] == "inputs"
    assert s.pending == q
    assert s.asked == 1
    assert schemas(llm) == [FactsUpdate, Question]
    _, system, user = llm.calls[0]
    assert PROCESS in user and "20 sedie" in user
    assert PROCESS not in system and "20 sedie" not in system


def test_question_fact_forced_by_code():
    s = state()
    llm = FakeLLM({FactsUpdate: [FactsUpdate(trigger="email")],
                   Question: [Q(fact="errors", text="Cosa va storto?")]})
    q = start(s, llm)
    assert q.fact == "people"
    assert s.pending.fact == "people"


def test_question_prompt_names_the_fact_to_ask():
    s = state()
    llm = FakeLLM({FactsUpdate: [FactsUpdate(trigger="email")], Question: [Q(fact="people")]})
    start(s, llm)
    _, system, _ = llm.calls[1]
    assert "people" in system
    assert "tu" in system


@pytest.mark.parametrize("fact", ["volume_per_week", "minutes_per_case"])
@pytest.mark.parametrize("llm_input,options", [("text", []), ("choice", ["poche", "tante"])])
def test_number_fact_forces_number_input(fact, llm_input, options):
    before = {"volume_per_week": None} if fact == "volume_per_week" else {"volume_per_week": 30}
    s = state(facts=Facts(trigger="email", people="Anna", inputs="testo", decisions="listino", **before))
    llm = FakeLLM({FactsUpdate: [FactsUpdate()],
                   Question: [Q(fact=fact, input=llm_input, options=options)]})
    q = start(s, llm)
    assert q.fact == fact
    assert q.input == "number"
    assert q.options == []


def test_text_fact_never_gets_number_input():
    s = state()
    llm = FakeLLM({FactsUpdate: [FactsUpdate()], Question: [Q(fact="trigger", input="number")]})
    q = start(s, llm)
    assert q.input == "text"


@pytest.mark.parametrize("answer", ["non lo so", "Non lo so.", "boh", "don't know", "", "  ?  ",
                                    "I don't know!", "non saprei", "Nessuna idea"])
@pytest.mark.parametrize("fact", ["volume_per_week", "systems", "errors"])
def test_dont_know_stores_unknown(answer, fact):
    s = state(pending=Q(fact=fact, input="number" if fact == "volume_per_week" else "text"), asked=3)
    llm = FakeLLM({Question: [Q(fact="trigger")]})
    q = absorb_answer(s, answer, llm)
    assert getattr(s.facts, fact) == UNKNOWN
    assert FactsUpdate not in schemas(llm)
    assert s.transcript[-1] == ("Come ti arriva la richiesta?", answer)
    assert q is not None and s.asked == 4


def test_answer_can_fill_several_facts():
    s = state(pending=Q(fact="trigger"), asked=1)
    llm = FakeLLM({
        FactsUpdate: [FactsUpdate(trigger="email dei clienti", people="Anna, decide il titolare",
                                  systems=["email", "Excel"])],
        Question: [Q(fact="trigger")],
    })
    q = absorb_answer(s, "Arrivano per email, le segue Anna ma decide il titolare. Usiamo Excel.", llm)
    assert s.facts.trigger == "email dei clienti"
    assert s.facts.people == "Anna, decide il titolare"
    assert s.facts.systems == ["email", "Excel"]
    assert q.fact == "inputs"
    assert s.transcript == [("Come ti arriva la richiesta?",
                             "Arrivano per email, le segue Anna ma decide il titolare. Usiamo Excel.")]
    assert s.asked == 2
    _, system, user = llm.calls[0]
    assert "Usiamo Excel" in user and "Usiamo Excel" not in system


def test_stops_at_ten_questions():
    s = state(pending=Q(fact="trigger"), asked=10)  # the pending question is the tenth
    llm = FakeLLM({FactsUpdate: [FactsUpdate(trigger="email")]})
    assert absorb_answer(s, "per email", llm) is None
    assert s.pending is None
    assert s.asked == 10
    assert Question not in schemas(llm)
    assert missing_facts(s.facts)  # still facts missing, but the interview is over


def test_full_interview_never_exceeds_ten_questions():
    s = state()
    llm = FakeLLM({FactsUpdate: [FactsUpdate()] * 20, Question: [Q(fact="trigger")] * 20})
    q = start(s, llm)
    rounds = 0
    while q is not None:
        rounds += 1
        q = absorb_answer(s, "una risposta qualsiasi ma lunga", llm)
    assert s.asked == 10
    assert rounds == s.asked
    assert schemas(llm).count(Question) == s.asked


def test_no_question_when_description_covers_everything():
    s = state()
    full = FactsUpdate(trigger="email", people="Anna", inputs="testo", decisions="listino",
                       volume_per_week=30, minutes_per_case=35, heaviest_part="calcolo",
                       errors="prezzi", delay_cost="clienti persi", systems=["email"])
    llm = FakeLLM({FactsUpdate: [full]})
    assert start(s, llm) is None
    assert s.pending is None and s.asked == 0


def test_unextracted_answers_become_unknown():
    s = state(pending=Q(fact="errors"), asked=1)
    llm = FakeLLM({FactsUpdate: [FactsUpdate()], Question: [Q()]})
    absorb_answer(s, "Ogni tanto sbagliamo il prezzo", llm)
    assert s.facts.errors == UNKNOWN
    assert s.transcript[-1][1] == "Ogni tanto sbagliamo il prezzo"

    s = state(pending=Q(fact="minutes_per_case", input="number"), asked=1)
    llm = FakeLLM({FactsUpdate: [FactsUpdate()], Question: [Q()]})
    absorb_answer(s, "dipende molto", llm)
    assert s.facts.minutes_per_case == UNKNOWN


def test_number_in_words_is_extracted_by_llm():
    s = state(pending=Q(fact="volume_per_week", input="number"), asked=1)
    llm = FakeLLM({FactsUpdate: [FactsUpdate(volume_per_week=35)], Question: [Q()]})
    absorb_answer(s, "circa 30-40", llm)
    assert s.facts.volume_per_week == 35
    assert "circa 30-40" in llm.calls[0][2]


@pytest.mark.parametrize("bad", [0, -5, float("nan"), float("inf")])
def test_invalid_numbers_become_unknown(bad):
    s = state(pending=Q(fact="volume_per_week", input="number"), asked=1)
    llm = FakeLLM({FactsUpdate: [FactsUpdate(volume_per_week=bad)], Question: [Q()]})
    absorb_answer(s, "tante", llm)
    assert s.facts.volume_per_week == UNKNOWN


def test_zero_does_not_overwrite_known_number():
    s = state(facts=Facts(volume_per_week=30), pending=Q(fact="people"), asked=1)
    llm = FakeLLM({FactsUpdate: [FactsUpdate(volume_per_week=0, people="Anna")], Question: [Q()]})
    absorb_answer(s, "Anna", llm)
    assert s.facts.volume_per_week == 30


def test_ten_unreadable_answers_never_make_a_map():
    from audit.mapper import Insufficient, StepsProposal, build_map
    s = state(pending=Q(fact="trigger"), asked=1)
    llm = FakeLLM({FactsUpdate: [FactsUpdate()] * 10, Question: [Q()] * 10})
    for a in ["lorem ipsum", "non ho capito"] * 5:
        if s.pending is None:
            break
        absorb_answer(s, a, llm)
    assert not enough_for_map(s.facts)
    with pytest.raises(Insufficient):
        build_map(s, llm, None)
    assert StepsProposal not in schemas(llm)


def test_extraction_does_not_erase_known_facts():
    s = state(facts=Facts(trigger="email", volume_per_week=30), pending=Q(fact="people"), asked=1)
    llm = FakeLLM({FactsUpdate: [FactsUpdate(trigger=UNKNOWN, volume_per_week=-1, people="Anna")],
                   Question: [Q()]})
    absorb_answer(s, "Anna", llm)
    assert s.facts.trigger == "email"
    assert s.facts.volume_per_week == 30
    assert s.facts.people == "Anna"


def test_budget_exceeded_propagates_and_leaves_state_unchanged():
    s = state(pending=Q(fact="trigger"), asked=1)
    before = s.model_copy(deep=True)
    llm = FakeLLM({FactsUpdate: [BudgetExceeded("audit")]})
    with pytest.raises(BudgetExceeded):
        absorb_answer(s, "per email", llm)
    assert s == before


def test_answer_without_pending_question_is_ignored():
    s = state()
    llm = FakeLLM({})
    assert absorb_answer(s, "ciao", llm) is None
    assert s.transcript == [] and llm.calls == []


def test_example_after_interview_reads_facts_from_it():
    s = state(facts=Facts(trigger="email", document_types=["preventivo"]), asked=3)
    llm = FakeLLM({FactsUpdate: [FactsUpdate(document_types=["ordine"], inputs="email con allegato")]})
    absorb_example(s, "Buongiorno, allego l'ordine n. 12", llm)
    assert s.example_text == "Buongiorno, allego l'ordine n. 12"
    assert s.facts.document_types == ["preventivo", "ordine"]
    assert s.facts.inputs == "email con allegato" and s.facts.trigger == "email"
    assert s.asked == 3 and s.pending is None
    import json
    payload = json.loads(llm.calls[0][2])
    assert payload["example_text"] == "Buongiorno, allego l'ordine n. 12"
    assert "answer" not in payload


def test_example_extraction_failure_leaves_state_unchanged():
    s = state(facts=Facts(trigger="email"))
    before = s.model_copy(deep=True)
    llm = FakeLLM({FactsUpdate: [BudgetExceeded("audit")]})
    with pytest.raises(BudgetExceeded):
        absorb_example(s, "testo", llm)
    assert s == before
