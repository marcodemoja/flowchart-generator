// The visitor flow: one screen visible at a time inside <main>. Session data lives in
// sessionStorage so a reload resumes the audit. All API and visitor text goes through textContent.
// Order: start -> process (no session needed, kept as a draft) -> email -> code -> POST /audits with the
// draft. No AI call happens before the email is confirmed; a valid session skips email and code.
(function () {
  'use strict';

  const cfg = window.AUDIT_CONFIG || {};
  const LANG = cfg.lang === 'en' ? 'en' : 'it';
  const S = window.AUDIT_STRINGS;
  const R = window.AuditRender;
  const api = window.AuditApi.create(cfg.apiBase || '');
  const main = document.getElementById('audit');
  const EXAMPLE_URL = '/assets/audit/example-map.json';
  const THREE_URL = '/assets/js/three.min.js';
  const SCENE_URL = '/assets/audit/scene.js';
  const POLL_MS = 3000;
  const POLL_LIMIT_MS = 180000;  // a map build is several AI calls in a row

  const K = {
    token: 'audit.token', id: 'audit.id', email: 'audit.email', partner: 'audit.partner', qn: 'audit.qn',
    resume: 'audit.resume',  // audit id from an emailed link (?a=), restored after the next verify
    draft: 'audit.draft',    // the process screen, kept until POST /audits succeeds
  };
  const ID_RE = /^[A-Za-z0-9_-]{1,64}$/;
  const ss = {
    get(k) { try { return sessionStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { sessionStorage.setItem(k, String(v)); } catch (e) { /* private mode: no resume */ } },
    del(k) { try { sessionStorage.removeItem(k); } catch (e) { /* ignore */ } },
  };

  const $ = (sel, root) => (root || main).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || main).querySelectorAll(sel));
  const screen = (name) => $('[data-screen="' + name + '"]');
  const form = (name) => $('[data-form="' + name + '"]');

  let current = 'start';
  let lastAction = null;   // what "Riprova" repeats
  let scenes = [];         // mounted 3D scenes, destroyed on screen change
  let pollTimer = null;
  let currentQuestion = null;
  let currentMap = null;
  let exampleMap = null;   // the fixed example on the start page, once loaded
  let screenSeq = 0;       // bumps on every screen change: a late reply for an old screen is ignored

  // --- screens ----------------------------------------------------------------------------------

  function show(name, opts) {
    if (pollTimer && name !== 'building') { clearTimeout(pollTimer); pollTimer = null; }
    const prev = current;
    if (name !== prev) destroyScenes();
    $$('[data-screen]').forEach((s) => { s.hidden = s.getAttribute('data-screen') !== name; });
    current = name;
    screenSeq += 1;
    if (name === 'start' && prev !== 'start' && exampleMap) mountScene($('[data-example-scene]'), exampleMap);
    if (!(opts && opts.noFocus)) {
      const h = $('[data-screen="' + name + '"] h1');
      if (h) h.focus();
    }
  }

  function destroyScenes() {
    scenes.forEach((s) => { try { s.destroy(); } catch (e) { /* ignore */ } });
    scenes = [];
  }

  // three.js (about 600 KB) and the scene module load only when a map is shown with motion allowed:
  // the script is added once, then scene.js is imported. One promise for the whole page.
  let scenePromise = null;
  function loadScene() {
    if (!scenePromise) {
      scenePromise = new Promise((resolve, reject) => {
        if (window.THREE) { resolve(); return; }
        const s = document.createElement('script');
        s.src = THREE_URL;
        s.async = true;
        s.onload = () => resolve();
        s.onerror = () => reject(new Error('three.js did not load'));
        document.head.appendChild(s);
      }).then(() => import(SCENE_URL));
    }
    return scenePromise;
  }

  function reducedMotion() {
    return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  }

  // The map view: today / after switch, a one-line caption, the role legend and the stage, which holds
  // the 3D scene (scene.js) or, without WebGL or with reduced motion, a still SVG.
  function mountScene(container, map) {
    if (!container || !map) return;
    try {
      scenes.push(mountMapView(container, map));
    } catch (e) {
      container.textContent = '';  // the list below is always there
    }
  }

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = String(text);
    return n;
  }

  const KIND_ORDER = ['rules', 'ai', 'person', 'verify'];
  function stepKind(step, mode) {
    if (mode !== 'after') return 'person';
    return step.role && !step.to_verify ? step.role.main : 'verify';
  }

  function mountMapView(container, map) {
    container.textContent = '';
    let mode = 'after';
    const ai = R.usesAI(map);  // without AI the switch and the caption say "after the work"
    const anyAiHelp = (map.steps || []).some(R.hasAiHelp);
    const bar = el('div', 'audit-scene-bar');
    const group = el('div', 'audit-switch');
    group.setAttribute('role', 'group');
    group.setAttribute('aria-label', S.mode_label);
    const buttons = {};
    ['today', 'after'].forEach((m) => {
      const b = el('button', 'audit-switch-btn', m === 'after' && !ai ? S.mode_after_no_ai : S['mode_' + m]);
      b.type = 'button';
      b.setAttribute('data-mode', m);
      b.addEventListener('click', () => setMode(m));
      buttons[m] = b;
      group.appendChild(b);
    });
    const legend = el('ul', 'audit-legend');
    legend.setAttribute('aria-label', S.legend_label);
    bar.append(group, legend);
    const caption = el('p', 'audit-scene-caption');
    const stage = el('div', 'audit-scene-view');
    container.append(bar, caption, stage);

    let scene = null;
    let view = 'loading';  // then '3d' or 'svg'
    let dead = false;
    const screenAtMount = current;
    function useSvg() {
      if (dead) return;
      scene = null;
      view = 'svg';
      container.setAttribute('data-view', view);
      drawSvg(stage, map, mode);
    }

    function setMode(m) {
      mode = m;
      Object.keys(buttons).forEach((k) => buttons[k].setAttribute('aria-pressed', String(k === m)));
      caption.textContent = m === 'after' && !ai ? S.caption_after_no_ai : S['caption_' + m];
      legend.textContent = '';
      const kinds = new Set((map.steps || []).map((s) => stepKind(s, m)));
      KIND_ORDER.filter((k) => kinds.has(k)).forEach((k) => {
        const li = el('li');
        li.setAttribute('data-role', k);
        const shape = el('span', 'audit-shape');
        shape.setAttribute('aria-hidden', 'true');
        li.append(shape, document.createTextNode(k === 'verify' ? S.to_verify : S['role_' + k]));
        legend.appendChild(li);
      });
      if (m === 'after' && anyAiHelp) {  // the small diamond on a step where AI helps without leading
        const li = el('li');
        li.setAttribute('data-role', 'aihelp');
        const shape = el('span', 'audit-shape');
        shape.setAttribute('aria-hidden', 'true');
        li.append(shape, document.createTextNode(S.legend_ai_help));
        legend.appendChild(li);
      }
      if (scene) scene.setMode(m);
      else if (view === 'svg') drawSvg(stage, map, m);
    }
    setMode(mode);

    if (reducedMotion()) {
      useSvg();
    } else {
      container.setAttribute('data-view', view);
      loadScene().then((AS) => {
        // the screen changed while three.js loaded: leaving a screen destroys its views (dead); show() of
        // the same screen bumps screenSeq but keeps this view, so the view and the screen name decide
        if (dead || current !== screenAtMount) return;
        if (!AS.canRender3D()) { useSvg(); return; }
        try {
          scene = AS.mountScene(stage, map, { mode, strings: S, aiHelp: R.hasAiHelp,
            help: (step) => [R.aiHelpLabel(step, S), R.checkLabel(step, S)].filter(Boolean).join(' · ') });
          view = '3d';
          container.setAttribute('data-view', view);
        } catch (e) {
          stage.textContent = '';
          useSvg();
        }
      }, useSvg);
    }

    return {
      destroy() {
        dead = true;
        if (scene) scene.destroy();
        container.textContent = '';
      },
    };
  }

  // --- still map: the same drawing as the report (audit/report.py map_svg) ---------------------

  const SVG_NS = 'http://www.w3.org/2000/svg';
  const SVG_BG = '#0C1626';
  const SVG_COLOURS = { rules: '#8CC8FF', ai: '#FFC65C', person: '#FF9FBF' };
  const SVG_VERIFY = '#B8C4D4';
  const PER_ROW = 4, CELL_W = 240, CELL_H = 185, PAD = 20, SR = 26;
  const LABEL_FONT = 20, NUM_FONT = 22, LABEL_WRAP = 22, LABEL_LINE_H = 24;

  function svgEl(tag, attrs, text) {
    const n = document.createElementNS(SVG_NS, tag);
    Object.keys(attrs || {}).forEach((k) => n.setAttribute(k, String(attrs[k])));
    if (text !== undefined) n.textContent = String(text);
    return n;
  }

  // Like Python's textwrap.wrap(width, break_long_words=True, max_lines=3, placeholder="…").
  function wrap(text, width, maxLines) {
    const words = String(text || '').split(/\s+/).filter(Boolean);
    const lines = [];
    let line = '';
    words.forEach((w) => {
      while (w.length > width) {
        const room = line ? width - line.length - 1 : width;
        if (room <= 0) { lines.push(line); line = ''; continue; }
        lines.push(line ? line + ' ' + w.slice(0, room) : w.slice(0, room));
        line = '';
        w = w.slice(room);
      }
      if (!line) line = w;
      else if (line.length + 1 + w.length <= width) line += ' ' + w;
      else { lines.push(line); line = w; }
    });
    if (line) lines.push(line);
    if (lines.length <= maxLines) return lines.length ? lines : [''];
    const out = lines.slice(0, maxLines);
    let lastLine = out[maxLines - 1];
    while (lastLine.length + 1 > width && lastLine.indexOf(' ') > 0) lastLine = lastLine.slice(0, lastLine.lastIndexOf(' '));
    out[maxLines - 1] = lastLine.slice(0, width - 1) + '…';
    return out;
  }

  function svgShape(kind, cx, cy) {
    if (kind === 'verify') {
      return svgEl('circle', { cx, cy, r: SR, fill: 'none', stroke: SVG_VERIFY, 'stroke-width': 3,
        'stroke-dasharray': '6 5' });
    }
    const c = SVG_COLOURS[kind];
    const paint = { fill: c, 'fill-opacity': 0.18, stroke: c, 'stroke-width': 3 };
    if (kind === 'rules') {
      return svgEl('rect', Object.assign({ x: cx - SR, y: cy - SR, width: 2 * SR, height: 2 * SR, rx: 4 }, paint));
    }
    if (kind === 'ai') {
      const pts = `${cx},${cy - SR - 4} ${cx + SR + 4},${cy} ${cx},${cy + SR + 4} ${cx - SR - 4},${cy}`;
      return svgEl('polygon', Object.assign({ points: pts }, paint));
    }
    return svgEl('circle', Object.assign({ cx, cy, r: SR }, paint));
  }

  function drawSvg(stage, map, mode) {
    const steps = map.steps || [];
    const n = steps.length;
    const rows = Math.max(1, Math.ceil(n / PER_ROW));
    const cols = Math.min(PER_ROW, Math.max(n, 1));
    const w = cols * CELL_W + 2 * PAD, h = rows * CELL_H + 2 * PAD;
    const svg = svgEl('svg', { viewBox: `0 0 ${w} ${h}`, role: 'img', class: 'audit-map-svg', 'data-mode': mode });
    svg.setAttribute('aria-label', S.h_map);
    svg.appendChild(svgEl('rect', { x: 0, y: 0, width: w, height: h, fill: SVG_BG }));
    steps.forEach((s, i) => {
      const row = Math.floor(i / PER_ROW), col = i % PER_ROW;
      const cx = PAD + col * CELL_W + CELL_W / 2, cy = PAD + row * CELL_H + 45;
      if (col < PER_ROW - 1 && i < n - 1) {
        svg.appendChild(svgEl('line', { x1: cx + SR + 8, y1: cy, x2: cx + CELL_W - SR - 8, y2: cy,
          stroke: '#3A4B63', 'stroke-width': 2 }));
      }
      const g = svgEl('g', { 'data-row': row, 'data-step': s.id, 'data-role': stepKind(s, mode) });
      g.appendChild(svgShape(stepKind(s, mode), cx, cy));
      if (mode === 'after' && R.hasAiHelp(s)) {  // same mark as report._ai_mark
        const x = cx + SR + 4, y = cy - SR - 4, d = 9;
        g.appendChild(svgEl('polygon', { 'data-ai-help': '1', fill: SVG_COLOURS.ai,
          points: `${x},${y - d} ${x + d},${y} ${x},${y + d} ${x - d},${y}` }));
      }
      g.appendChild(svgEl('text', { x: cx, y: cy + 8, 'text-anchor': 'middle', 'font-size': NUM_FONT, fill: '#FFFFFF',
        'font-family': 'Helvetica, Arial, sans-serif' }, i + 1));
      wrap(s.title, LABEL_WRAP, 3).forEach((line, k) => {
        g.appendChild(svgEl('text', { x: cx, y: cy + SR + 28 + LABEL_LINE_H * k, 'text-anchor': 'middle',
          'font-size': LABEL_FONT, fill: '#E6EDF7', 'font-family': 'Helvetica, Arial, sans-serif' }, line));
      });
      svg.appendChild(g);
    });
    stage.textContent = '';
    stage.appendChild(svg);
  }

  // --- errors and busy state --------------------------------------------------------------------

  function setError(f, text) {
    const p = $('[data-error]', f);
    if (!p) return;
    p.textContent = text || '';
    p.hidden = !text;
  }

  function errorText(code) {
    return S['err_' + code] || S.err_internal;
  }

  function invalid(f, input, text) {
    setError(f, text);
    if (input) {
      input.setAttribute('aria-invalid', 'true');
      input.focus();
    }
    return false;
  }

  function clearInvalid(f) {
    setError(f, '');
    $$('[aria-invalid]', f).forEach((i) => i.removeAttribute('aria-invalid'));
  }

  // Runs one request with the screen's buttons disabled (no double submit).
  async function busy(scope, fn) {
    const buttons = $$('button', scope);
    if (scope.getAttribute('aria-busy') === 'true') return undefined;
    scope.setAttribute('aria-busy', 'true');
    buttons.forEach((b) => { b.disabled = true; });
    try {
      return await fn();
    } finally {
      scope.removeAttribute('aria-busy');
      buttons.forEach((b) => { b.disabled = false; });
    }
  }

  // Errors that change screen; anything else is shown in the form.
  const SCREEN_ERRORS = ['quota', 'daily_limit', 'too_many_audits', 'insufficient', 'ai_unavailable'];
  function handle(err, f, retry) {
    const code = (err && err.code) || 'internal';
    if (retry) lastAction = retry;
    if (code === 'session') {
      clearSession();
      showEmail();
      setError(form('email'), S.err_session);
      return;
    }
    if (code === 'daily_limit') prepareDailyLimit();
    if (SCREEN_ERRORS.indexOf(code) >= 0) {
      show(code);
      return;
    }
    if (code === 'not_found') {
      ss.del(K.id); ss.del(K.qn);
      show('process');
      return;
    }
    if (f) { setError(f, errorText(code)); return; }
    $('[data-error-text]').textContent = errorText(code);
    show('error');
  }

  function clearSession() {
    [K.token, K.id, K.qn].forEach(ss.del);
  }

  function token() { return ss.get(K.token); }
  function auditId() { return ss.get(K.id); }

  // --- start ------------------------------------------------------------------------------------

  // An emailed link (?a=) goes straight to the email check; otherwise the visitor writes the process.
  $('[data-action="begin"]').addEventListener('click', () => {
    if (ss.get(K.resume) && !token()) showEmail();
    else showProcess();
  });

  // --- email ------------------------------------------------------------------------------------

  function showEmail() {
    const f = form('email');
    clearInvalid(f);
    const saved = ss.get(K.email);
    if (saved && !f.elements.email.value) f.elements.email.value = saved;
    const edit = $('[data-action="edit-process"]', f);
    if (edit) edit.hidden = !!ss.get(K.resume);  // a pending resume link has no process to edit
    show('email');
  }

  $('[data-action="edit-process"]', form('email')).addEventListener('click', () => showProcess());

  form('email').addEventListener('submit', (e) => {
    e.preventDefault();
    const f = e.currentTarget;
    clearInvalid(f);
    const input = f.elements.email;
    const email = input.value.trim();
    if (!email || email.indexOf('@') < 1) return invalid(f, input, email ? S.err_invalid_email : S.need_email);
    busy(f, async () => {
      try {
        await api.requestCode(email, LANG);
        ss.set(K.email, email);
        showCode(email);
      } catch (err) {
        handle(err, f);
      }
    });
    return false;
  });

  function showCode(email) {
    const f = form('code');
    clearInvalid(f);
    f.reset();
    $('[data-info]', f).hidden = true;
    $('[data-code-sent-to]').textContent = R.fmt(S.code_sent_to, { email });
    show('code');
  }

  // --- code -------------------------------------------------------------------------------------

  form('code').addEventListener('submit', (e) => {
    e.preventDefault();
    const f = e.currentTarget;
    clearInvalid(f);
    const input = f.elements.code;
    const code = input.value.replace(/\s+/g, '');
    if (!/^\d{6}$/.test(code)) return invalid(f, input, S.need_code);
    busy(f, async () => {
      try {
        const res = await api.verify(ss.get(K.email) || '', code, ss.get(K.partner));
        ss.set(K.token, res.token);
        const resume = ss.get(K.resume);
        if (resume) {
          // Back from the emailed link: reopen that audit (a 404 lands on the process screen).
          // The stale draft goes, so a later verify can never start a second audit from it. K.resume is
          // deleted by restore() once it succeeds; a session error keeps it for the next verify.
          ss.del(K.draft); ss.del(K.qn);
          ss.set(K.id, resume);
          await restore();
          return;
        }
        if (res.audits_left === 0) { show('quota'); return; }
        // The process was written before the email: start the audit with it right away.
        const d = readDraft();
        if (!d) { showProcess(); return; }
        show('loading');
        await createAudit(d);
      } catch (err) {
        handle(err, f);
      }
    });
    return false;
  });

  $('[data-action="resend"]', form('code')).addEventListener('click', () => {
    const f = form('code');
    clearInvalid(f);
    busy(f, async () => {
      try {
        await api.requestCode(ss.get(K.email) || '', LANG);
        const info = $('[data-info]', f);
        info.textContent = S.code_resent;
        info.hidden = false;
      } catch (err) {
        handle(err, f);
      }
    });
  });

  $('[data-action="change-email"]', form('code')).addEventListener('click', () => {
    clearInvalid(form('email'));
    show('email', { noFocus: true });
    form('email').elements.email.focus();
  });

  // --- process ----------------------------------------------------------------------------------

  const DRAFT_FIELDS = ['process_text', 'sector', 'size'];

  function saveDraft() {
    const f = form('process');
    const d = {};
    DRAFT_FIELDS.forEach((k) => { d[k] = f.elements[k].value; });
    ss.set(K.draft, JSON.stringify(d));
  }

  function fillDraft() {
    const f = form('process');
    let d = null;
    try { d = JSON.parse(ss.get(K.draft) || 'null'); } catch (e) { d = null; }
    if (!d || typeof d !== 'object') return;
    DRAFT_FIELDS.forEach((k) => {
      const el = f.elements[k];
      if (!el.value && typeof d[k] === 'string') el.value = d[k];
    });
  }

  // The saved draft, trimmed, when it is complete enough to start an audit; otherwise null.
  function readDraft() {
    let d = null;
    try { d = JSON.parse(ss.get(K.draft) || 'null'); } catch (e) { d = null; }
    if (!d || typeof d !== 'object') return null;
    const text = typeof d.process_text === 'string' ? d.process_text.trim() : '';
    const sector = typeof d.sector === 'string' ? d.sector.trim() : '';
    const size = typeof d.size === 'string' ? d.size : '';
    if (text.length < 20 || !sector || !size) return null;
    return { process_text: text, sector, size };
  }

  function showProcess() {
    clearInvalid(form('process'));
    fillDraft();
    show('process');
  }

  form('process').addEventListener('input', saveDraft);
  form('process').addEventListener('change', saveDraft);

  $$('[data-starter]', form('process')).forEach((chip) => {
    chip.addEventListener('click', () => {
      const ta = form('process').elements.process_text;
      const starter = chip.getAttribute('data-starter');
      if (!ta.value.trim() || $$('[data-starter]').some((c) => ta.value === c.getAttribute('data-starter'))) {
        ta.value = starter;
      }
      saveDraft();
      ta.focus();
      ta.setSelectionRange(ta.value.length, ta.value.length);
    });
  });

  form('process').addEventListener('submit', (e) => {
    e.preventDefault();
    const f = e.currentTarget;
    clearInvalid(f);
    const text = f.elements.process_text.value.trim();
    const sector = f.elements.sector.value.trim();
    const size = f.elements.size.value;
    if (text.length < 20) return invalid(f, f.elements.process_text, S.need_process);
    if (!sector) return invalid(f, f.elements.sector, S.need_sector);
    if (!size) return invalid(f, f.elements.size, S.need_size);
    saveDraft();
    if (!token()) { showEmail(); return false; }
    busy(f, () => createAudit({ process_text: text, sector, size }));
    return false;
  });

  // POST /audits with the process; the draft is cleared only on success. Called from the process
  // screen (valid session) or right after the email check. Errors shown in a form go to the process
  // screen; a session error goes back to the email screen, with the draft kept.
  async function createAudit(d) {
    try {
      const res = await api.createAudit(token(), { process_text: d.process_text, sector: d.sector, size: d.size,
        lang: LANG });
      ss.set(K.id, res.audit_id);
      ss.set(K.qn, 1);
      ss.del(K.draft);
      lastAction = null;  // a later error screen must not re-run retryCreate
      if (res.question) showQuestion(res.question, 1);
      else showExample();
    } catch (err) {
      const code = (err && err.code) || 'internal';
      const inForm = code !== 'session' && code !== 'not_found' && SCREEN_ERRORS.indexOf(code) < 0;
      if (inForm && current !== 'process') showProcess();
      handle(err, form('process'), retryCreate);
    }
  }

  function retryCreate() {
    const d = readDraft();
    if (!d) { showProcess(); return undefined; }
    return createAudit(d);
  }

  // --- question ---------------------------------------------------------------------------------

  function showQuestion(q, n) {
    currentQuestion = q;
    const f = form('question');
    clearInvalid(f);
    $('[data-question-progress]', f).textContent = R.fmt(S.question_progress, { n });
    const box = $('[data-question-control]', f);
    box.textContent = '';
    const id = 'audit-answer';
    if (q.input === 'choice') {
      const fs = document.createElement('fieldset');
      fs.className = 'audit-choice';
      const legend = document.createElement('legend');
      legend.textContent = q.text;
      fs.appendChild(legend);
      (q.options || []).forEach((opt, i) => {
        const row = document.createElement('div');
        row.className = 'audit-check';
        const input = document.createElement('input');
        input.type = 'radio';
        input.name = 'answer';
        input.id = id + '-' + i;
        input.value = opt;
        const label = document.createElement('label');
        label.htmlFor = input.id;
        label.textContent = opt;
        row.appendChild(input);
        row.appendChild(label);
        fs.appendChild(row);
      });
      // The page adds its own "something else", with a field to say what: a bare "something else"
      // tells the interview nothing.
      const row = document.createElement('div');
      row.className = 'audit-check audit-other';
      const other = document.createElement('input');
      other.type = 'radio';
      other.name = 'answer';
      other.id = id + '-other';
      other.value = '';
      other.setAttribute('data-other', '');
      const otherLabel = document.createElement('label');
      otherLabel.htmlFor = other.id;
      otherLabel.textContent = S.choice_other;
      const text = document.createElement('input');
      text.type = 'text';
      text.maxLength = 300;
      text.hidden = true;
      text.setAttribute('data-other-text', '');
      text.setAttribute('aria-label', S.choice_other_label);
      text.placeholder = S.choice_other_label;
      row.append(other, otherLabel, text);
      fs.appendChild(row);
      fs.addEventListener('change', () => {
        text.hidden = !other.checked;
        if (other.checked) text.focus();
      });
      box.appendChild(fs);
    } else {
      const field = document.createElement('div');
      field.className = 'audit-field';
      const label = document.createElement('label');
      label.htmlFor = id;
      label.className = 'audit-question';
      label.textContent = q.text;
      field.appendChild(label);
      let input;
      if (q.input === 'number') {
        input = document.createElement('input');
        input.type = 'number';
        input.setAttribute('inputmode', 'decimal');
        input.min = '0';
        input.step = 'any';
        const hint = document.createElement('p');
        hint.className = 'audit-hint';
        hint.id = id + '-hint';
        hint.textContent = S.number_hint;
        input.setAttribute('aria-describedby', hint.id);
        field.appendChild(input);
        field.appendChild(hint);
      } else {
        input = document.createElement('textarea');
        input.rows = 4;
        input.maxLength = 2000;
        field.appendChild(input);
      }
      input.id = id;
      input.name = 'answer';
      box.appendChild(field);
    }
    show('question');
  }

  function readAnswer(f) {
    if (currentQuestion && currentQuestion.input === 'choice') {
      const checked = $('input[name="answer"]:checked', f);
      if (checked && checked.hasAttribute('data-other')) return $('[data-other-text]', f).value.trim();
      return checked ? checked.value : '';
    }
    const input = $('[name="answer"]', f);
    return input ? input.value.trim() : '';
  }

  function sendAnswer(answer) {
    const f = form('question');
    clearInvalid(f);
    const run = () => busy(f, async () => {
      try {
        const res = await api.answer(token(), auditId(), answer);
        const n = Number(ss.get(K.qn) || 1) + 1;
        ss.set(K.qn, n);
        if (res && res.question) showQuestion(res.question, n);
        else showExample();
      } catch (err) {
        if (err && err.code === 'no_question') { restore(); return; }
        handle(err, f, () => { show('question'); run(); });
      }
    });
    run();
  }

  form('question').addEventListener('submit', (e) => {
    e.preventDefault();
    const f = e.currentTarget;
    const field = $('[name="answer"]', f);
    if (field && field.type === 'number' && field.validity && field.validity.badInput) {
      return invalid(f, field, S.number_hint);  // not a number: the browser hands us an empty value
    }
    const answer = readAnswer(f);
    if (!answer) {
      const otherText = $('[data-other-text]', f);
      const first = otherText && !otherText.hidden ? otherText : $('[name="answer"]', f);
      return invalid(f, first, S.need_answer);
    }
    sendAnswer(answer);
    return false;
  });

  $('[data-action="dont-know"]', form('question')).addEventListener('click', () => sendAnswer(S.dont_know_value));

  // --- example ----------------------------------------------------------------------------------

  function showExample() {
    clearInvalid(form('example'));
    show('example');
  }

  form('example').addEventListener('submit', (e) => {
    e.preventDefault();
    const f = e.currentTarget;
    clearInvalid(f);
    const text = f.elements.example_text.value.trim();
    busy(f, async () => {
      if (text) {
        try {
          await api.example(token(), auditId(), text);
        } catch (err) {
          if (!(err && err.code === 'map_built')) { handle(err, f); return; }
        }
      }
      buildMap();
    });
    return false;
  });

  $('[data-action="skip-example"]', form('example')).addEventListener('click', () => buildMap());

  // --- building and polling ---------------------------------------------------------------------

  async function buildMap() {
    lastAction = buildMap;
    show('building');
    try {
      const m = await api.buildMap(token(), auditId());
      showMap(m);
    } catch (err) {
      if (err && err.code === 'building') { poll(Date.now()); return; }
      if (err && err.code === 'no_question') { restore(); return; }
      handle(err, null, buildMap);
    }
  }

  // Another request is building this map: read the audit every 3 s for up to 3 minutes.
  function poll(started) {
    pollTimer = setTimeout(async () => {
      pollTimer = null;
      if (current !== 'building') return;
      try {
        const res = await api.getAudit(token(), auditId());
        if (current !== 'building') return;
        if (res.map) { showMap(res.map); return; }
        if (res.status === 'building' && Date.now() - started < POLL_LIMIT_MS) { poll(started); return; }
        lastAction = buildMap;
        show('ai_unavailable');  // the other build stopped or took too long: offer a retry
      } catch (err) {
        handle(err, null, buildMap);
      }
    }, POLL_MS);
  }

  // --- map and report ---------------------------------------------------------------------------

  function showMap(m) {
    currentMap = m;
    destroyScenes();
    const root = $('[data-map-root]');
    const sceneBox = R.renderResult(root, m, S);
    const f = form('report');
    clearInvalid(f);
    $('[data-report-to]', f).textContent = R.fmt(S.report_to, { email: ss.get(K.email) || '' });
    show('map');
    mountScene(sceneBox, m);
  }

  form('report').addEventListener('submit', (e) => {
    e.preventDefault();
    const f = e.currentTarget;
    clearInvalid(f);
    const name = f.elements.name.value.trim();
    const company = f.elements.company.value.trim();
    if (!name) return invalid(f, f.elements.name, S.need_name);
    if (!company) return invalid(f, f.elements.company, S.need_company);
    if (!f.elements.consent.checked) return invalid(f, f.elements.consent, S.need_consent);
    busy(f, async () => {
      try {
        await api.report(token(), auditId(), name, company);
        $('[data-sent-to]').textContent = R.fmt(S.sent_to, { email: ss.get(K.email) || '' });
        show('sent');
      } catch (err) {
        handle(err, f);
      }
    });
    return false;
  });

  // --- shared actions ---------------------------------------------------------------------------

  $$('[data-action="restart"]').forEach((b) => b.addEventListener('click', () => {
    ss.del(K.id); ss.del(K.qn); ss.del(K.draft);
    currentMap = null;
    form('process').reset();
    form('example').reset();
    form('report').reset();
    showProcess();  // the session, if any, is kept
  }));

  // After "insufficient" the audit is still open: an example often gives the missing material.
  $$('[data-action="add-example"]').forEach((b) => b.addEventListener('click', () => showExample()));

  $$('[data-action="retry"]').forEach((b) => b.addEventListener('click', () => {
    const action = lastAction || restore;
    busy(b.closest('[data-screen]'), async () => { await action(); });
  }));

  $('[data-action="back-to-map"]').addEventListener('click', () => {
    if (currentMap) showMap(currentMap);
  });

  // The link back to this audit: ?a=<audit id> (restored after the next email check), plus the partner.
  function setMailLink(a) {
    const params = new URLSearchParams();
    params.set('a', auditId());
    const partner = ss.get(K.partner);
    if (partner) params.set(cfg.partnerParam || 'p', partner);
    const url = location.origin + location.pathname + '?' + params.toString();
    a.href = 'mailto:' + encodeURIComponent(ss.get(K.email) || '') +
      '?subject=' + encodeURIComponent(S.mail_link_subject) + '&body=' + encodeURIComponent(url);
  }

  // The daily limit says what is kept: the saved audit (with a link to it) or the draft in this tab.
  function prepareDailyLimit() {
    const box = screen('daily_limit');
    const which = auditId() ? 'audit' : 'draft';
    $$('[data-limit]', box).forEach((p) => { p.hidden = p.getAttribute('data-limit') !== which; });
    const a = $('[data-mail-link]', box);
    if (!a) return;
    a.hidden = which !== 'audit';
    if (which === 'audit') setMailLink(a);
  }

  // --- restore ----------------------------------------------------------------------------------

  // Resume from sessionStorage: pending question, finished map, a build in progress, or the next step.
  // While it loads, the loading screen is shown (no form usable); a reply that comes back after the
  // screen changed is ignored.
  async function restore(opts) {
    if (!token()) { show('start'); return; }
    if (!auditId()) { showProcess(); return; }
    show('loading', opts);
    const seq = screenSeq;
    try {
      const res = await api.getAudit(token(), auditId());
      if (seq !== screenSeq) return;
      ss.del(K.resume);
      if (res.map) showMap(res.map);
      else if (res.question) showQuestion(res.question, Number(ss.get(K.qn) || 1));
      else if (res.status === 'building') { show('building'); poll(Date.now()); }
      else showExample();
    } catch (err) {
      if (seq !== screenSeq) return;
      if (err && err.code === 'not_found') ss.del(K.resume);  // nothing to resume any more
      handle(err, null, restore);
    }
  }

  // --- example map on the start page ------------------------------------------------------------

  async function loadExample() {
    const box = $('[data-example]');
    if (!box) return;
    try {
      const res = await fetch(EXAMPLE_URL);
      if (!res.ok) return;
      const json = await res.json();
      const m = json && json[LANG] && json[LANG].steps ? json[LANG] : json;
      if (!m || !Array.isArray(m.steps)) return;
      R.renderMap($('[data-example-list]', box), m, S);
      box.hidden = false;
      exampleMap = m;
      if (current === 'start') mountScene($('[data-example-scene]', box), m);
    } catch (e) {
      /* no example: the page works without it */
    }
  }

  // --- boot -------------------------------------------------------------------------------------

  function boot() {
    $$('[data-t]').forEach((node) => {
      const key = node.getAttribute('data-t');
      if (S[key]) node.textContent = S[key];
    });
    const params = new URLSearchParams(location.search);
    const partner = params.get(cfg.partnerParam || 'p');
    if (partner && ID_RE.test(partner)) ss.set(K.partner, partner);
    const resume = params.get('a');
    if (resume && ID_RE.test(resume)) {
      if (token() && !auditId()) { ss.set(K.id, resume); ss.del(K.draft); }
      else if (!token()) { ss.set(K.resume, resume); ss.del(K.draft); }
    }
    show('start', { noFocus: true });
    loadExample();  // always: the start page may come back
    if (token()) restore({ noFocus: true });
  }

  boot();
})();
