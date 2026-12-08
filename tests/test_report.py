import re
from markupsafe import escape

import pytest

from audit.config import Settings
from audit.i18n import t
from audit.numbers import compute_build, compute_numbers
from audit.report import map_svg, report_html, report_pdf
from audit.roles import assign_role
from audit.schemas import Facts, Judgement, ProcessMap, Step


def J(**kw):
    base = dict(input="structured", criteria="rules", error_cost="low", authority=False, ready_made=False)
    return Judgement(**{**base, **kw})


def step(id, weight, title=None, to_verify=False, **jkw):
    if to_verify:
        return Step(id=id, title=title or id, quote="q", weight=weight, applies_to_share=1.0,
                    judgement=None, role=None, reason="r", to_verify=True)
    j = J(**jkw)
    return Step(id=id, title=title or id, quote="q", weight=weight, applies_to_share=1.0,
                judgement=j, role=assign_role(j), reason="because")


def steps_b():
    return [
        step("s1", 6, "Read the request", input="free", error_cost="high"),
        step("s2", 5, "Look up prices"),
        step("s3", 8, "Write the quote", ready_made=True),
        step("s4", 3, "Approve discounts", authority=True),
        step("s5", 8, "Send the quote"),
        step("s6", 5, "Chase the client"),
    ]


def facts(volume=30, minutes=35):
    return Facts(volume_per_week=volume, minutes_per_case=minutes, systems=["email", "price list"],
                 document_types=["quote"], errors="SECRET-ERROR-TEXT")


def make(steps=None, f=None, lang="it", partner=None, numbers=True, **kw):
    steps = steps or steps_b()
    f = f or facts()
    return ProcessMap(audit_id="a1", lang=lang, main_finding="Most time goes into the quotes.", steps=steps,
                      numbers=compute_numbers(f, steps) if numbers else None,
                      build=compute_build(f, steps), missing=["delay_cost"], partner=partner, **kw), f


def html_for(m, f, settings, **kw):
    return report_html(m, name="Anna", company="Rossi Srl", settings=settings, facts=f, **kw)


def test_estimate_notice_at_top_and_bottom(settings):
    m, f = make()
    html = html_for(m, f, settings)
    assert html.count(escape(t("it", "estimate_notice"))) == 2


def test_partner_notice_names_partner(settings):
    m, f = make(partner="2M Edizioni")
    s = settings.model_copy(update={"partners": {}})
    html = html_for(m, f, s)
    assert html.count(escape(t("it", "estimate_notice_partner", partner="2M Edizioni"))) == 2


@pytest.mark.parametrize("lang", ["it", "en"])
def test_no_euro_sign_anywhere(settings, lang):
    m, f = make(lang=lang)
    html = html_for(m, f, settings)
    assert "€" not in html and "EUR" not in html


def test_visitor_text_is_escaped(settings):
    evil = "<script>alert(1)</script>"
    steps = steps_b()
    steps[0] = steps[0].model_copy(update={"title": evil})
    m, f = make(steps=steps)
    html = html_for(m, f, settings)
    assert evil not in html and "<script" not in html
    assert escape(evil) in html
    svg = map_svg(m)
    assert evil not in svg and "&lt;script&gt;" in svg


def test_hours_shown_as_range_cautious_to_expected(settings):
    m, f = make()
    n = m.numbers
    html = html_for(m, f, settings)
    high, low = round(n.hours_after_cautious), round(n.hours_after_expected)
    assert high >= low
    assert escape(t("it", "n_hours_after", high=high, low=low, after=t("it", "after_with_ai"))) in html
    assert t("it", "n_hours_today", n=round(n.hours_today)) in html
    assert escape(t("it", "expected_after_monitoring")) in html
    assert t("it", "n_cases_month", n=round(n.cases_per_month)) in html
    assert "SECRET-ERROR-TEXT" not in html


def test_map_without_numbers_shows_no_numbers_text_and_no_zero_hours(settings):
    f = facts("unknown", "unknown")
    m, f = make(f=f, numbers=False)
    html = html_for(m, f, settings)
    assert t("it", "no_numbers") in html
    assert t("it", "n_hours_today", n=0) not in html
    assert "Ore al mese" not in html


