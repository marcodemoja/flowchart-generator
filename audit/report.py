"""The visitor's report: still SVG of the map, HTML, PDF (spec §8). Text only, no euro amounts."""
import textwrap
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup

from audit.config import Settings
from audit.i18n import t
from audit.numbers import saved_minutes_per_case
from audit.schemas import Facts, ProcessMap, Step

BG = "#0C1626"
COLOURS = {"rules": "#8CC8FF", "ai": "#FFC65C", "person": "#FF9FBF"}
VERIFY_COLOUR = "#B8C4D4"
# 4 per row at 240 units: 1000-unit-wide map prints on A4 text width (178 mm), so 20 units = 10 pt.
PER_ROW, CELL_W, CELL_H, PAD, R = 4, 240, 185, 20, 26
LABEL_FONT, NUM_FONT, LABEL_WRAP, LABEL_LINE_H = 20, 22, 22, 24

_env = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    autoescape=select_autoescape(["html"]),
)


def _shape(step: Step, cx: int, cy: int) -> str:
    if step.role is None:
        return (f'<circle cx="{cx}" cy="{cy}" r="{R}" fill="none" stroke="{VERIFY_COLOUR}" '
                f'stroke-width="3" stroke-dasharray="6 5"/>')
    c = COLOURS[step.role.main]
    if step.role.main == "rules":
        return (f'<rect x="{cx - R}" y="{cy - R}" width="{2 * R}" height="{2 * R}" rx="4" '
                f'fill="{c}" fill-opacity="0.18" stroke="{c}" stroke-width="3"/>')
    if step.role.main == "ai":
        pts = f"{cx},{cy - R - 4} {cx + R + 4},{cy} {cx},{cy + R + 4} {cx - R - 4},{cy}"
        return f'<polygon points="{pts}" fill="{c}" fill-opacity="0.18" stroke="{c}" stroke-width="3"/>'
    return f'<circle cx="{cx}" cy="{cy}" r="{R}" fill="{c}" fill-opacity="0.18" stroke="{c}" stroke-width="3"/>'


def _ai_mark(step: Step, cx: int, cy: int) -> str:
    """A small AI-coloured diamond at the top right of a step where AI helps without leading it."""
    if step.role is None or step.role.main == "ai" or not step.role.also.startswith("ai_"):
        return ""
    x, y, d = cx + R + 4, cy - R - 4, 9
    return (f'<polygon data-ai-help="1" points="{x},{y - d} {x + d},{y} {x},{y + d} {x - d},{y}" '
            f'fill="{COLOURS["ai"]}"/>')


