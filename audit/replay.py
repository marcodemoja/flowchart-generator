"""Build the map of a stored audit again on your own machine, with the code of the working tree.

    python -m audit.replay <audit id>           # the audit's state is read from DATABASE_URL (read only)
    python -m audit.replay --state state.json   # or from a file holding the audit's `state` JSON

It needs ANTHROPIC_API_KEY (and DATABASE_URL for the first form), from the environment or from a
`.env` file in the current folder. Nothing is written to the database: the stored map, the audit's
status and the visitor's quota stay as they are, and the daily budget is not charged (the calls are
still paid for on the Anthropic account). It prints the map log lines and a short table of the steps.
The visitor's words appear on your screen: do not paste the output where it should not go.
"""
import argparse
import json
import logging
import os
import sys
from pathlib import Path
from types import SimpleNamespace

from audit.interview import AuditState
from audit.llm import AnthropicLLM
from audit.mapper import Insufficient, build_map
from audit.schemas import ProcessMap


class _NoMeter:
    """No budgets on a developer's machine."""

    def check(self, audit_id: str) -> None:
        pass

    def record(self, audit_id: str, tokens: int) -> None:
        pass


def _load_dotenv(path: Path) -> None:
    """KEY=VALUE lines of a .env file, for keys not already in the environment."""
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def _state_from_db(audit_id: str) -> AuditState:
    import psycopg

    url = os.environ.get("DATABASE_URL", "")
    if not url:
        sys.exit("DATABASE_URL is not set (environment or .env)")
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("SET default_transaction_read_only = on")
        row = conn.execute("SELECT state FROM audits WHERE id = %s", (audit_id,)).fetchone()
    if row is None:
        sys.exit(f"no audit with id {audit_id}")
    state = row[0] if isinstance(row[0], dict) else json.loads(row[0])
    return AuditState.model_validate(state)


def _state_from_file(path: str) -> AuditState:
    data = json.loads(Path(path).read_text())
    if isinstance(data, list):  # a query result pasted as is: [{"state": ..., "map": ...}]
        data = data[0]
    if isinstance(data, dict) and "state" in data:
        data = data["state"]
    if isinstance(data, str):
        data = json.loads(data)
    return AuditState.model_validate(data)


def summary(m: ProcessMap) -> str:
    """One line per step: role and the five answers, or "to verify"."""
    lines = [f"finding: {m.main_finding}"]
    for i, s in enumerate(m.steps, 1):
        some = "  (only in some cases)" if s.some_cases else ""
        if s.role is None or s.judgement is None:
            lines.append(f"{i:>2}. {s.title}  ->  TO VERIFY{some}")
            continue
        j, r = s.judgement, s.role
        lines.append(f"{i:>2}. {s.title}  ->  {r.main} (rule {r.rule}, also {r.also}, check {r.check})"
                     f"  [{j.input}, {j.criteria}, {j.error_cost}, authority={j.authority}]{some}")
    systems = ", ".join(f"{s.name}: {s.connection}" for s in m.build.systems) or "-"
    lines.append(f"systems: {systems}")
    return "\n".join(lines)


def main(argv: list[str] | None = None, llm=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m audit.replay", description=__doc__.splitlines()[0])
    parser.add_argument("audit_id", nargs="?", help="id of a stored audit (needs DATABASE_URL)")
    parser.add_argument("--state", help="file with the audit's state JSON, instead of the database")
    parser.add_argument("--model", help="model for the map (default: MAP_MODEL, else the service default)")
    parser.add_argument("--json", action="store_true", help="print the whole new map as JSON too")
    args = parser.parse_args(argv)
    if bool(args.audit_id) == bool(args.state):
        parser.error("give an audit id or --state, not both")

    _load_dotenv(Path(".env"))
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    for name in ("audit.map", "audit.llm"):
        logging.getLogger(name).setLevel(logging.INFO)

    state = _state_from_file(args.state) if args.state else _state_from_db(args.audit_id)
    if llm is None:
        key = os.environ.get("ANTHROPIC_API_KEY", "")
        if not key:
            sys.exit("ANTHROPIC_API_KEY is not set (environment or .env)")
        from audit.config import Settings
        model = args.model or os.environ.get("MAP_MODEL") or Settings.model_fields["map_model"].default
        llm = AnthropicLLM(SimpleNamespace(anthropic_api_key=key), _NoMeter(), model)
    try:
        m = build_map(state, llm, None)
    except Insufficient as exc:
        print(f"insufficient: {exc}")
        return 1
    print()
    print(summary(m))
    if args.json:
        print(json.dumps(m.model_dump(mode="json"), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
