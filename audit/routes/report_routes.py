"""The report: the request (mail to the visitor, notice to the owner) and the private pages."""
import secrets

from fastapi import Depends, FastAPI
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field, field_validator
from typing import Literal

from audit.http import ApiError, has_control, log, one_line
from audit.i18n import signed, t
from audit.mailer import describe_error
from audit.report import report_html, report_pdf
from audit.routes import Deps, partner_name
from audit.schemas import ProcessMap
from audit.store import AuditRow

MAX_REPORT_SENDS = 3  # report mails per audit, the first one included
REPORT_HEADERS = {
    "Cache-Control": "private, no-store",
    "X-Robots-Tag": "noindex",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
                               "frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",  # the private token is in the URL
}


class ReportBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    company: str = Field(min_length=1, max_length=120)
    consent: Literal[True]

    @field_validator("name", "company")
    @classmethod
    def _one_line(cls, v: str) -> str:
        if has_control(v):  # CR/LF would break the notification's Subject header
            raise ValueError("control characters are not allowed")
        return v


def register(app: FastAPI, d: Deps) -> None:
    settings, store, mailer = d.settings, d.store, d.mailer
    own_audit = d.own_audit_dependency()

    def _render(m: ProcessMap, row: AuditRow, name: str, company: str) -> str:
        return report_html(m, name=name, company=company, settings=settings, facts=row.state.facts)

    @app.post("/audits/{audit_id}/report", status_code=202)
    def report(audit_id: str, body: ReportBody, row: AuditRow = Depends(own_audit)):
        if row.status != "done" or row.map is None:
            raise ApiError(409, "no_map")
        req = store.report_request_for_audit(audit_id)
        first = req is None
        if first:
            token = secrets.token_urlsafe(24)
            store.save_report_request(audit_id, body.name, body.company, token)
            name, company = body.name, body.company
        else:  # a repeated request mails the same private link again
            token, name, company = req.token, req.name, req.company
        if store.bump_report_sends(audit_id) > MAX_REPORT_SENDS:
            raise ApiError(429, "too_many_reports")
        m = row.map
        html = _render(m, row, name, company)
        pdf = report_pdf(html)
        link = f"{settings.public_base_url.rstrip('/')}/reports/{token}"
        try:
            mailer.send(
                to=row.email, subject=t(m.lang, "report_mail_subject"),
                text=signed(t(m.lang, "report_mail_body", name=name, company=company, link=link,
                              email=settings.notify_email), settings.brand_name),
                attachments=[("report.pdf", pdf, "application/pdf")],
            )
        except Exception as exc:
            store.unbump_report_sends(audit_id)  # the counter counts successful sends only
            log.error("report mail failed, audit %s: %s", audit_id, describe_error(exc))
            raise ApiError(502, "mail_failed") from None
        if req is not None and req.notified:  # the owner hears about a report request once
            return Response(status_code=202)
        try:
            mailer.send(
                to=settings.notify_email, subject=t("it", "notify_subject", company=one_line(company)),
                text=t("it", "notify_body", email=row.email, name=name, company=company,
                       sector=one_line(row.state.sector), size=one_line(row.state.size),
                       partner=partner_name(row.partner, settings) or t("it", "no_partner"),
                       link=link, finding=m.main_finding),
                attachments=[("report.pdf", pdf, "application/pdf")],
            )
            store.mark_report_notified(audit_id)
        except Exception as exc:  # the visitor has the report; the request is in the admin list
            log.error("report notification failed, audit %s: %s", audit_id, describe_error(exc))
        return Response(status_code=202)

    def _report_row(token: str):
        req = store.report_request_by_token(token)
        row = store.audit_by_report_token(token) if req else None
        if req is None or row is None or row.map is None:
            raise ApiError(404, "not_found")
        return req, row

    # Declared before /reports/{token}: that pattern would also match "<token>.pdf".
    @app.get("/reports/{token}.pdf")
    def report_pdf_page(token: str):
        req, row = _report_row(token)
        pdf = report_pdf(_render(row.map, row, req.name, req.company))
        return Response(pdf, media_type="application/pdf", headers=REPORT_HEADERS)

    @app.get("/reports/{token}")
    def report_page(token: str):
        req, row = _report_row(token)
        return HTMLResponse(_render(row.map, row, req.name, req.company), headers=REPORT_HEADERS)
