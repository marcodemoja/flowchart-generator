"""What a page that shows the map must repeat from the service, written to contract/page-shared.json.

The service's texts in the map and the report, the role colours and the check shares are the service's;
a host site's page repeats them in its own files (on marcodemoja.github.io: assets/audit/strings.*.js,
scene.js, flow.js, layout.js) and checks them against its copy of this file. Regenerate after changing
any of them, then give the file to the site:

    python -m audit.contract            # writes contract/page-shared.json
"""
import json
import sys
from pathlib import Path

from audit.i18n import STRINGS
from audit.numbers import _SAMPLE_P
from audit.report import COLOURS, VERIFY_COLOUR

PATH = Path(__file__).parent.parent / "contract" / "page-shared.json"

# The keys a page shows with the same words as the report.
SHARED_KEYS = (
    "after_no_ai", "after_with_ai", "ai_draft", "ai_exceptions", "ai_prepares", "build_intro",
    "build_size_line", "build_systems_intro", "buy_intro", "col_ai_help", "col_check", "col_reason",
    "estimate_notice", "estimate_notice_partner", "expected_after_monitoring", "fact_decisions",
    "fact_delay_cost", "fact_errors", "fact_heaviest_part", "fact_inputs", "fact_minutes_per_case",
    "fact_people", "fact_systems", "fact_trigger", "fact_volume_per_week", "finding_fallback", "h_build",
    "h_buy_build", "h_finding", "h_map", "h_missing", "h_numbers", "h_steps", "n_cases_month",
    "n_cases_week", "n_hours_after", "n_hours_after_about", "n_hours_after_about_one", "n_hours_after_lt1",
    "n_hours_after_upto", "n_hours_after_upto_one", "n_hours_today", "n_hours_today_lt1",
    "n_hours_today_one", "n_minutes_case", "n_person_share", "no_ai_note", "no_numbers", "none_listed",
    "person_all", "person_sample", "person_uncertain", "quote_label", "role_ai", "role_person",
    "role_rules", "rules_check", "size_large", "size_medium", "size_small", "some_cases",
    "system_documented", "system_files", "system_unknown", "to_verify",
)


def build() -> dict:
    return {
        "strings": {lang: {k: STRINGS[lang][k] for k in SHARED_KEYS} for lang in ("it", "en")},
        "colours": {**{k: v.upper() for k, v in COLOURS.items()}, "verify": VERIFY_COLOUR.upper()},
        "check_shares": {k: v for k, v in _SAMPLE_P.items() if k.startswith("person_")},
    }


def render() -> str:
    return json.dumps(build(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"


if __name__ == "__main__":
    PATH.parent.mkdir(exist_ok=True)
    PATH.write_text(render(), encoding="utf-8")
    sys.stdout.write(f"wrote {PATH}\n")