def test_to_verify_step_has_label_and_no_role(settings):
    steps = steps_b()
    steps[1] = step("s2", 5, "Look up prices", to_verify=True)
    m, f = make(steps=steps)
    html = html_for(m, f, settings)
    assert t("it", "to_verify") in html
    row = re.search(r"<tr[^>]*data-step=\"s2\".*?</tr>", html, re.S).group(0)
    for k in ("role_rules", "role_ai", "role_person"):
        assert t("it", k) not in row
    assert t("it", "to_verify") in row


def test_buy_and_build_sections(settings):
    m, f = make()
    assert m.build.buy_step_ids == ["s3"]
    html = html_for(m, f, settings)
    buy = re.search(r'<ul class="buy">(.*?)</ul>', html, re.S).group(1)
    build = re.search(r'<ul class="build">(.*?)</ul>', html, re.S).group(1)
    assert "Write the quote" in buy and "Write the quote" not in build
    assert "Read the request" in build
    assert t("it", "size_medium") in html or t("it", "size_small") in html


def test_svg_has_one_shape_per_step():
    steps = steps_b()
    steps[1] = step("s2", 5, "V", to_verify=True)
    m, _ = make(steps=steps)
    svg = map_svg(m)
    roles = [s.role.main if s.role else None for s in steps]
    assert svg.count("<rect") - 1 == roles.count("rules")  # one background rect
    helped = [s for s in steps if s.role and s.role.main != "ai" and s.role.also.startswith("ai_")]
    assert svg.count("data-ai-help") == len(helped) == 1  # the approval step: AI prepares the material
    assert svg.count("<polygon") == roles.count("ai") + len(helped)
    assert svg.count("<circle") == roles.count("person") + 1
    assert svg.count("stroke-dasharray") == 1
    assert 'role="img"' in svg and '<title id="map-title">' in svg and "#0C1626" in svg


def test_svg_wraps_at_four_per_row():
    steps = [step(f"s{i}", 1, f"Step {i}") for i in range(5)]
    m, _ = make(steps=steps)
    svg = map_svg(m)
    ys = {y for y in re.findall(r'data-row="(\d+)"', svg)}
    assert ys == {"0", "1"}
    assert len(re.findall(r'data-row="0"', svg)) == 4


def test_svg_title_id_and_label_truncation():
    steps = steps_b()
    steps[0] = steps[0].model_copy(update={"title": "word " * 40})
    m, _ = make(steps=steps)
    svg = map_svg(m)
    assert '<title id="map-title">' in svg and 'aria-labelledby="map-title"' in svg
    g = re.search(r'<g data-row="0" data-step="s1">.*?</g>', svg, re.S).group(0)
    assert g.count('font-size="20"') == 3 and "…" in g


def test_check_and_ai_help_are_separate_lines():
    from audit.report import _ai_help_label, _check_label

    ai_rules = step("a", 5, input="free", criteria="rules", error_cost="medium")
    assert (ai_rules.role.main, ai_rules.role.also) == ("ai", "rules_check")
    assert _check_label("it", ai_rules) == t("it", "rules_check") + " · " + t("it", "person_uncertain")
    assert _check_label("it", ai_rules).startswith("Le regole software verificano il risultato")
    assert _ai_help_label("it", ai_rules) == ""

    rules_exc = step("b", 5, criteria="rules_with_exceptions", error_cost="low")
    assert _check_label("it", rules_exc) == t("it", "person_sample")
    assert _ai_help_label("it", rules_exc) == t("it", "ai_exceptions")

    helped = step("c", 5, input="free", criteria="judgement", authority=True)
    assert helped.role.main == "person"
    assert _check_label("it", helped) == ""
    assert _ai_help_label("it", helped) == t("it", "ai_prepares")
    assert not _ai_help_label("it", helped).startswith("Aiuto")

    plain = step("d", 5)
    assert _check_label("it", plain) == "" and _ai_help_label("it", plain) == ""
    assert "ingegnere" not in t("it", "person_all")
    assert t("it", "col_ai_help") == "Aiuto dell'AI" and t("en", "col_ai_help") == "AI help"


