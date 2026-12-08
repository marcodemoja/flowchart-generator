// Draws a ProcessMap as DOM. All map text (AI or visitor words) goes through textContent: never
// innerHTML. Labels follow the report (audit/report.py) so page and PDF say the same thing.
(function () {
  'use strict';

  function fmt(str, vars) {
    return String(str).replace(/\{(\w+)\}/g, (m, k) => (vars && k in vars ? String(vars[k]) : m));
  }

  function el(tag, attrs, text) {
    const node = document.createElement(tag);
    if (attrs) {
      for (const k of Object.keys(attrs)) {
        if (k === 'className') node.className = attrs[k];
        else node.setAttribute(k, attrs[k]);
      }
    }
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function roleLabel(step, S) {
    return step.role ? S['role_' + step.role.main] : S.to_verify;
  }

  // Same rule as report._check_label: the check only (software rules on the result, human review).
  function checkLabel(step, S) {
    const role = step.role;
    if (!role) return '';
    const parts = [];
    if (role.also === 'rules_check') parts.push(S.rules_check);
    if (role.check && role.check.indexOf('person') === 0) parts.push(S[role.check]);
    return parts.filter(Boolean).join(' · ');
  }

  // Same rule as report._ai_help_label: what the AI does to help at this step.
  const AI_HELP = ['ai_prepares', 'ai_draft', 'ai_exceptions'];
  function aiHelpLabel(step, S) {
    const role = step.role;
    if (!role || AI_HELP.indexOf(role.also) < 0) return '';
    return S[role.also] || '';
  }

  // AI helps at this step without leading it (the scene and the legend mark it).
  function hasAiHelp(step) {
    const role = step && step.role;
    return !!role && !step.to_verify && role.main !== 'ai' && AI_HELP.indexOf(role.also) >= 0;
  }

  // AI leads or helps at least one step (same rule as report.uses_ai). A map without it says
  // "after the work" where the others say "with AI".
  function usesAI(map) {
    return ((map && map.steps) || []).some((s) => s.role && !s.to_verify &&
      (s.role.main === 'ai' || AI_HELP.indexOf(s.role.also) >= 0));
  }

  function stepKind(step) {
    return step.role ? step.role.main : 'verify';
  }

  // The list of steps: number, title, role (or "to verify"), check, AI help, reason, quote.
  function renderMap(root, map, S) {
    root.textContent = '';
    const list = el('ol', { className: 'audit-steps' });
    const ai = usesAI(map);
    (map.steps || []).forEach((step, i) => {
      const li = el('li', { className: 'audit-step', 'data-role': stepKind(step), 'data-step': step.id });
      const head = el('div', { className: 'audit-step-head' });
      head.appendChild(el('span', { className: 'audit-num', 'aria-hidden': 'true' }, i + 1));
      head.appendChild(el('h3', { className: 'audit-step-title' }, step.title));
      li.appendChild(head);

      const dl = el('dl', { className: 'audit-step-facts' });
      const add = (term, value, cls) => {
        if (!value) return;
        dl.appendChild(el('dt', null, term));
        const dd = el('dd', cls ? { className: cls } : null);
        if (cls === 'audit-role') dd.appendChild(el('span', { className: 'audit-shape', 'aria-hidden': 'true' }));
        dd.appendChild(document.createTextNode(value));
        dl.appendChild(dd);
      };
      add(ai ? S.col_role : S.col_role_no_ai, roleLabel(step, S), 'audit-role');
      add(S.col_check, checkLabel(step, S));
      add(S.col_ai_help, aiHelpLabel(step, S));
      add(S.col_cases, step.some_cases ? S.some_cases : '');
      add(S.col_reason, step.reason);
      li.appendChild(dl);

      if (step.quote) {
        const fig = el('figure', { className: 'audit-quote' });
        fig.appendChild(el('figcaption', null, S.quote_label));
        fig.appendChild(el('blockquote', null, step.quote));
        li.appendChild(fig);
      }
      list.appendChild(li);
    });
    root.appendChild(list);
    return list;
  }

  // Python's round() (half to even), so the page and the report show the same figures.
  function pyRound(v) {
    const f = Math.floor(v);
    if (Math.abs(v - f - 0.5) < 1e-9) return f % 2 === 0 ? f : f + 1;
    return Math.round(v);
  }

  // Hours today and after, never "0 hours" (singular 1, single value when alike; same rule as report.hour_lines).
  function hourLines(n, S, ai) {
    const A = (str, vars) => fmt(str, Object.assign({ after: ai === false ? S.after_no_ai : S.after_with_ai }, vars));
    let today;
    if (n.hours_today < 1) today = S.n_hours_today_lt1;
    else if (pyRound(n.hours_today) === 1) today = S.n_hours_today_one;
    else today = fmt(S.n_hours_today, { n: pyRound(n.hours_today) });
    const low = n.hours_after_expected, high = n.hours_after_cautious;
    let after;
    if (high < 1) after = A(S.n_hours_after_lt1);
    else if (low < 1) after = pyRound(high) === 1 ? A(S.n_hours_after_upto_one) : A(S.n_hours_after_upto, { high: pyRound(high) });
    else if (pyRound(low) === pyRound(high)) {
      after = pyRound(high) === 1 ? A(S.n_hours_after_about_one) : A(S.n_hours_after_about, { n: pyRound(high) });
    } else after = A(S.n_hours_after, { low: pyRound(low), high: pyRound(high) });
    return [today, after];
  }

  function section(root, title, cls) {
    const s = el('section', { className: 'audit-block' + (cls ? ' ' + cls : '') });
    s.appendChild(el('h2', null, title));
    root.appendChild(s);
    return s;
  }

  function titleList(ids, byId, S) {
    const ul = el('ul', { className: 'audit-plain-list' });
    const titles = (ids || []).filter((id) => byId[id]).map((id) => byId[id].title);
    if (!titles.length) titles.push(S.none_listed);
    titles.forEach((t) => ul.appendChild(el('li', null, t)));
    return ul;
  }

  // The whole result: notice, finding, scene slot, list, numbers, build, buy/build, missing.
  // Returns the (empty) scene container for the 3D scene.
  function renderResult(root, map, S) {
    root.textContent = '';
    const notice = map.partner ? fmt(S.estimate_notice_partner, { partner: map.partner }) : S.estimate_notice;
    root.appendChild(el('p', { className: 'audit-notice' }, notice));

    const finding = section(root, S.h_finding, 'audit-finding-block');
    finding.appendChild(el('p', { className: 'audit-finding' }, map.main_finding || S.finding_fallback));
    const ai = usesAI(map);
    if (!ai) finding.appendChild(el('p', { className: 'audit-no-ai' }, S.no_ai_note));

    const scene = el('div', { className: 'audit-scene', 'data-scene': '' });
    root.appendChild(scene);

    const steps = section(root, S.h_steps, 'audit-steps-block');
    const listRoot = el('div');
    steps.appendChild(listRoot);
    renderMap(listRoot, map, S);

    const numbers = section(root, S.h_numbers, 'audit-numbers');
    const n = map.numbers;
    if (n) {
      const ul = el('ul', { className: 'audit-plain-list' });
      const r = pyRound;
      [
        fmt(S.n_cases_week, { n: r(n.volume_per_week) }),
        fmt(S.n_minutes_case, { n: r(n.minutes_per_case) }),
        fmt(S.n_cases_month, { n: r(n.cases_per_month) }),
        ...hourLines(n, S, ai),
        fmt(S.n_person_share, { n: r(n.person_cases_share * 100) }),
      ].forEach((line) => ul.appendChild(el('li', null, line)));
      numbers.appendChild(ul);
      if (ai) numbers.appendChild(el('p', { className: 'audit-small' }, S.expected_after_monitoring));
    } else {
      numbers.appendChild(el('p', null, S.no_numbers));
    }

    const build = map.build || {};
    const size = section(root, S.h_build, 'audit-build');
    size.appendChild(el('p', null, fmt(S.build_size_line, { size: S['size_' + build.size] || '' })));
    // The tools the work connects to, with what is known about how each one connects (a closed
    // answer from the server; maps stored before this existed have no list).
    const systems = (build.systems || []).filter((s) => s && s.name && S['system_' + s.connection]);
    if (systems.length) {
      size.appendChild(el('p', null, S.build_systems_intro));
      const ul = el('ul', { className: 'audit-plain-list audit-systems' });
      systems.forEach((s) => ul.appendChild(el('li', null, fmt(S['system_' + s.connection], { name: s.name }))));
      size.appendChild(ul);
    }

    const byId = {};
    (map.steps || []).forEach((s) => { byId[s.id] = s; });
    const bb = section(root, S.h_buy_build, 'audit-buy-build');
    bb.appendChild(el('p', null, S.buy_intro));
    bb.appendChild(titleList(build.buy_step_ids, byId, S));
    bb.appendChild(el('p', null, S.build_intro));
    bb.appendChild(titleList(build.build_step_ids, byId, S));

    const missing = section(root, S.h_missing, 'audit-missing');
    const keys = (map.missing || []).map((k) => S['fact_' + k]).filter(Boolean);
    if (keys.length) {
      missing.appendChild(el('p', null, S.missing_intro));
      missing.appendChild(el('p', null, keys.join(', ')));
    } else {
      missing.appendChild(el('p', null, S.none_listed));
    }

    root.appendChild(el('p', { className: 'audit-extendable' }, S.extendable));
    return scene;
  }

  window.AuditRender = { renderMap, renderResult, fmt, roleLabel, checkLabel, aiHelpLabel, hourLines, hasAiHelp, usesAI };
})();
