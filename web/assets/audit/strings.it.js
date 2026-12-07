// Visitor strings, Italian (spec §11: "tu", plain and expert, "revisione umana", no euro amounts).
// Keys shared with the report (audit/i18n.py) are copied verbatim: keep them in step.
window.AUDIT_STRINGS = {
  // --- same wording as the report (audit/i18n.py) ---
  estimate_notice:
    "Questa mappa è una prima stima, costruita da una descrizione di dieci minuti. " +
    "Ti dà il quadro generale. I passaggi, i numeri e l'intervento si definiscono nel dettaglio " +
    "in una conversazione con una persona del team.",
  estimate_notice_partner:
    "Questa mappa è una prima stima, costruita da una descrizione di dieci minuti. " +
    "Ti dà il quadro generale. I passaggi, i numeri e l'intervento si definiscono nel dettaglio " +
    "in una conversazione con {partner}.",
  finding_fallback:
    "Abbiamo ricostruito i passaggi del processo; " +
    "il punto su cui intervenire per primo va scelto insieme.",
  expected_after_monitoring:
    "Il valore più basso si raggiunge solo dopo un periodo in cui i passaggi affidati all'AI " +
    "vengono controllati.",
  no_numbers: "Non abbiamo abbastanza dati su volumi e tempi per stimare le ore. Li definiamo insieme.",
  extendable: "Come ogni prodotto DM Solutions, il risultato si adatta e si estende alle tue esigenze.",
  role_rules: "Regole software",
  role_ai: "AI",
  role_person: "Persona",
  to_verify: "Da verificare",
  rules_check: "Le regole software verificano il risultato",
  ai_exceptions: "L'AI segnala le eccezioni",
  ai_draft: "L'AI prepara una bozza",
  ai_prepares: "L'AI prepara il lavoro",
  person_sample: "Revisione umana a campione, circa 1 caso su 20",
  person_uncertain: "Revisione umana dei casi incerti",
  person_all: "Revisione umana di ogni caso, finché l'affidabilità misurata non permette di ridurla",
  size_small: "piccola",
  size_medium: "media",
  size_large: "grande",
  h_finding: "Il punto principale",
  h_map: "La mappa",
  h_steps: "I passaggi",
  h_numbers: "I numeri e le cifre usate",
  h_build: "Dimensione dell'intervento",
  h_buy_build: "Da acquistare e da costruire",
  h_missing: "Cosa manca",
  col_role: "Con l'AI se ne occupa",
  col_check: "Controllo",
  col_ai_help: "Aiuto dell'AI",
  col_reason: "Perché",
  buy_intro: "Esistono già soluzioni pronte per questi passaggi.",
  build_intro: "Questi passaggi vanno costruiti su misura.",
  none_listed: "Nessuno.",
  n_cases_week: "Casi a settimana: {n}",
  n_minutes_case: "Minuti per caso: {n}",
  n_cases_month: "Casi al mese: {n}",
  n_hours_today: "Ore al mese oggi: {n}",
  n_hours_after: "Con l'AI: tra {low} e {high} ore al mese",
  n_hours_today_lt1: "Ore al mese oggi: meno di 1 ora",
  n_hours_after_lt1: "Con l'AI: meno di 1 ora al mese",
  n_hours_after_upto: "Con l'AI: fino a {high} ore al mese",
  n_person_share: "Casi che hanno ancora bisogno di una persona: {n}%",
  build_size_line: "Dimensione: {size}",
  fact_trigger: "cosa avvia il lavoro",
  fact_people: "chi ci lavora",
  fact_inputs: "cosa arriva",
  fact_decisions: "cosa si decide",
  fact_volume_per_week: "casi a settimana",
  fact_minutes_per_case: "minuti per caso",
  fact_heaviest_part: "la parte più pesante",
  fact_errors: "gli errori",
  fact_delay_cost: "il costo dei ritardi",
  fact_systems: "i sistemi usati",

  // --- page only ---
  quote_label: "Dalle tue parole",
  missing_intro: "Informazioni che mancano alla stima. Le definiamo insieme.",
  question_progress: "Domanda {n}",
  dont_know_value: "non lo so",
  number_hint: "Scrivi un numero. Va bene anche una stima.",
  code_sent_to: "Ti abbiamo mandato un codice di 6 cifre a {email}. Vale 15 minuti.",
  code_resent: "Ti abbiamo mandato un nuovo codice.",
  report_to: "Ti mandiamo il rapporto in PDF e un link privato a {email}.",
  sent_to: "Lo ricevi a {email} tra pochi minuti, con il PDF e il link privato. Se non lo trovi, guarda anche nella posta indesiderata.",
  mail_link_subject: "Dove serve l'AI?",

  // --- map view ---
  mode_label: "Mostra il processo",
  mode_today: "Oggi",
  mode_after: "Con l'AI",
  caption_today: "Oggi una persona svolge ogni passaggio, per ogni caso.",
  caption_after: "Con l'AI ogni passaggio va a regole software, AI o una persona; i casi da controllare passano da una persona.",
  legend_label: "Legenda",
  scene_keys_label: "Apri il dettaglio di un passaggio",
  step_button: "Passaggio {n}: {title}",

  // --- form checks ---
  need_email: "Scrivi la tua email di lavoro.",
  need_code: "Scrivi il codice di 6 cifre che hai ricevuto.",
  need_process: "Descrivi il processo con qualche frase in più (almeno 20 caratteri).",
  need_sector: "Scrivi il settore della tua azienda.",
  need_size: "Scegli la dimensione della tua azienda.",
  need_answer: "Scrivi una risposta, oppure scegli «Non lo so».",
  need_name: "Scrivi il tuo nome.",
  need_company: "Scrivi il nome della tua azienda.",
  need_consent: "Per mandarti il rapporto ci serve il tuo consenso.",

  // --- API errors shown in place ---
  err_invalid_email: "L'indirizzo email non sembra valido. Controllalo e riprova.",
  err_disposable: "Usa la tua email di lavoro: gli indirizzi temporanei non sono accettati.",
  err_too_many_codes: "Hai chiesto troppi codici per oggi. Riprova domani.",
  err_too_many_audits: "Da questa connessione sono partite troppe analisi oggi. Riprova domani.",
  err_too_many_reports: "Il rapporto ti è già stato mandato più volte. Cercalo nella tua email, anche nella posta indesiderata.",
  err_mail_failed: "Non siamo riusciti a mandare l'email. Riprova tra poco.",
  err_wrong_code: "Il codice non è corretto. Controllalo e riprova.",
  err_expired: "Il codice è scaduto. Chiedine uno nuovo.",
  err_too_many_attempts: "Troppi tentativi con questo codice. Chiedine uno nuovo.",
  err_session: "La sessione è scaduta. Conferma di nuovo la tua email per continuare.",
  err_invalid_request: "Controlla i campi e riprova.",
  err_network: "Non riusciamo a raggiungere il servizio. Controlla la connessione e riprova.",
  err_internal: "Qualcosa non ha funzionato. Riprova tra poco.",
};
