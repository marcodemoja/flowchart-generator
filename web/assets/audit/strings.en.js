// Visitor strings, English (spec §11: "you", plain and expert, "human review", no euro amounts).
// Keys shared with the report (audit/i18n.py) are copied verbatim: keep them in step.
window.AUDIT_STRINGS = {
  // --- same wording as the report (audit/i18n.py) ---
  estimate_notice:
    "This map is a first estimate, built from a ten-minute description. " +
    "It gives you the overall picture. The steps, the numbers and the work itself are defined " +
    "in detail in a conversation with a member of the team.",
  estimate_notice_partner:
    "This map is a first estimate, built from a ten-minute description. " +
    "It gives you the overall picture. The steps, the numbers and the work itself are defined " +
    "in detail in a conversation with {partner}.",
  finding_fallback:
    "We have mapped the steps of the process; " +
    "where to act first is something to choose together.",
  expected_after_monitoring:
    "The lower figure is only reached after a period in which the steps handed to AI " +
    "have been checked.",
  no_numbers:
    "We do not have enough data on volumes and times to estimate the hours. " +
    "We define them together.",
  extendable: "Like every DM Solutions product, the result adapts and extends to what you need.",
  role_rules: "Software rules",
  role_ai: "AI",
  role_person: "Person",
  to_verify: "To verify",
  rules_check: "Software rules check the result",
  ai_exceptions: "AI flags the exceptions",
  ai_draft: "AI prepares a draft",
  ai_prepares: "AI prepares the groundwork",
  person_sample: "Human review of a sample, about 1 case in 20",
  person_uncertain: "Human review of the uncertain cases",
  person_all: "Human review of every case, until measured reliability allows reducing it",
  size_small: "small",
  size_medium: "medium",
  size_large: "large",
  h_finding: "The main point",
  h_map: "The map",
  h_steps: "The steps",
  h_numbers: "Numbers and the figures behind them",
  h_build: "Size of the work",
  h_buy_build: "What to buy and what to build",
  h_missing: "What is missing",
  col_role: "With AI, handled by",
  col_check: "Check",
  col_ai_help: "AI help",
  col_reason: "Why",
  buy_intro: "Ready-made solutions already exist for these steps.",
  build_intro: "These steps need to be built to fit you.",
  none_listed: "None.",
  build_systems_intro: "The work includes connecting to these tools:",
  system_documented: "{name}: a connection for external programs appears to be available, to be confirmed on your version.",
  system_files: "{name}: it usually exchanges data through files to import and export, to be confirmed on your version.",
  system_unknown: "{name}: how to connect is to be checked together.",
  n_cases_week: "Cases per week: {n}",
  n_minutes_case: "Minutes per case: {n}",
  n_cases_month: "Cases per month: {n}",
  n_hours_today: "Hours per month today: {n}",
  n_hours_after: "With AI: between {low} and {high} hours per month",
  n_hours_today_lt1: "Hours per month today: less than 1 hour",
  n_hours_after_lt1: "With AI: less than 1 hour per month",
  n_hours_after_upto: "With AI: up to {high} hours per month",
  n_hours_today_one: "Hours per month today: 1 hour",
  n_hours_after_upto_one: "With AI: up to 1 hour per month",
  n_hours_after_about: "With AI: about {n} hours per month",
  n_hours_after_about_one: "With AI: about 1 hour per month",
  n_person_share: "Cases that still need a person: {n}%",
  build_size_line: "Size: {size}",
  fact_trigger: "what starts the work",
  fact_people: "who works on it",
  fact_inputs: "what comes in",
  fact_decisions: "what is decided",
  fact_volume_per_week: "cases per week",
  fact_minutes_per_case: "minutes per case",
  fact_heaviest_part: "the heaviest part",
  fact_errors: "errors",
  fact_delay_cost: "the cost of delays",
  fact_systems: "the systems used",

  // --- page only ---
  quote_label: "In your words",
  missing_intro: "Information the estimate is missing. We define it together.",
  question_progress: "Question {n}",
  dont_know_value: "don't know",
  number_hint: "Enter a number. An estimate is fine.",
  code_sent_to: "We sent a 6-digit code to {email}. It is valid for 15 minutes.",
  code_resent: "We sent you a new code.",
  report_to: "We send the report as a PDF and a private link to {email}.",
  sent_to: "It reaches {email} in a few minutes, with the PDF and the private link. If you can't find it, check your spam folder too.",
  mail_link_subject: "Where does AI help?",

  // --- map view ---
  mode_label: "Show the process",
  mode_today: "Today",
  mode_after: "With AI",
  caption_today: "Today a person does every step, for every case.",
  caption_after: "With AI each step goes to software rules, AI or a person; the cases to check go to a person.",
  legend_label: "Legend",
  scene_keys_label: "Open the details of a step",
  step_button: "Step {n}: {title}",

  // --- form checks ---
  need_email: "Enter your work email.",
  need_code: "Enter the 6-digit code you received.",
  need_process: "Describe the process in a few more sentences (at least 20 characters).",
  need_sector: "Enter your company's sector.",
  need_size: "Choose your company's size.",
  need_answer: "Write an answer, or choose \"I don't know\".",
  need_name: "Enter your name.",
  need_company: "Enter your company's name.",
  need_consent: "We need your consent to send you the report.",

  // --- API errors shown in place ---
  err_invalid_email: "The email address does not look valid. Check it and try again.",
  err_disposable: "Use your work email: temporary addresses are not accepted.",
  err_too_many_codes: "You have asked for too many codes today. Try again tomorrow.",
  err_too_many_audits: "Too many analyses were started from this connection today. Try again tomorrow.",
  err_too_many_reports: "The report has already been sent to you several times. Look for it in your email, spam folder included.",
  err_mail_failed: "We could not send the email. Try again in a moment.",
  err_wrong_code: "The code is not right. Check it and try again.",
  err_expired: "The code has expired. Ask for a new one.",
  err_too_many_attempts: "Too many attempts with this code. Ask for a new one.",
  err_session: "Your session has expired. Confirm your email again to continue.",
  err_invalid_request: "Check the fields and try again.",
  err_network: "We can't reach the service. Check your connection and try again.",
  err_internal: "Something went wrong. Try again in a moment.",
};
