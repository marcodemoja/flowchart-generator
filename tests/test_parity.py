"""Server and page repeat a few things by hand (texts shared with the report, colours, check shares).
These tests fail when one side changes without the other."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from audit.i18n import STRINGS
from audit.numbers import _SAMPLE_P
from audit.report import COLOURS, VERIFY_COLOUR

WEB = Path(__file__).parent.parent / "web" / "assets" / "audit"
LANGS = ("it", "en")
# Same key, different wording on purpose (or still to settle with Marco):
# col_role: the page says "Con l'AI se ne occupa", the report table header "Chi se ne occupa".
DIFFERENT_ON_PURPOSE = {"col_role"}


def page_strings(lang: str) -> dict:
    if shutil.which("node") is None:
        pytest.skip("node is not installed")
    code = ("globalThis.window = {}; require(process.argv[1]);"
            "console.log(JSON.stringify(window.AUDIT_STRINGS))")
    out = subprocess.run(["node", "-e", code, str(WEB / f"strings.{lang}.js")],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


@pytest.mark.parametrize("lang", LANGS)
def test_texts_shared_with_the_report_are_identical(lang):
    page, server = page_strings(lang), STRINGS[lang]
    shared = sorted(set(page) & set(server))
    assert len(shared) >= 5  # the shared block exists
    different = [k for k in shared if page[k] != server[k] and k not in DIFFERENT_ON_PURPOSE]
    assert different == [], f"edit both audit/i18n.py and strings.{lang}.js: {different}"


def test_page_languages_have_the_same_keys():
    it, en = page_strings("it"), page_strings("en")
    assert sorted(set(it) ^ set(en)) == []


def test_server_languages_have_the_same_keys():
    assert sorted(set(STRINGS["it"]) ^ set(STRINGS["en"])) == []


def test_check_shares_match_the_scene():
    js = (WEB / "layout.js").read_text()
    block = re.search(r"CHECK_SHARE = \{([^}]*)\}", js).group(1)
    page = {k: float(v) for k, v in re.findall(r"(\w+):\s*([\d.]+)", block)}
    assert page == {k: v for k, v in _SAMPLE_P.items() if k.startswith("person_")}


def test_role_colours_match_page_scene_and_list():
    want = {k: v.upper() for k, v in COLOURS.items()}
    scene = (WEB / "scene.js").read_text()
    for role, hexval in want.items():
        assert f"{role}: 0x{hexval[1:]}" in scene, role
    assert f"verify: 0x{VERIFY_COLOUR[1:].upper()}" in scene
    flow = (WEB / "flow.js").read_text()
    for role, hexval in want.items():
        assert f"{role}: '{hexval}'" in flow, role
    css = (WEB / "audit.css").read_text()
    for var, role in (("--sw", "rules"), ("--ai", "ai"), ("--pe", "person")):
        assert f"{var}:{want[role]}" in css, var