def map_svg(m: ProcessMap) -> str:
    """Steps left to right, wrapping at 4 per row. All visitor text is XML-escaped."""
    n = len(m.steps)
    rows = max(1, -(-n // PER_ROW))
    cols = min(PER_ROW, max(n, 1))
    w, h = cols * CELL_W + 2 * PAD, rows * CELL_H + 2 * PAD
    title = t(m.lang, "h_map")
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
           f'role="img" aria-labelledby="map-title">',
           f'<title id="map-title">{escape(title)}</title>',
           f'<rect x="0" y="0" width="{w}" height="{h}" fill="{BG}"/>']
    for i, s in enumerate(m.steps):
        row, col = divmod(i, PER_ROW)
        cx, cy = PAD + col * CELL_W + CELL_W // 2, PAD + row * CELL_H + 45
        if col < PER_ROW - 1 and i < n - 1:
            out.append(f'<line x1="{cx + R + 8}" y1="{cy}" x2="{cx + CELL_W - R - 8}" y2="{cy}" '
                       f'stroke="#3A4B63" stroke-width="2"/>')
        out.append(f'<g data-row="{row}" data-step={quoteattr(s.id)}>{_shape(s, cx, cy)}{_ai_mark(s, cx, cy)}')
        out.append(f'<text x="{cx}" y="{cy + 8}" text-anchor="middle" font-size="{NUM_FONT}" fill="#FFFFFF"'
                   f' font-family="Helvetica, Arial, sans-serif">{i + 1}</text>')
        lines = textwrap.wrap(s.title, LABEL_WRAP, break_long_words=True, max_lines=3, placeholder="…") or [""]
        for k, line in enumerate(lines):
            out.append(f'<text x="{cx}" y="{cy + R + 28 + LABEL_LINE_H * k}" text-anchor="middle" font-size="{LABEL_FONT}" '
                       f'fill="#E6EDF7" font-family="Helvetica, Arial, sans-serif">{escape(line)}</text>')
        out.append("</g>")
    out.append("</svg>")
    return "".join(out)


def _role_label(lang, s: Step) -> str:
    return t(lang, "to_verify") if s.role is None else t(lang, f"role_{s.role.main}")


def _check_label(lang, s: Step) -> str:
    """The check only: software rules on the result and/or human review. "" when there is none."""
    if s.role is None:
        return ""
    parts = []
    if s.role.also == "rules_check":
        parts.append(t(lang, "rules_check"))
    if s.role.check.startswith("person"):
        parts.append(t(lang, s.role.check))
    return " · ".join(parts)


def _ai_help_label(lang, s: Step) -> str:
    """What the AI does to help at this step. "" when it does nothing."""
    if s.role is None or s.role.also not in ("ai_prepares", "ai_draft", "ai_exceptions"):
        return ""
    return t(lang, s.role.also)


def _fact_labels(lang, keys) -> str:
    return ", ".join(t(lang, f"fact_{k}") for k in keys)


def _num(v) -> int:
    return round(v)


def uses_ai(m: ProcessMap) -> bool:
    """True when AI leads or helps at least one step (same rule as render.js usesAI)."""
    return any(s.role is not None and (s.role.main == "ai" or s.role.also.startswith("ai_")) for s in m.steps)


def hour_lines(lang, n, ai: bool = True) -> list[str]:
    """Hours today and after, never "0 hours": below 1 hour says "less than 1 hour"; a displayed 1 is
    singular; low and high that round alike show one value (same rule as render.js hourLines).
    A map with no AI step says "after the work", not "with AI"."""
    label = t(lang, "after_with_ai" if ai else "after_no_ai")
    if n.hours_today < 1:
        today = t(lang, "n_hours_today_lt1")
    elif _num(n.hours_today) == 1:
        today = t(lang, "n_hours_today_one")
    else:
        today = t(lang, "n_hours_today", n=_num(n.hours_today))
    low, high = n.hours_after_expected, n.hours_after_cautious
    if high < 1:
        after = t(lang, "n_hours_after_lt1", after=label)
    elif low < 1:
        after = t(lang, "n_hours_after_upto_one" if _num(high) == 1 else "n_hours_after_upto",
                  high=_num(high), after=label)
    elif _num(low) == _num(high):
        after = t(lang, "n_hours_after_about_one" if _num(high) == 1 else "n_hours_after_about",
                  n=_num(high), after=label)
    else:
        after = t(lang, "n_hours_after", high=_num(high), low=_num(low), after=label)
    return [today, after]


def _risks(m: ProcessMap) -> list[str]:
    lang, risks = m.lang, []
    for s in m.steps:
        if s.role is None:
            risks.append(t(lang, "risk_verify", title=s.title))
        elif s.judgement is not None and s.judgement.error_cost == "high" and (
                s.role.main == "ai" or s.role.also.startswith("ai_")):
            risks.append(t(lang, "risk_ai_high", title=s.title))
    if m.missing:
        risks.append(t(lang, "risk_missing", items=_fact_labels(lang, m.missing)))
    return risks or [t(lang, "risk_none")]


def _first_step(m: ProcessMap, facts: Facts) -> Step | None:
    saved = saved_minutes_per_case(facts, m.steps)
    best = None
    for s in m.steps:  # step order breaks ties
        if s.id in m.build.build_step_ids and (best is None or saved[s.id] > saved[best.id]):
            best = s
    return best


def report_html(m: ProcessMap, *, name: str, company: str, settings: Settings, facts: Facts) -> str:
    lang = m.lang
    by_id = {s.id: s for s in m.steps}
    if m.partner:
        notice = t(lang, "estimate_notice_partner", partner=m.partner)
    else:
        notice = t(lang, "estimate_notice")
    ai = uses_ai(m)
    figures = None
    if m.numbers is not None:
        n = m.numbers
        figures = [
            t(lang, "n_cases_week", n=_num(n.volume_per_week)),
            t(lang, "n_minutes_case", n=_num(n.minutes_per_case)),
            t(lang, "n_cases_month", n=_num(n.cases_per_month)),
            *hour_lines(lang, n, ai),
            t(lang, "n_person_share", n=_num(n.person_cases_share * 100)),
        ]
    data = []
    if isinstance(facts.systems, list) and facts.systems:
        data.append(t(lang, "data_systems", items=", ".join(facts.systems)))
    if facts.document_types:
        data.append(t(lang, "data_documents", items=", ".join(facts.document_types)))
    rows = [{"id": s.id, "n": i + 1, "title": s.title, "role": _role_label(lang, s),
             "check": _check_label(lang, s), "ai_help": _ai_help_label(lang, s), "reason": s.reason,
             "some": s.some_cases,
             "quote": s.quote} for i, s in enumerate(m.steps)]
    first = _first_step(m, facts)
    ctx = dict(
        lang=lang, t=lambda k, **kw: t(lang, k, **kw), notice=notice, name=name, company=company,
        finding=m.main_finding or t(lang, "finding_fallback"), svg=Markup(map_svg(m)), rows=rows,
        figures=figures, size=t(lang, f"size_{m.build.size}"),
        buy=[by_id[i].title for i in m.build.buy_step_ids if i in by_id],
        build=[by_id[i].title for i in m.build.build_step_ids if i in by_id],
        uses_ai=ai,
        systems=[t(lang, f"system_{s.connection}", name=s.name) for s in m.build.systems],
        missing=_fact_labels(lang, m.missing) if m.missing else "", data=data, risks=_risks(m),
        first=first.title if first else None, email=settings.notify_email,
        brand=settings.brand_name.strip(),
    )
    return _env.get_template("report.html").render(**ctx)


def _refuse(url, *a, **kw):
    raise ValueError(f"external resource refused: {url}")


def report_pdf(html: str) -> bytes:
    from weasyprint import HTML  # imported late: needs native libraries

    return HTML(string=html, url_fetcher=_refuse).write_pdf()