def test_report_table_has_ai_help_column(settings):
    m, f = make()
    html = html_for(m, f, settings)
    assert escape(t("it", "col_ai_help")) in html
    row = re.search(r'<tr[^>]*data-step="s4".*?</tr>', html, re.S).group(0)
    assert escape(t("it", "ai_prepares")) in row and "Aiuto:" not in row


def test_report_figures_come_from_numbers(settings):
    m, f = make()
    other = f.model_copy(update={"volume_per_week": 999, "minutes_per_case": 888})
    html = html_for(m, other, settings)
    assert t("it", "n_cases_week", n=30) in html and t("it", "n_minutes_case", n=35) in html
    assert "999" not in html and "888" not in html


def test_first_step_is_largest_saving_build_step(settings):
    m, f = make()
    html = html_for(m, f, settings)
    sec = re.search(r'<section class="first-step">(.*?)</section>', html, re.S).group(1)
    assert t("it", "first_step_none") not in sec
    assert any(s.title in sec for s in m.steps if s.id in m.build.build_step_ids)


def test_english_report_has_english_text(settings):
    m, f = make(lang="en")
    html = html_for(m, f, settings)
    assert t("en", "extendable_plain") in html and t("it", "extendable_plain") not in html
    assert "notify@example.test" in html


def test_report_names_the_provider_only_when_brand_name_is_set(settings):
    m, f = make(lang="it")
    assert t("it", "extendable_plain") in html_for(m, f, settings)
    named = settings.model_copy(update={"brand_name": "Acme"})
    assert t("it", "extendable", brand="Acme") in html_for(m, f, named)


def test_signed_adds_the_name_only_when_set():
    from audit.i18n import signed
    assert signed("Ciao.", "") == "Ciao."
    assert signed("Ciao.", " Acme ") == "Ciao.\n\nAcme"


def test_pdf_bytes_start_with_pdf_header(settings):
    try:
        import weasyprint  # noqa: F401
    except OSError:
        pytest.skip("WeasyPrint native libraries missing")
    m, f = make()
    pdf = report_pdf(html_for(m, f, settings))
    assert pdf.startswith(b"%PDF")


def _with_hours(m, today, expected, cautious):
    n = m.numbers.model_copy(update={"hours_today": today, "hours_after_expected": expected,
                                     "hours_after_cautious": cautious})
    return m.model_copy(update={"numbers": n})


@pytest.mark.parametrize("lang,today,after", [
    ("it", "Ore al mese oggi: meno di 1 ora", "Con l'AI: meno di 1 ora al mese"),
    ("en", "Hours per month today: less than 1 hour", "With AI: less than 1 hour per month"),
])
def test_hours_below_one_say_less_than_one_hour(settings, lang, today, after):
    m, f = make(lang=lang, f=facts(volume=1, minutes=5))
    assert m.numbers.hours_today < 1
    html = html_for(m, f, settings)
    assert escape(today) in html and escape(after) in html
    for zero in ("oggi: 0", "today: 0", "tra 0", "between 0", " 0 ore", " 0 hours"):
        assert zero not in html


def test_expected_hours_below_one_give_an_upper_bound(settings):
    m, f = make()
    m = _with_hours(m, today=10.2, expected=0.4, cautious=2.6)
    html = html_for(m, f, settings)
    assert escape("Con l'AI: fino a 3 ore al mese") in html
    assert "tra 0" not in html
    m = _with_hours(m, today=10.2, expected=1.0, cautious=2.6)
    assert escape("Con l'AI: tra 1 e 3 ore al mese") in html_for(m, f, settings)


