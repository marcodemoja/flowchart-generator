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
        "estimate_notice": (
            "Questa mappa è una prima stima, costruita da una descrizione di dieci minuti. "
            "Ti dà il quadro generale. I passaggi, i numeri e l'intervento si definiscono nel dettaglio "
            "in una conversazione con una persona del team."
        ),
        "estimate_notice_partner": (
            "Questa mappa è una prima stima, costruita da una descrizione di dieci minuti. "
            "Ti dà il quadro generale. I passaggi, i numeri e l'intervento si definiscono nel dettaglio "
            "in una conversazione con {partner}."
        ),
        "expected_after_monitoring": (
            "Il valore più basso si raggiunge solo dopo un periodo in cui i passaggi affidati all'AI "
            "vengono controllati."
        ),
        "no_numbers": "Non abbiamo abbastanza dati su volumi e tempi per stimare le ore. Li definiamo insieme.",
        "extendable": "Come ogni prodotto DM Solutions, il risultato si adatta e si estende alle tue esigenze.",
        "role_rules": "Regole software",
        "role_ai": "AI",
        "role_person": "Persona",
        "to_verify": "Da verificare",
        "rules_check": "Controllo con regole software",
        "ai_exceptions": "L'AI segnala le eccezioni",
        "ai_draft": "L'AI prepara una bozza",
        "ai_prepares": "L'AI prepara il lavoro",
        "person_sample": "Controllo a campione da una persona",
        "person_uncertain": "Una persona controlla i casi incerti",
        "person_all": "Una persona controlla ogni caso",
        "small": "Piccolo",
        "medium": "Medio",
        "large": "Grande",
        "report_title": "Dove serve l'AI? Il tuo rapporto",
        "report_for": "Per {name}, {company}",
        "h_finding": "Il punto principale",
        "h_map": "La mappa",
        "h_steps": "I passaggi",
        "h_numbers": "I numeri e le cifre usate",
        "h_build": "Dimensione dell'intervento",
        "h_buy_build": "Da acquistare e da costruire",
        "h_missing": "Cosa manca",
        "h_data": "Dati e accessi necessari",
        "h_risks": "Rischi principali",
        "h_first_step": "Il primo passo",
        "col_step": "Passaggio",
        "col_role": "Chi lo fa",
        "col_check": "Controllo",
        "col_reason": "Perché",
        "buy_intro": "Esistono già soluzioni pronte per questi passaggi.",
        "build_intro": "Questi passaggi vanno costruiti su misura.",
        "none_listed": "Nessuno.",
        "n_cases_week": "Casi a settimana: {n}",
        "n_minutes_case": "Minuti per caso: {n}",
        "n_cases_month": "Casi al mese: {n}",
        "n_hours_today": "Ore al mese oggi: {n}",
        "n_hours_after": "Ore al mese dopo: da {high} a {low}",
        "n_person_share": "Casi che hanno ancora bisogno di una persona: {n}%",
        "build_size_line": "Dimensione: {size}",
        "data_systems": "Sistemi: {items}",
        "data_documents": "Tipi di documento: {items}",
        "data_none": "Da definire insieme.",
        "risk_ai_high": "{title}: all'inizio una persona controlla ogni caso.",
        "risk_verify": "{title}: da verificare insieme, non abbiamo abbastanza elementi.",
        "risk_missing": "Mancano informazioni su: {items}.",
        "risk_none": "Nessun rischio particolare emerso da questa stima.",
        "first_step_intro": "Il passaggio da cui partire, da solo: {title}.",
        "first_step_saves": "È quello che libera più tempo tra i passaggi da costruire.",
        "first_step_none": "Nessun passaggio da costruire: il primo passo si sceglie insieme.",
        "contact": "Per parlarne, rispondi a questa email o scrivici a {email}.",
        "fact_trigger": "cosa avvia il lavoro",
        "fact_people": "chi ci lavora",
        "fact_inputs": "cosa arriva",
        "fact_decisions": "cosa si decide",
        "fact_volume_per_week": "casi a settimana",
        "fact_minutes_per_case": "minuti per caso",
        "fact_heaviest_part": "la parte più pesante",
        "fact_errors": "gli errori",
        "fact_delay_cost": "il costo dei ritardi",
        "fact_systems": "i sistemi usati",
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
        "estimate_notice": (
            "This map is a first estimate, built from a ten-minute description. "
            "It gives you the overall picture. The steps, the numbers and the work itself are defined "
            "in detail in a conversation with a member of the team."
        ),
        "estimate_notice_partner": (
            "This map is a first estimate, built from a ten-minute description. "
            "It gives you the overall picture. The steps, the numbers and the work itself are defined "
            "in detail in a conversation with {partner}."
        ),
        "expected_after_monitoring": (
            "The lower figure is only reached after a period in which the steps handed to AI "
            "have been checked."
        ),
        "no_numbers": (
            "We do not have enough data on volumes and times to estimate the hours. "
            "We define them together."
        ),
        "extendable": "Like every DM Solutions product, the result adapts and extends to what you need.",
        "role_rules": "Software rules",
        "role_ai": "AI",
        "role_person": "Person",
        "to_verify": "To verify",
        "rules_check": "Checked by software rules",
        "ai_exceptions": "AI flags the exceptions",
        "ai_draft": "AI prepares a draft",
        "ai_prepares": "AI prepares the groundwork",
        "person_sample": "A person spot-checks",
        "person_uncertain": "A person checks the uncertain cases",
        "person_all": "A person checks every case",
        "small": "Small",
        "medium": "Medium",
        "large": "Large",
        "report_title": "Where does AI help? Your report",
        "report_for": "For {name}, {company}",
        "h_finding": "The main point",
        "h_map": "The map",
        "h_steps": "The steps",
        "h_numbers": "Numbers and the figures behind them",
        "h_build": "Size of the work",
        "h_buy_build": "What to buy and what to build",
        "h_missing": "What is missing",
        "h_data": "Data and access needed",
        "h_risks": "Main risks",
        "h_first_step": "The first step",
        "col_step": "Step",
        "col_role": "Done by",
        "col_check": "Check",
        "col_reason": "Why",
        "buy_intro": "Ready-made solutions already exist for these steps.",
        "build_intro": "These steps need to be built to fit you.",
        "none_listed": "None.",
        "n_cases_week": "Cases per week: {n}",
        "n_minutes_case": "Minutes per case: {n}",
        "n_cases_month": "Cases per month: {n}",
        "n_hours_today": "Hours per month today: {n}",
        "n_hours_after": "Hours per month after: {high} to {low}",
        "n_person_share": "Cases that still need a person: {n}%",
        "build_size_line": "Size: {size}",
        "data_systems": "Systems: {items}",
        "data_documents": "Document types: {items}",
        "data_none": "To be defined together.",
        "risk_ai_high": "{title}: at first a person checks every case.",
        "risk_verify": "{title}: to verify together, we do not have enough to go on.",
        "risk_missing": "Missing information on: {items}.",
        "risk_none": "No particular risk came out of this estimate.",
        "first_step_intro": "The step to start with, on its own: {title}.",
        "first_step_saves": "It frees up the most time among the steps to build.",
        "first_step_none": "There is no step to build: the first step is chosen together.",
        "contact": "To talk it through, reply to this email or write to us at {email}.",
        "fact_trigger": "what starts the work",
        "fact_people": "who works on it",
        "fact_inputs": "what comes in",
        "fact_decisions": "what is decided",
        "fact_volume_per_week": "cases per week",
        "fact_minutes_per_case": "minutes per case",
        "fact_heaviest_part": "the heaviest part",
        "fact_errors": "errors",
        "fact_delay_cost": "the cost of delays",
        "fact_systems": "the systems used",
    },
}


def t(lang: Lang, key: str, **kw) -> str:
    """The string for `key` in `lang`; KeyError on an unknown language or key."""
    return STRINGS[lang][key].format(**kw)
