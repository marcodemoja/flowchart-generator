"""Visitor-facing strings in Italian and English (spec §11). Later tasks add keys."""
from audit.schemas import Lang

STRINGS: dict[str, dict[str, str]] = {
    "it": {
        "code_subject": "Il tuo codice per Dove serve l'AI? ({code})",
        "code_body": (
            "Ciao,\n\n"
            "il tuo codice per «Dove serve l'AI?» è: {code}\n\n"
            "Vale 15 minuti. Inseriscilo nella pagina per continuare.\n\n"
            "Se non l'hai chiesto tu, puoi ignorare questa email: non succede nulla.\n\n"
            "DM Solutions"
        ),
        "finding_fallback": (
            "Abbiamo ricostruito i passaggi del processo; "
            "il punto su cui intervenire per primo va scelto insieme."
        ),
    },
    "en": {
        "code_subject": "Your code for Where does AI help? ({code})",
        "code_body": (
            "Hello,\n\n"
            "your code for \"Where does AI help?\" is: {code}\n\n"
            "It is valid for 15 minutes. Enter it on the page to continue.\n\n"
            "If you didn't ask for it, you can ignore this email: nothing will happen.\n\n"
            "DM Solutions"
        ),
        "finding_fallback": (
            "We have mapped the steps of the process; "
            "where to act first is something to choose together."
        ),
    },
}


def t(lang: Lang, key: str, **kw) -> str:
    """The string for `key` in `lang`; KeyError on an unknown language or key."""
    return STRINGS[lang][key].format(**kw)
