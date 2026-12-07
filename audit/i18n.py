"""Visitor-facing strings in Italian and English (spec §11). Later tasks add keys."""
from audit.schemas import Lang

STRINGS: dict[str, dict[str, str]] = {
    "it": {
        "finding_fallback": (
            "Abbiamo ricostruito i passaggi del processo; "
            "il punto su cui intervenire per primo va scelto insieme."
        ),
    },
    "en": {
        "finding_fallback": (
            "We have mapped the steps of the process; "
            "where to act first is something to choose together."
        ),
    },
}


def t(lang: Lang, key: str, **kw) -> str:
    """The string for `key` in `lang`; KeyError on an unknown language or key."""
    return STRINGS[lang][key].format(**kw)