@pytest.mark.parametrize("lang,today,after", [
    ("it", "Ore al mese oggi: 1 ora", "Con l'AI: circa 3 ore al mese"),
    ("en", "Hours per month today: 1 hour", "With AI: about 3 hours per month"),
])
def test_hours_singular_and_single_value(settings, lang, today, after):
    m, f = make(lang=lang)
    m = _with_hours(m, today=1.2, expected=2.6, cautious=3.4)
    html = html_for(m, f, settings)
    assert escape(today) in html and escape(after) in html


def test_hours_upto_one_is_singular(settings):
    m, f = make()
    m = _with_hours(m, today=10.2, expected=0.4, cautious=1.2)
    assert escape("Con l'AI: fino a 1 ora al mese") in html_for(m, f, settings)


def test_report_table_has_quote_column_escaped(settings):
    steps = steps_b()
    steps[1] = steps[1].model_copy(update={"quote": "<b>guardiamo il listino</b>"})
    m, f = make(steps=steps)
    html = html_for(m, f, settings)
    head = re.search(r"<thead>.*?</thead>", html, re.S).group(0)
    assert escape(t("it", "quote_label")) in head and t("it", "quote_label") == "Dalle tue parole"
    row = re.search(r'<tr[^>]*data-step="s2".*?</tr>', html, re.S).group(0)
    assert escape("<b>guardiamo il listino</b>") in row and "<b>guardiamo" not in row


def test_report_lists_the_systems_to_connect_with_what_is_known(settings):
    from audit.schemas import SystemLink
    m, f = make()
    m.build.systems = [SystemLink(name="Danea <b>", connection="documented"),
                       SystemLink(name="price list", connection="files"),
                       SystemLink(name="email", connection="unknown")]
    html = html_for(m, f, settings)
    block = re.search(r'<ul class="systems">(.*?)</ul>', html, re.S).group(1)
    assert str(escape(t("it", "build_systems_intro"))) in html
    assert str(escape(t("it", "system_documented", name="Danea <b>"))) in block
    assert str(escape(t("it", "system_files", name="price list"))) in block
    assert str(escape(t("it", "system_unknown", name="email"))) in block


def test_report_without_systems_has_no_systems_block(settings):
    m, f = make()
    m.build.systems = []
    html = html_for(m, f, settings)
    assert 'class="systems"' not in html and t("it", "build_systems_intro") not in html


# --- maps with no AI step -----------------------------------------------------------------------------

def rules_only():
    return [step("s1", 6, "Look up prices"), step("s2", 5, "Work out the total"), step("s3", 4, "File the order")]


def test_uses_ai_is_true_when_ai_leads_or_helps():
    from audit.report import uses_ai
    assert uses_ai(make()[0])
    assert not uses_ai(make(steps=rules_only())[0])
    assert uses_ai(make(steps=rules_only() + [step("s4", 3, "Approve", authority=True)])[0])  # AI prepares
    assert uses_ai(make(steps=rules_only() + [step("s4", 3, "Enter", criteria="rules_with_exceptions")])[0])
    assert not uses_ai(make(steps=rules_only() + [step("s4", 3, "V", to_verify=True)])[0])


@pytest.mark.parametrize("lang", ["it", "en"])
def test_report_for_a_map_without_ai_says_so_and_never_says_with_ai(settings, lang):
    m, f = make(steps=rules_only(), lang=lang)
    html = html_for(m, f, settings)
    assert str(escape(t(lang, "no_ai_note"))) in html
    assert str(escape(t(lang, "after_no_ai"))) + ":" in html
    assert str(escape(t(lang, "after_with_ai"))) + ":" not in html
    assert str(escape(t(lang, "expected_after_monitoring"))) not in html


def test_report_for_a_map_with_ai_has_no_such_note(settings):
    m, f = make()
    assert str(escape(t("it", "no_ai_note"))) not in html_for(m, f, settings)


def test_report_marks_a_step_that_happens_only_in_some_cases(settings):
    m, f = make()
    m.steps[1].some_cases = True
    html = html_for(m, f, settings)
    rows = re.findall(r'<tr data-step="(s\d)">(.*?)</tr>', html, re.S)
    marked = [i for i, row in rows if t("it", "some_cases") in row]
    assert marked == ["s2"]
