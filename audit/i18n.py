"""Visitor-facing strings in Italian and English (spec §11). Later tasks add keys."""
from audit.schemas import Lang

STRINGS: dict[str, dict[str, str]] = {
    "it": {
        "code_subject": "Il tuo codice per Dove serve l'AI? ({code})",
        "code_body": (
            "Ciao,\n\n"
            "il tuo codice per «Dove serve l'AI?» è: {code}\n\n"
            "Vale 15 minuti. Inseriscilo nella pagina per continuare.\n\n"
            "Se non l'hai chiesto tu, puoi ignorare questa email: non succede nulla."
        ),
        "finding_fallback": (
            "Abbiamo ricostruito i passaggi del processo; "
            "il punto su cui intervenire per primo va scelto insieme."
        ),
        "estimate_notice": (
            "Questa mappa è una bozza, una prima stima costruita da una descrizione di dieci minuti. "
            "Passaggi, numeri e intervento si rivedono insieme a una persona del team: "
            "la revisione umana fa parte del metodo."
        ),
        "estimate_notice_partner": (
            "Questa mappa è una bozza, una prima stima costruita da una descrizione di dieci minuti. "
            "Passaggi, numeri e intervento si rivedono insieme a {partner}: "
            "la revisione umana fa parte del metodo."
        ),
        "expected_after_monitoring": (
            "Il valore più basso si raggiunge solo dopo un periodo in cui i passaggi affidati all'AI "
            "vengono controllati."
        ),
        "no_numbers": "Non abbiamo abbastanza dati su volumi e tempi per stimare le ore. Li definiamo insieme.",
        "extendable": "Come ogni prodotto {brand}, il risultato si adatta e si estende alle tue esigenze.",
        "extendable_plain": "Il risultato si adatta e si estende alle tue esigenze.",
        "role_rules": "Regole software",
        "role_ai": "AI",
        "role_person": "Persona",
        "to_verify": "Da confermare insieme",
        "rules_check": "Le regole software verificano il risultato",
        "ai_exceptions": "L'AI segnala le eccezioni",
        "ai_draft": "L'AI prepara una bozza",
        "ai_prepares": "L'AI prepara il lavoro",
        "person_sample": "Revisione umana a campione, circa 1 caso su 20",
        "person_uncertain": "Revisione umana dei casi incerti",
        "person_all": "Revisione umana di ogni caso, finché l'affidabilità misurata non permette di ridurla",
        "size_small": "piccola",
        "size_medium": "media",
        "size_large": "grande",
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
        "col_role": "Chi se ne occupa",
        "col_check": "Controllo",
        "col_ai_help": "Aiuto dell'AI",
        "col_reason": "Perché",
        "some_cases": "Solo in alcuni casi",
        "quote_label": "Dalle tue parole",
        "buy_intro": "Esistono già soluzioni pronte per questi passaggi.",
        "build_intro": "Questi passaggi vanno costruiti su misura.",
        "none_listed": "Nessuno.",
        "n_cases_week": "Casi a settimana: {n}",
        "n_minutes_case": "Minuti per caso: {n}",
        "n_cases_month": "Casi al mese: {n}",
        "n_hours_today": "Ore al mese oggi: {n}",
        "n_hours_after": "{after}: tra {low} e {high} ore al mese",
        "n_hours_today_lt1": "Ore al mese oggi: meno di 1 ora",
        "n_hours_after_lt1": "{after}: meno di 1 ora al mese",
        "n_hours_after_upto": "{after}: fino a {high} ore al mese",
        "n_hours_today_one": "Ore al mese oggi: 1 ora",
        "n_hours_after_upto_one": "{after}: fino a 1 ora al mese",
        "n_hours_after_about": "{after}: circa {n} ore al mese",
        "n_hours_after_about_one": "{after}: circa 1 ora al mese",
        "n_person_share": "Casi che hanno ancora bisogno di una persona: {n}%",
        "after_with_ai": "Con l'AI",
        "after_no_ai": "Dopo l'intervento",
        "no_ai_note": "Nei passaggi valutati qui non serve l'AI: bastano regole software, più economiche e prevedibili. L'AI va usata solo dove porta un vantaggio reale.",
        "build_size_line": "Dimensione: {size}",
        "build_systems_intro": "L'intervento comprende il collegamento con questi strumenti:",
        "system_documented": "{name}: risulta disponibile un collegamento per programmi esterni, "
                             "da confermare sulla tua versione.",
        "system_files": "{name}: di solito scambia i dati tramite file da importare ed esportare, "
                        "da confermare sulla tua versione.",
        "system_unknown": "{name}: come collegarsi si verifica insieme.",
        "data_systems": "Sistemi: {items}",
        "data_documents": "Tipi di documento: {items}",
        "data_none": "Da definire insieme.",
        "risk_ai_high": "{title}: all'inizio serve la revisione umana di ogni caso.",
        "risk_verify": "{title}: da verificare insieme, non abbiamo abbastanza elementi.",
        "risk_missing": "Mancano informazioni su: {items}.",
        "risk_none": "Nessun rischio particolare emerso da questa stima.",
        "first_step_intro": "Il passaggio da cui partire: {title}. Si può realizzare da solo.",
        "first_step_saves": "È quello che libera più tempo tra i passaggi da costruire.",
        "first_step_none": "Nessun passaggio da costruire: il primo passo si sceglie insieme.",
        "contact": "Per parlarne, scrivici a {email}.",
        "fact_trigger": "cosa avvia il lavoro",
        "fact_people": "chi ci lavora",
        "fact_inputs": "cosa arriva",
        "fact_decisions": "cosa si decide",
        "fact_volume_per_week": "casi a settimana",
        "fact_minutes_per_case": "minuti per caso",
        "fact_heaviest_part": "la parte più pesante",
        "fact_errors": "gli errori",
        "fact_delay_cost": "il costo dei ritardi",
        "report_mail_subject": "Il tuo rapporto «Dove serve l'AI?»",
        "report_mail_body": (
            "Ciao {name},\n\n"
            "in allegato trovi il rapporto «Dove serve l'AI?» per {company}, in PDF.\n\n"
            "Puoi rileggerlo anche online, a questo link privato:\n{link}\n\n"
            "Il link è personale: condividilo solo con chi vuoi che lo legga.\n\n"
            "Per parlarne, scrivici a {email}."
        ),
        "notify_subject": "Richiesta di rapporto: {company}",
        "notify_body": (
            "Nuova richiesta di rapporto «Dove serve l'AI?».\n\n"
            "Email: {email}\n"
            "Nome: {name}\n"
            "Azienda: {company}\n"
            "Settore: {sector}\n"
            "Dimensione: {size} persone\n"
            "Partner: {partner}\n"
            "Rapporto: {link}\n\n"
            "Punto principale:\n{finding}\n"
        ),
        "no_partner": "nessuno",
        "fact_systems": "i sistemi usati",
    },
    "en": {
        "code_subject": "Your code for Where does AI help? ({code})",
        "code_body": (
            "Hello,\n\n"
            "your code for \"Where does AI help?\" is: {code}\n\n"
            "It is valid for 15 minutes. Enter it on the page to continue.\n\n"
            "If you didn't ask for it, you can ignore this email: nothing will happen."
        ),
        "finding_fallback": (
            "We have mapped the steps of the process; "
            "where to act first is something to choose together."
        ),
        "estimate_notice": (
            "This map is a draft, a first estimate built from a ten-minute description. "
            "The steps, the numbers and the work itself are reviewed together with a member of the team: "
            "human review is part of the method."
        ),
        "estimate_notice_partner": (
            "This map is a draft, a first estimate built from a ten-minute description. "
            "The steps, the numbers and the work itself are reviewed together with {partner}: "
            "human review is part of the method."
        ),
        "expected_after_monitoring": (
            "The lower figure is only reached after a period in which the steps handed to AI "
            "have been checked."
        ),
        "no_numbers": (
            "We do not have enough data on volumes and times to estimate the hours. "
            "We define them together."
        ),
        "extendable": "Like every {brand} product, the result adapts and extends to what you need.",
        "extendable_plain": "The result adapts and extends to what you need.",
        "role_rules": "Software rules",
        "role_ai": "AI",
        "role_person": "Person",
        "to_verify": "To confirm together",
        "rules_check": "Software rules check the result",
        "ai_exceptions": "AI flags the exceptions",
        "ai_draft": "AI prepares a draft",
        "ai_prepares": "AI prepares the groundwork",
        "person_sample": "Human review of a sample, about 1 case in 20",
        "person_uncertain": "Human review of the uncertain cases",
        "person_all": "Human review of every case, until measured reliability allows reducing it",
        "size_small": "small",
        "size_medium": "medium",
        "size_large": "large",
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
        "col_role": "Handled by",
        "col_check": "Check",
        "col_ai_help": "AI help",
        "col_reason": "Why",
        "some_cases": "Only in some cases",
        "quote_label": "In your words",
        "buy_intro": "Ready-made solutions already exist for these steps.",
        "build_intro": "These steps need to be built to fit you.",
        "none_listed": "None.",
        "n_cases_week": "Cases per week: {n}",
        "n_minutes_case": "Minutes per case: {n}",
        "n_cases_month": "Cases per month: {n}",
        "n_hours_today": "Hours per month today: {n}",
        "n_hours_after": "{after}: between {low} and {high} hours per month",
        "n_hours_today_lt1": "Hours per month today: less than 1 hour",
        "n_hours_after_lt1": "{after}: less than 1 hour per month",
        "n_hours_after_upto": "{after}: up to {high} hours per month",
        "n_hours_today_one": "Hours per month today: 1 hour",
        "n_hours_after_upto_one": "{after}: up to 1 hour per month",
        "n_hours_after_about": "{after}: about {n} hours per month",
        "n_hours_after_about_one": "{after}: about 1 hour per month",
        "n_person_share": "Cases that still need a person: {n}%",
        "after_with_ai": "With AI",
        "after_no_ai": "After the work",
        "no_ai_note": "The steps assessed here do not need AI: software rules are enough, cheaper and more predictable. AI belongs only where it brings a real advantage.",
        "build_size_line": "Size: {size}",
        "build_systems_intro": "The work includes connecting to these tools:",
        "system_documented": "{name}: a connection for external programs appears to be available, "
                             "to be confirmed on your version.",
        "system_files": "{name}: it usually exchanges data through files to import and export, "
                        "to be confirmed on your version.",
        "system_unknown": "{name}: how to connect is to be checked together.",
        "data_systems": "Systems: {items}",
        "data_documents": "Document types: {items}",
        "data_none": "To be defined together.",
        "risk_ai_high": "{title}: at first it needs human review of every case.",
        "risk_verify": "{title}: to verify together, we do not have enough to go on.",
        "risk_missing": "Missing information on: {items}.",
        "risk_none": "No particular risk came out of this estimate.",
        "first_step_intro": "The step to start with: {title}. It can be built on its own.",
        "first_step_saves": "It frees up the most time among the steps to build.",
        "first_step_none": "There is no step to build: the first step is chosen together.",
        "contact": "To talk it through, write to us at {email}.",
        "fact_trigger": "what starts the work",
        "fact_people": "who works on it",
        "fact_inputs": "what comes in",
        "fact_decisions": "what is decided",
        "fact_volume_per_week": "cases per week",
        "fact_minutes_per_case": "minutes per case",
        "fact_heaviest_part": "the heaviest part",
        "fact_errors": "errors",
        "fact_delay_cost": "the cost of delays",
        "report_mail_subject": "Your \"Where does AI help?\" report",
        "report_mail_body": (
            "Hello {name},\n\n"
            "attached you will find the \"Where does AI help?\" report for {company}, as a PDF.\n\n"
            "You can also read it online, at this private link:\n{link}\n\n"
            "The link is personal: share it only with people you want to read it.\n\n"
            "To talk it through, write to us at {email}."
        ),
        "notify_subject": "Report request: {company}",
        "notify_body": (
            "New \"Where does AI help?\" report request.\n\n"
            "Email: {email}\n"
            "Name: {name}\n"
            "Company: {company}\n"
            "Sector: {sector}\n"
            "Size: {size} people\n"
            "Partner: {partner}\n"
            "Report: {link}\n\n"
            "Main point:\n{finding}\n"
        ),
        "no_partner": "none",
        "fact_systems": "the systems used",
    },
}


def t(lang: Lang, key: str, **kw) -> str:
    """The string for `key` in `lang`; KeyError on an unknown language or key."""
    return STRINGS[lang][key].format(**kw)


def signed(text: str, brand: str) -> str:
    """An email body with the provider's name (BRAND_NAME) under it, when one is set."""
    return f"{text}\n\n{brand.strip()}" if brand.strip() else text
