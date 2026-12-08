"""The texts, colours and check shares a host page repeats from the service live in
contract/page-shared.json (audit/contract.py). These tests fail when the code changes and the file is
not regenerated; the site checks its own files against its copy of it."""
from audit.contract import PATH, SHARED_KEYS, render
from audit.i18n import STRINGS


def test_contract_file_is_up_to_date():
    assert PATH.read_text(encoding="utf-8") == render(), "run: python -m audit.contract"


def test_server_languages_have_the_same_keys():
    assert sorted(set(STRINGS["it"]) ^ set(STRINGS["en"])) == []


def test_shared_keys_exist_in_both_languages():
    for lang in ("it", "en"):
        assert [k for k in SHARED_KEYS if k not in STRINGS[lang]] == []
