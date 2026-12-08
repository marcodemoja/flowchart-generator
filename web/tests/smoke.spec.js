// Smoke tests for the visitor pages. Run: node --test web/tests/*.js
// Uses the globally installed `playwright` package (not @playwright/test). The API is mocked with
// page.route; the pages are served by a tiny static server over web/.
'use strict';

const { test, before, after } = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const ROOT = path.resolve(__dirname, '..');
const TYPES = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8', '.json': 'application/json', '.svg': 'image/svg+xml',
};

const THREE_URL = '/assets/js/three.min.js';
const SITE_THREE = process.env.SITE_THREE || '/home/user/marcodemoja.github.io/assets/js/three.min.js';

let server, base, browser;

before(async () => {
  server = http.createServer((req, res) => {
    let p = decodeURIComponent(new URL(req.url, 'http://x').pathname);
    if (p === THREE_URL) {  // test only: the page loads three.js from the site, which is not in this repo
      if (!fs.existsSync(SITE_THREE)) { res.writeHead(404); res.end('not found'); return; }
      res.writeHead(200, { 'Content-Type': TYPES['.js'] });
      fs.createReadStream(SITE_THREE).pipe(res);
      return;
    }
    if (p.endsWith('/')) p += 'index.html';
    const file = path.join(ROOT, p);
    if (!file.startsWith(ROOT + path.sep) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) {
      res.writeHead(404); res.end('not found'); return;
    }
    res.writeHead(200, { 'Content-Type': TYPES[path.extname(file)] || 'application/octet-stream' });
    fs.createReadStream(file).pipe(res);
  });
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${server.address().port}`;
  browser = await chromium.launch();
});

after(async () => {
  if (browser) await browser.close();
  if (server) await new Promise((r) => server.close(r));
});

const PHONE = { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 1 };

const QUESTIONS = [
  { fact: 'systems', text: 'Quali strumenti usi per gestire le richieste?', input: 'text', options: [] },
  { fact: 'volume_per_week', text: 'Quante richieste arrivano in una settimana?', input: 'number', options: [] },
  { fact: 'errors', text: 'Quanto spesso capita un errore?', input: 'choice',
    options: ['Quasi mai', 'Qualche volta al mese', 'Ogni settimana'] },
];

function makeMap(overrides = {}) {
  const j = (input, criteria, error_cost, authority = false, ready_made = false) =>
    ({ input, criteria, error_cost, authority, ready_made });
  return {
    audit_id: 'a1', lang: 'it',
    main_finding: 'La maggior parte del tempo va nel ricopiare le richieste nel gestionale.',
    steps: [
      { id: 's1', title: 'Leggere la richiesta', quote: 'le richieste arrivano via email, ognuna diversa',
        weight: 30, applies_to_share: 1, judgement: j('free', 'rules', 'medium'),
        role: { rule: 4, main: 'ai', also: 'rules_check', check: 'person_uncertain', remaining_share: 0.25 },
        reason: 'Il testo è libero ma il criterio è una regola.', to_verify: false },
      { id: 's2', title: 'Calcolare il prezzo', quote: 'il listino è in un foglio Excel',
        weight: 30, applies_to_share: 1, judgement: j('structured', 'rules', 'low', false, true),
        role: { rule: 3, main: 'rules', also: 'none', check: 'none', remaining_share: 0 },
        reason: 'Dati strutturati e regole chiare.', to_verify: false },
      { id: 's3', title: 'Approvare lo sconto', quote: 'lo sconto lo decide il titolare',
        weight: 20, applies_to_share: 0.4, judgement: j('free', 'judgement', 'high', true),
        role: { rule: 1, main: 'person', also: 'ai_prepares', check: 'none', remaining_share: 1 },
        reason: 'Serve un’approvazione.', to_verify: false },
      { id: 's4', title: 'Controllare la disponibilità', quote: 'a volte chiamiamo il magazzino',
        weight: 20, applies_to_share: 1, judgement: null, role: null,
        reason: 'Le risposte non bastano per decidere.', to_verify: true },
    ],
    numbers: { volume_per_week: 40, minutes_per_case: 20, cases_per_month: 173.2, hours_today: 57.7, hours_after_expected: 12.4,
      hours_after_cautious: 20.3, person_cases_share: 0.42 },
    build: { points: 9, size: 'medium', buy_step_ids: ['s2'], build_step_ids: ['s1'] },
    missing: ['errors'], partner: null,
    ...overrides,
  };
}

// Mock API. `opts` can override any route with a function (body, state) -> [status, json|null].
async function mockApi(page, opts = {}) {
  const state = {
    calls: [], qIndex: 0, status: 'interview', map: null,
    questions: opts.questions || QUESTIONS, mapData: opts.map || makeMap(),
  };
  const routes = {
    'POST /access/code': () => [204, null],
    'POST /access/verify': () => [200, { token: 'tok-1', audits_left: 2 }],
    'POST /audits': () => [200, { audit_id: 'a1', question: state.questions[0] }],
    'POST /audits/a1/answers': () => {
      state.qIndex += 1;
      return [200, { question: state.questions[state.qIndex] || null }];
    },
    'POST /audits/a1/example': () => [204, null],
    'POST /audits/a1/map': () => { state.status = 'done'; state.map = state.mapData; return [200, state.mapData]; },
    'GET /audits/a1': () => [200, { status: state.status,
      question: state.status === 'interview' ? state.questions[state.qIndex] || null : null, map: state.map }],
    'POST /audits/a1/report': () => [202, null],
    ...opts.routes,
  };
  await page.route((url) => /^\/(access|audits)(\/|$)/.test(url.pathname), async (route) => {
    const req = route.request();
    const key = `${req.method()} ${new URL(req.url()).pathname}`;
    let body = null;
    try { body = req.postDataJSON(); } catch { body = null; }
    state.calls.push({ key, body, auth: req.headers()['authorization'] || null });
    const handler = routes[key];
    if (!handler) { await route.fulfill({ status: 404, contentType: 'application/json', body: '{"error":"not_found"}' }); return; }
    const [status, json] = handler(body, state);
    await route.fulfill({ status, contentType: 'application/json', body: json === null ? '' : JSON.stringify(json) });
  });
  return state;
}

// Start page -> process screen (or the email screen, for an emailed link).
async function begin(page) {
  await page.getByRole('heading', { level: 1, name: "Dove serve l'AI?" }).waitFor();
  await page.getByRole('button', { name: 'Inizia', exact: true }).click();
}

async function confirmEmail(page, email = 'ana@acme.it') {
  await page.getByRole('heading', { level: 1, name: 'Conferma la tua email' }).waitFor();
  await page.getByLabel('La tua email di lavoro').fill(email);
  await page.getByRole('button', { name: 'Mandami il codice' }).click();
  await page.getByLabel('Codice di 6 cifre').fill('123456');
  await page.getByRole('button', { name: 'Conferma il codice' }).click();
}

async function describeProcess(page) {
  await page.getByRole('heading', { level: 1, name: 'Quale processo vuoi analizzare?' }).waitFor();
  await page.getByRole('button', { name: 'Richieste di preventivo' }).click();
  await page.getByLabel('Descrivi il processo').fill(
    'Riceviamo richieste di preventivo via email, le ricopiamo nel gestionale e calcoliamo il prezzo dal listino.');
  await page.getByLabel('Settore').fill('Distribuzione');
  await page.getByLabel("Dimensione dell'azienda").selectOption('10-49');
  await page.getByRole('button', { name: 'Continua', exact: true }).click();
}

// The new order: start -> process -> email -> code (then the audit starts on its own).
async function startAudit(page) {
  await begin(page);
  await describeProcess(page);
  await confirmEmail(page);
}

async function seedSession(context) {
  await context.addInitScript(() => {
    sessionStorage.setItem('audit.token', 'tok-1');
    sessionStorage.setItem('audit.id', 'a1');
    sessionStorage.setItem('audit.email', 'ana@acme.it');
  });
}

test('visitor completes an audit on a phone viewport', async () => {
  const context = await browser.newContext(PHONE);
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const api = await mockApi(page);
  await page.goto(`${base}/it/dove-serve-ai/?p=acme`);
  await page.getByRole('heading', { level: 1, name: "Dove serve l'AI?" }).waitFor();
  await page.screenshot({ path: '/tmp/audit-start-phone.png', fullPage: true });
  assert.equal(await page.locator('#audit-email').isVisible(), false, 'no email on the start page');

  // Process first, with no session and no API call
  await begin(page);
  await page.getByRole('heading', { level: 1, name: 'Quale processo vuoi analizzare?' }).waitFor();
  assert.equal(await page.evaluate(() => document.activeElement.tagName), 'H1');
  await page.screenshot({ path: '/tmp/flow-process-phone.png', fullPage: true });
  await describeProcess(page);
  await page.getByRole('heading', { level: 1, name: 'Conferma la tua email' }).waitFor();
  assert.deepEqual(api.calls, [], 'no API call before the email');
  const draft = JSON.parse(await page.evaluate(() => sessionStorage.getItem('audit.draft')));
  assert.equal(draft.size, '10-49');
  await page.getByText("Ti mandiamo qui il codice per confermare l'indirizzo e, se lo vuoi, il rapporto.",
    { exact: false }).waitFor();
  await page.screenshot({ path: '/tmp/flow-email-phone.png', fullPage: true });

  // Email and code: the audit starts right after the check, with no extra click
  await confirmEmail(page);
  await page.getByText('Domanda 1', { exact: true }).waitFor();
  const verify = api.calls.find((c) => c.key === 'POST /access/verify');
  assert.deepEqual(verify.body, { email: 'ana@acme.it', code: '123456', partner: 'acme' });
  assert.deepEqual(api.calls.find((c) => c.key === 'POST /access/code').body, { email: 'ana@acme.it', lang: 'it' });
  const keys = api.calls.map((c) => c.key);
  assert.ok(keys.indexOf('POST /audits') > keys.indexOf('POST /access/verify'), keys.join(', '));
  const created = api.calls.find((c) => c.key === 'POST /audits');
  assert.equal(created.auth, 'Bearer tok-1');
  assert.equal(created.body.lang, 'it');
  assert.equal(created.body.size, '10-49');
  assert.equal(created.body.sector, 'Distribuzione');
  assert.match(created.body.process_text, /^Riceviamo richieste di preventivo/);
  assert.equal(await page.evaluate(() => sessionStorage.getItem('audit.draft')), null);

  // Question 1: text
  await page.getByLabel(QUESTIONS[0].text).fill('Email e gestionale');
  await page.getByRole('button', { name: 'Avanti' }).click();
  // Question 2: number
  await page.getByText('Domanda 2', { exact: true }).waitFor();
  const num = page.getByLabel(QUESTIONS[1].text);
  assert.equal(await num.getAttribute('type'), 'number');
  assert.equal(await num.getAttribute('inputmode'), 'decimal');
  await num.fill('40');
  await page.getByRole('button', { name: 'Avanti' }).click();
  // Question 3: choice, answered with a radio
  await page.getByText('Domanda 3', { exact: true }).waitFor();
  await page.getByRole('button', { name: 'Non lo so' }).waitFor();
  await page.getByLabel('Qualche volta al mese').check();
  await page.getByRole('button', { name: 'Avanti' }).click();
  const answers = api.calls.filter((c) => c.key === 'POST /audits/a1/answers').map((c) => c.body.answer);
  assert.deepEqual(answers, ['Email e gestionale', '40', 'Qualche volta al mese']);

  // Example: skipped
  await page.getByRole('button', { name: 'Salta e crea la mappa' }).click();
  assert.equal(api.calls.some((c) => c.key === 'POST /audits/a1/example'), false);

  // Map
  const mapScreen = page.locator('[data-screen="map"]');
  await mapScreen.getByRole('heading', { level: 1, name: 'Mappa del processo' }).waitFor();
  const notice = mapScreen.locator('.audit-notice').first();
  await notice.waitFor();
  assert.match(await notice.textContent(), /Questa mappa è una bozza/);
  const finding = mapScreen.getByText(makeMap().main_finding);
  assert.ok((await notice.boundingBox()).y < (await finding.boundingBox()).y, 'notice above the finding');
  const items = mapScreen.locator('ol.audit-steps > li');
  assert.equal(await items.count(), 4);
  assert.match(await items.nth(0).textContent(), /AI/);
  assert.match(await items.nth(1).textContent(), /Regole software/);
  assert.match(await items.nth(2).textContent(), /Persona/);
  assert.match(await items.nth(3).textContent(), /Da confermare insieme/);
  assert.equal(await items.nth(0).locator('blockquote').textContent(), makeMap().steps[0].quote);
  // "Controllo" shows only the check; "Aiuto dell'AI" only the AI's help; empty lines are left out.
  const terms = async (i) => items.nth(i).locator('dt').allTextContents();
  const value = async (i, term) => items.nth(i).locator(`dt:text-is("${term}") + dd`).textContent();
  assert.deepEqual(await terms(0), ["Con l'AI se ne occupa", 'Controllo', 'Perché']);
  assert.equal(await value(0, 'Controllo'),
    'Le regole software verificano il risultato · Revisione umana dei casi incerti');
  assert.deepEqual(await terms(1), ["Con l'AI se ne occupa", 'Perché']);
  assert.deepEqual(await terms(2), ["Con l'AI se ne occupa", "Aiuto dell'AI", 'Perché']);
  assert.equal(await value(2, "Aiuto dell'AI"), "L'AI prepara il lavoro");
  assert.equal((await items.nth(2).textContent()).includes('Aiuto:'), false);
  // The figures the hours come from
  await mapScreen.getByText('Casi a settimana: 40', { exact: true }).waitFor();
  await mapScreen.getByText('Minuti per caso: 20', { exact: true }).waitFor();
  const buyBuild = await mapScreen.locator('.audit-buy-build').textContent();
  assert.equal(buyBuild.includes('Approvare lo sconto'), false);
  assert.ok(buyBuild.includes('Leggere la richiesta') && buyBuild.includes('Calcolare il prezzo'));
  await mapScreen.getByText("Con l'AI: tra 12 e 20 ore al mese").waitFor();
  await mapScreen.getByText('Dimensione: media').waitFor();
  const all = await page.locator('main').textContent();
  assert.equal(all.includes('€'), false);
  await page.screenshot({ path: '/tmp/audit-map-phone.png', fullPage: true });

  // Report
  await page.getByLabel('Nome', { exact: true }).fill('Ana');
  await page.getByLabel('Azienda', { exact: true }).fill('Acme Srl');
  await page.getByRole('checkbox').check();
  await page.getByRole('button', { name: 'Mandami il rapporto' }).click();
  await page.getByRole('heading', { level: 1, name: 'Rapporto in arrivo' }).waitFor();
  const report = api.calls.find((c) => c.key === 'POST /audits/a1/report');
  assert.deepEqual(report.body, { name: 'Ana', company: 'Acme Srl', consent: true });
  await context.close();
});

test('daily limit before the audit exists keeps the draft in the tab', async () => {
  const context = await browser.newContext(PHONE);
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  await mockApi(page, { routes: { 'POST /audits': () => [503, { error: 'daily_limit' }] } });
  await page.goto(`${base}/it/dove-serve-ai/`);
  await startAudit(page);
  const box = page.locator('[data-screen="daily_limit"]');
  await box.getByRole('heading', { level: 1, name: 'Per oggi abbiamo raggiunto il limite' }).waitFor();
  await box.getByText('Riprova domani: il testo che hai scritto resta in questa scheda finché non la chiudi.',
    { exact: false }).waitFor();
  assert.equal(await box.getByText('La tua analisi resta salvata', { exact: false }).isVisible(), false);
  assert.equal(await box.getByRole('link', { name: /Mandati il link per email/ }).count(), 0);

  await page.reload();
  await page.getByRole('heading', { level: 1, name: 'Quale processo vuoi analizzare?' }).waitFor();
  assert.match(await page.getByLabel('Descrivi il processo').inputValue(), /^Riceviamo richieste di preventivo/);
  assert.equal(await page.getByLabel('Settore').inputValue(), 'Distribuzione');
  assert.equal(await page.getByLabel("Dimensione dell'azienda").inputValue(), '10-49');
  await context.close();
});

test('daily limit with a saved audit offers the link back to it', async () => {
  const context = await browser.newContext(PHONE);
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  await mockApi(page, { routes: { 'POST /audits/a1/map': () => [503, { error: 'daily_limit' }] } });
  await page.goto(`${base}/it/dove-serve-ai/?p=acme`);
  await startAudit(page);
  for (let i = 0; i < QUESTIONS.length; i += 1) {
    await page.getByText(`Domanda ${i + 1}`, { exact: true }).waitFor();
    await page.getByRole('button', { name: 'Non lo so' }).click();
  }
  await page.getByRole('button', { name: 'Salta e crea la mappa' }).click();
  const box = page.locator('[data-screen="daily_limit"]');
  await box.getByText('Abbiamo raggiunto il limite di oggi. La tua analisi resta salvata: riprova domani. ' +
    'Mandati il link per email per ritrovarla.', { exact: true }).waitFor();
  const href = await box.getByRole('link', { name: /Mandati il link per email/ }).getAttribute('href');
  assert.ok(href.startsWith('mailto:ana%40acme.it?'), href);
  const body = decodeURIComponent(new URLSearchParams(href.split('?')[1]).get('body'));
  const link = new URL(body);
  assert.equal(link.pathname, '/it/dove-serve-ai/');
  assert.equal(link.searchParams.get('a'), 'a1');
  assert.equal(link.searchParams.get('p'), 'acme');
  await context.close();
});

test('the emailed link reopens the audit after the email check', async () => {
  const context = await browser.newContext(PHONE);
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const api = await mockApi(page);
  api.status = 'done'; api.map = api.mapData;
  await page.addInitScript(() => {  // a stale draft from earlier in the tab is dropped by the link
    if (!sessionStorage.getItem('audit.draft')) sessionStorage.setItem('audit.draft', '{"process_text":"x"}');
  });
  await page.goto(`${base}/it/dove-serve-ai/?a=a1`);
  await begin(page);  // an emailed link goes straight to the email check
  await confirmEmail(page);
  await page.locator('[data-screen="map"] ol.audit-steps > li').first().waitFor();
  const get = api.calls.filter((c) => c.key === 'GET /audits/a1');
  assert.equal(get.length, 1);
  assert.equal(get[0].auth, 'Bearer tok-1');
  assert.equal(api.calls.some((c) => c.key === 'POST /audits'), false);
  assert.equal(await page.evaluate(() => sessionStorage.getItem('audit.resume')), null);
  assert.equal(await page.evaluate(() => sessionStorage.getItem('audit.draft')), null);
  await context.close();
});

test('an emailed link to a missing audit lands on the process screen', async () => {
  const context = await browser.newContext(PHONE);
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  await mockApi(page);
  await page.goto(`${base}/it/dove-serve-ai/?a=gone`);
  await begin(page);
  await confirmEmail(page);
  await page.getByRole('heading', { level: 1, name: 'Quale processo vuoi analizzare?' }).waitFor();
  const stored = await page.evaluate(() => [sessionStorage.getItem('audit.resume'), sessionStorage.getItem('audit.id')]);
  assert.deepEqual(stored, [null, null]);
  await context.close();
});

test('resume link: no edit button, a 401 on restore keeps the link, re-verify resumes the same audit', async () => {
  const context = await browser.newContext(PHONE);
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  let gets = 0;
  const api = await mockApi(page, { routes: { 'GET /audits/a1': (body, st) => {
    gets += 1;
    if (gets === 1) return [401, { error: 'session' }];
    return [200, { status: 'done', question: null, map: st.mapData }];
  } } });
  await page.addInitScript(() => {
    if (!sessionStorage.getItem('audit.draft')) sessionStorage.setItem('audit.draft', '{"process_text":"x"}');
  });
  await page.goto(`${base}/it/dove-serve-ai/?a=a1`);
  await begin(page);
  const box = page.locator('[data-screen="email"]');
  await box.getByRole('heading', { level: 1, name: 'Conferma la tua email' }).waitFor();
  assert.equal(await box.locator('[data-action="edit-process"]').isVisible(), false);
  await confirmEmail(page);
  await box.getByText('La sessione è scaduta', { exact: false }).waitFor();
  assert.equal(await box.locator('[data-action="edit-process"]').isVisible(), false);
  assert.equal(await page.evaluate(() => sessionStorage.getItem('audit.resume')), 'a1');
  assert.equal(await page.evaluate(() => sessionStorage.getItem('audit.draft')), null);
  await confirmEmail(page);
  await page.locator('[data-screen="map"] ol.audit-steps > li').first().waitFor();
  assert.equal(gets, 2);
  assert.equal(api.calls.some((c) => c.key === 'POST /audits'), false);
  assert.equal(await page.evaluate(() => sessionStorage.getItem('audit.resume')), null);
  await context.close();
});

test('the loading screen shows between the email check and the first question', async () => {
  const context = await browser.newContext(PHONE);
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  let release;
  const gate = new Promise((r) => { release = r; });
  await mockApi(page);
  await page.route((url) => url.pathname === '/audits', async (route) => {
    await gate;
    await route.fallback();
  });
  await page.goto(`${base}/it/dove-serve-ai/`);
  await startAudit(page);
  await page.locator('[data-screen="loading"]').getByRole('heading', { level: 1, name: 'Un momento' }).waitFor();
  release();
  await page.getByText('Domanda 1', { exact: true }).waitFor();
  assert.equal(await page.locator('[data-screen="loading"]').isVisible(), false);
  await context.close();
});

test('restoring on load shows the loading screen, then the email check after a session error', async () => {
  const context = await browser.newContext(PHONE);
  await seedSession(context);
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  let release;
  const gate = new Promise((r) => { release = r; });
  await page.route('**/assets/audit/example-map.json', (route) => route.fulfill({
    status: 200, contentType: 'application/json', body: JSON.stringify(makeMap()) }));
  await page.route((url) => url.pathname === '/audits/a1', async (route) => {
    await gate;
    await route.fulfill({ status: 401, contentType: 'application/json', body: '{"error":"session"}' });
  });
  await page.goto(`${base}/it/dove-serve-ai/`);
  const loading = page.locator('[data-screen="loading"]');
  await loading.getByRole('heading', { level: 1, name: 'Un momento' }).waitFor();
  assert.equal(await page.locator('[data-screen="start"]').isVisible(), false);
  assert.equal(await page.locator('form:visible').count(), 0);
  release();
  await page.getByRole('heading', { level: 1, name: 'Conferma la tua email' }).waitFor();
  await page.locator('[data-screen="email"]').getByText('La sessione è scaduta', { exact: false }).waitFor();
  await page.locator('[data-example] ol.audit-steps > li').first().waitFor({ state: 'attached' });
  await context.close();
});

test('a number answer that is not a number shows the number hint', async () => {
  const context = await browser.newContext(PHONE);
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const api = await mockApi(page);
  await page.goto(`${base}/it/dove-serve-ai/`);
  await startAudit(page);
  await page.getByText('Domanda 1', { exact: true }).waitFor();
  await page.getByRole('button', { name: 'Non lo so' }).click();
  await page.getByText('Domanda 2', { exact: true }).waitFor();
  const num = page.getByLabel(QUESTIONS[1].text);
  await num.focus();
  await page.keyboard.type('1e');
  assert.equal(await num.evaluate((el) => el.validity.badInput), true);
  await page.getByRole('button', { name: 'Avanti' }).click();
  const error = page.locator('[data-screen="question"] [data-error]');
  assert.equal(await error.textContent(), 'Scrivi un numero. Va bene anche una stima.');
  assert.equal(api.calls.filter((c) => c.key === 'POST /audits/a1/answers').length, 1);
  await context.close();
});

test('quota and code field', async () => {
  const context = await browser.newContext(PHONE);
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const quotaApi = await mockApi(page, { routes: { 'POST /access/verify': () => [200, { token: 'tok-1', audits_left: 0 }] } });
  await page.goto(`${base}/it/dove-serve-ai/`);
  assert.equal(await page.locator('#audit-code').getAttribute('maxlength'), '12');
  await startAudit(page);
  const box = page.locator('[data-screen="quota"]');
  await box.getByText('Hai usato tutte le analisi disponibili per questa email.', { exact: false }).waitFor();
  assert.notEqual(await page.evaluate(() => sessionStorage.getItem('audit.draft')), null);
  assert.equal(/\d/.test(await box.textContent()), false);
  assert.equal(quotaApi.calls.some((c) => c.key === 'POST /audits'), false);
  await context.close();
});

test('step title with markup is shown as text', async () => {
  const context = await browser.newContext(PHONE);
  await seedSession(context);
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  let dialog = false;
  page.on('dialog', async (d) => { dialog = true; await d.dismiss(); });
  const evil = '<img src=x onerror=alert(1)>';
  const m = makeMap();
  m.steps[0].title = evil;
  m.steps[0].quote = '<b>citazione</b>';
  m.main_finding = '<script>alert(2)</script>';
  const api = await mockApi(page, { map: m });
  api.status = 'done'; api.map = m;
  await page.goto(`${base}/it/dove-serve-ai/`);
  const mapScreen = page.locator('[data-screen="map"]');
  await mapScreen.locator('ol.audit-steps > li').first().waitFor();
  assert.match(await mapScreen.locator('ol.audit-steps > li').first().textContent(), /<img src=x onerror=alert\(1\)>/);
  assert.equal(await page.locator('main img').count(), 0);
  assert.equal(await page.locator('main b').count(), 0);
  await mapScreen.getByText(m.main_finding).waitFor();
  await page.waitForTimeout(300);
  assert.equal(dialog, false);
  await context.close();
});

test('page has no horizontal scroll at 360px', async () => {
  const context = await browser.newContext({ ...PHONE, viewport: { width: 360, height: 780 } });
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  await mockApi(page);
  await page.goto(`${base}/it/dove-serve-ai/`);
  await page.getByRole('heading', { level: 1, name: "Dove serve l'AI?" }).waitFor();
  const width = () => page.evaluate(() => document.documentElement.scrollWidth);
  // Every visible element inside main stays within the viewport (body does not clip overflow).
  const wide = () => page.evaluate(() => {
    const vw = document.documentElement.clientWidth;
    return Array.from(document.querySelectorAll('main *')).filter((el) => {
      const r = el.getBoundingClientRect();
      return r.width > 0 && (r.right > vw + 0.5 || r.left < -0.5);
    }).map((el) => `${el.tagName.toLowerCase()}.${el.className}`);
  });
  const fits = async (where) => {
    assert.ok(await width() <= 360, `${where}: ${await width()}`);
    assert.deepEqual(await wide(), [], where);
  };
  await fits('start');
  await begin(page);
  await page.getByRole('heading', { level: 1, name: 'Quale processo vuoi analizzare?' }).waitFor();
  await fits('process');
  await describeProcess(page);
  await page.getByRole('heading', { level: 1, name: 'Conferma la tua email' }).waitFor();
  await fits('email');
  await confirmEmail(page);
  await page.getByText('Domanda 1', { exact: true }).waitFor();
  await fits('question');
  await page.getByLabel(QUESTIONS[0].text).fill('Email');
  await page.getByRole('button', { name: 'Avanti' }).click();
  await page.getByText('Domanda 2', { exact: true }).waitFor();
  await page.getByRole('button', { name: 'Non lo so' }).click();
  await page.getByText('Domanda 3', { exact: true }).waitFor();
  await page.getByRole('button', { name: 'Non lo so' }).click();
  await page.getByRole('button', { name: 'Salta e crea la mappa' }).click();
  await page.locator('[data-screen="map"] ol.audit-steps > li').first().waitFor();
  await fits('map');
  await context.close();
});

test('"non lo so" submits the fixed answer', async () => {
  const context = await browser.newContext(PHONE);
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const api = await mockApi(page);
  await page.goto(`${base}/it/dove-serve-ai/`);
  await startAudit(page);
  await page.getByText('Domanda 1', { exact: true }).waitFor();
  await page.getByRole('button', { name: 'Non lo so' }).click();
  await page.getByText('Domanda 2', { exact: true }).waitFor();
  const answers = api.calls.filter((c) => c.key === 'POST /audits/a1/answers').map((c) => c.body.answer);
  assert.deepEqual(answers, ['non lo so']);
  await context.close();
});

test('session survives a reload on the question screen', async () => {
  const context = await browser.newContext(PHONE);
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const api = await mockApi(page);
  await page.goto(`${base}/it/dove-serve-ai/`);
  await startAudit(page);
  await page.getByLabel(QUESTIONS[0].text).fill('Email');
  await page.getByRole('button', { name: 'Avanti' }).click();
  await page.getByText('Domanda 2', { exact: true }).waitFor();

  await page.reload();
  const stored = await page.evaluate(() => [sessionStorage.getItem('audit.token'), sessionStorage.getItem('audit.id')]);
  assert.deepEqual(stored, ['tok-1', 'a1']);
  await page.getByLabel(QUESTIONS[1].text).waitFor();
  await page.getByText('Domanda 2', { exact: true }).waitFor();
  const restore = api.calls.filter((c) => c.key === 'GET /audits/a1');
  assert.ok(restore.length >= 1);
  assert.equal(restore.at(-1).auth, 'Bearer tok-1');
  await context.close();
});

test('building conflict polls until the map is ready', async () => {
  const context = await browser.newContext(PHONE);
  await seedSession(context);
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  let polls = 0;
  const api = await mockApi(page, { routes: {
    'POST /audits/a1/map': () => [409, { error: 'building' }],
    'GET /audits/a1': (b, s) => {
      polls += 1;
      if (polls < 3) return [200, { status: polls === 1 ? 'interview' : 'building', question: null, map: null }];
      return [200, { status: 'done', question: null, map: s.mapData }];
    },
  } });
  await page.clock.install();
  await page.goto(`${base}/it/dove-serve-ai/`);
  await page.getByRole('button', { name: 'Salta e crea la mappa' }).click();
  await page.getByRole('heading', { level: 1, name: 'Stiamo costruendo la mappa' }).waitFor();
  await page.clock.runFor(3100);
  await page.locator('[data-screen="map"] ol.audit-steps > li').first().waitFor();
  assert.ok(api.calls.filter((c) => c.key === 'GET /audits/a1').length >= 3);
  await context.close();
});

test('english page uses english strings', async () => {
  const context = await browser.newContext(PHONE);
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  await mockApi(page);
  await page.goto(`${base}/en/where-ai-helps/`);
  await page.getByRole('heading', { level: 1, name: 'Where does AI help?' }).waitFor();
  await page.getByRole('button', { name: 'Get started', exact: true }).click();
  await page.getByRole('heading', { level: 1, name: 'Which process do you want to look at?' }).waitFor();
  await page.getByLabel('Describe the process').fill('Quote requests come in by email and we copy them by hand.');
  await page.getByLabel('Sector').fill('Distribution');
  await page.getByLabel('Company size').selectOption('10-49');
  await page.getByRole('button', { name: 'Continue', exact: true }).click();
  await page.getByRole('heading', { level: 1, name: 'Confirm your email' }).waitFor();
  await page.getByLabel('Your work email').waitFor();
  assert.equal(await page.evaluate(() => document.documentElement.lang), 'en');
  await context.close();
});

const DESKTOP = { viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1 };
const legendLabels = (loc) => loc.locator('.audit-legend li').allTextContents();

test('example map canvas is present on the start page and the today/after switch changes the visible role labels', async () => {
  assert.ok(fs.existsSync(SITE_THREE), `three.js not found at ${SITE_THREE}`);
  const context = await browser.newContext(DESKTOP);
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const errors = [];
  page.on('pageerror', (e) => errors.push(String(e)));
  await mockApi(page);
  await page.goto(`${base}/it/dove-serve-ai/`);
  // the start page is short: room below lets the scene scroll high enough for a panel under the row
  await page.addStyleTag({ content: 'main{padding-bottom:600px!important}' });
  const example = page.locator('[data-example-scene]');
  await example.locator('canvas').waitFor();
  assert.equal(await example.getAttribute('data-view'), '3d');
  assert.equal(await example.locator('canvas').getAttribute('aria-hidden'), 'true');
  assert.equal(await page.locator('[data-example-list] ol.audit-steps > li').count(), 6);

  const today = example.getByRole('button', { name: 'Oggi', exact: true });
  const after = example.getByRole('button', { name: "Con l'AI", exact: true });
  assert.equal(await after.getAttribute('aria-pressed'), 'true');
  assert.deepEqual(await legendLabels(example), ['Regole software', 'AI', 'Persona', "Con aiuto dell'AI"]);
  // step 4 is a person with material prepared by AI: its number carries the AI mark, in "after" only
  const marked = () => example.locator('.audit-scene-badge').evaluateAll((bs) => bs.map((b) => b.classList.contains('has-ai')));
  assert.deepEqual(await marked(), [false, false, false, true, false, false]);
  await today.click();
  assert.deepEqual(await marked(), [false, false, false, false, false, false]);
  assert.equal(await today.getAttribute('aria-pressed'), 'true');
  assert.equal(await after.getAttribute('aria-pressed'), 'false');
  assert.deepEqual(await legendLabels(example), ['Persona']);
  assert.match(await example.locator('.audit-scene-caption').textContent(), /^Oggi /);

  // keyboard: one button per step opens the panel anchored to the node; Escape closes it
  const panel = example.locator('.audit-scene-panel');
  const key = example.getByRole('button', { name: /^Passaggio 1:/ });
  await key.focus();
  await page.keyboard.press('Enter');
  await panel.waitFor();
  assert.equal(await panel.locator('.audit-scene-panel-role').textContent(), 'Persona');
  await after.click();
  await panel.waitFor({ state: 'hidden' });  // a tap elsewhere closes it
  await key.focus();
  await page.keyboard.press('Enter');
  await panel.waitFor();
  assert.equal(await panel.locator('.audit-scene-panel-title').textContent(), 'Leggere la richiesta e copiare i dati');
  assert.equal(await panel.locator('.audit-scene-panel-role').textContent(), 'AI');
  assert.equal(await panel.locator('.audit-scene-panel-role').getAttribute('data-role'), 'ai');
  assert.equal(await panel.locator('.audit-scene-panel-help').textContent(),
    'Le regole software verificano il risultato · Revisione umana dei casi incerti');
  assert.equal(await key.getAttribute('aria-controls'), await panel.getAttribute('id'));
  // one row: the panel sits under the row (below the step numbers), inside the screen, not over its node
  const badges = example.locator('.audit-scene-badge');
  const p = await panel.boundingBox();
  const b0 = await badges.nth(0).boundingBox();
  const b1 = await badges.nth(1).boundingBox();
  const unit = Math.abs(b1.x - b0.x) / 2.6;
  const node0 = { x: b0.x + b0.width / 2, y: b0.y - 0.95 * unit };
  const inside = (pt, r) => pt.x >= r.x && pt.x <= r.x + r.width && pt.y >= r.y && pt.y <= r.y + r.height;
  assert.ok(!inside(node0, p), 'the panel does not cover its node');
  for (let i = 0; i < 6; i++) {
    const b = await badges.nth(i).boundingBox();
    assert.ok(p.y >= b.y + b.height - 0.5, `panel under step number ${i + 1}`);
  }
  assert.ok(p.x >= 0 && p.x + p.width <= DESKTOP.viewport.width, 'panel inside the screen');
  await page.keyboard.press('Escape');
  await panel.waitFor({ state: 'hidden' });

  // a click on a node opens the same panel. Each number badge sits 0.95 units under its node and
  // neighbouring nodes are 2.6 units apart, which gives the node's screen position.
  const b3 = await badges.nth(3).boundingBox();
  await page.mouse.click(b3.x + b3.width / 2, b3.y - 0.95 * unit);
  await panel.waitFor();
  assert.equal(await panel.getAttribute('data-step'), 's4');
  await page.mouse.click(5, 5);
  await panel.waitFor({ state: 'hidden' });

  // the visitor's map gets its own scene; leaving the start screen removes the example one
  await mockApi(page, { routes: {
    'GET /audits/a1': (body, st) => [200, { status: 'done', question: null, map: st.mapData }],
  } });
  await page.evaluate(() => {
    sessionStorage.setItem('audit.token', 'tok-1');
    sessionStorage.setItem('audit.id', 'a1');
  });
  await page.reload();
  const mapScene = page.locator('[data-screen="map"] [data-scene]');
  await mapScene.locator('canvas').waitFor();
  assert.equal(await page.locator('[data-example-scene] canvas').count(), 0);
  assert.deepEqual(await legendLabels(mapScene), ['Regole software', 'AI', 'Persona', 'Da confermare insieme', "Con aiuto dell'AI"]);
  assert.deepEqual(errors, []);
  await context.close();
});

test('with reduced motion the canvas is absent and the list is present', async () => {
  const context = await browser.newContext({ ...PHONE, reducedMotion: 'reduce' });
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const threeRequests = [];
  page.on('request', (r) => { if (/three\.min\.js|\/scene\.js/.test(r.url())) threeRequests.push(r.url()); });
  await mockApi(page);
  await page.goto(`${base}/it/dove-serve-ai/`);
  const example = page.locator('[data-example-scene]');
  await example.locator('svg.audit-map-svg').waitFor();
  assert.equal(await page.locator('canvas').count(), 0);
  assert.equal(await example.getAttribute('data-view'), 'svg');
  assert.equal(await page.locator('[data-example-list] ol.audit-steps > li').count(), 6);
  const roles = () => example.locator('svg g[data-step]').evaluateAll((gs) => gs.map((g) => g.getAttribute('data-role')));
  assert.deepEqual(await roles(), ['ai', 'rules', 'rules', 'person', 'rules', 'rules']);
  assert.equal(await example.locator('svg polygon').count(), 2);  // the AI step and the AI mark on step 4
  assert.equal(await example.locator('svg g[data-step="s4"] polygon[data-ai-help]').count(), 1);
  await example.getByRole('button', { name: 'Oggi', exact: true }).click();
  assert.deepEqual(await roles(), ['person', 'person', 'person', 'person', 'person', 'person']);
  assert.equal(await example.locator('svg polygon').count(), 0);
  assert.deepEqual(await legendLabels(example), ['Persona']);
  assert.deepEqual(threeRequests, [], 'three.js and the scene module are not loaded with reduced motion');
  await context.close();
});

test('too many audits from one network shows its own screen and keeps the draft', async () => {
  const context = await browser.newContext(PHONE);
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  await mockApi(page, { routes: { 'POST /audits': () => [429, { error: 'too_many_audits' }] } });
  await page.goto(`${base}/it/dove-serve-ai/`);
  await startAudit(page);
  const box = page.locator('[data-screen="too_many_audits"]');
  await box.getByRole('heading', { level: 1, name: 'Troppe analisi avviate oggi' }).waitFor();
  await box.getByText('Riprova domani', { exact: false }).waitFor();
  await page.reload();
  await page.getByRole('heading', { level: 1, name: 'Quale processo vuoi analizzare?' }).waitFor();
  assert.match(await page.getByLabel('Descrivi il processo').inputValue(), /^Riceviamo richieste di preventivo/);
  await context.close();
});

test('too many report requests show a short message in the report form', async () => {
  const context = await browser.newContext(PHONE);
  await seedSession(context);
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const api = await mockApi(page, { routes: { 'POST /audits/a1/report': () => [429, { error: 'too_many_reports' }] } });
  api.status = 'done'; api.map = api.mapData;
  await page.goto(`${base}/it/dove-serve-ai/`);
  const f = page.locator('[data-form="report"]');
  await page.locator('[data-screen="map"] ol.audit-steps > li').first().waitFor();
  await f.getByLabel('Nome').fill('Ana');
  await f.getByLabel('Azienda').fill('Acme Srl');
  await f.getByLabel(/Acconsento/).check();
  await f.getByRole('button', { name: 'Mandami il rapporto' }).click();
  const error = f.locator('[data-error]');
  await error.getByText('Il rapporto ti è già stato mandato più volte', { exact: false }).waitFor();
  assert.equal(await page.locator('[data-screen="map"]').isVisible(), true);
  await context.close();
});

test('insufficient map offers an example and builds the map again', async () => {
  const context = await browser.newContext(PHONE);
  await seedSession(context);
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  let mapCalls = 0;
  const api = await mockApi(page, { routes: { 'POST /audits/a1/map': (body, st) => {
    mapCalls += 1;
    if (mapCalls === 1) return [422, { error: 'insufficient' }];
    st.status = 'done'; st.map = st.mapData; return [200, st.mapData];
  } } });
  api.qIndex = QUESTIONS.length;  // interview finished: the page resumes on the example screen
  await page.goto(`${base}/it/dove-serve-ai/`);
  await page.getByRole('button', { name: 'Salta e crea la mappa' }).click();
  const box = page.locator('[data-screen="insufficient"]');
  await box.getByRole('heading', { level: 1, name: 'Servono più dettagli' }).waitFor();
  assert.equal(await box.getByRole('button', { name: 'Ricomincia' }).isVisible(), true);
  await box.getByRole('button', { name: 'Aggiungi un esempio e riprova' }).click();
  await page.getByRole('heading', { level: 1, name: 'Aggiungi un esempio' }).waitFor();
  await page.getByLabel('Testo di esempio').fill('Buongiorno, vorrei un preventivo per 20 sedie.');
  await page.getByRole('button', { name: 'Aggiungi e crea la mappa' }).click();
  await page.locator('[data-screen="map"] ol.audit-steps > li').first().waitFor();
  const example = api.calls.find((c) => c.key === 'POST /audits/a1/example');
  assert.deepEqual(example.body, { example_text: 'Buongiorno, vorrei un preventivo per 20 sedie.' });
  assert.equal(mapCalls, 2);
  await context.close();
});

test('a valid session skips the email check and starts the audit from the process screen', async () => {
  const context = await browser.newContext(PHONE);
  await context.addInitScript(() => {
    sessionStorage.setItem('audit.token', 'tok-1');
    sessionStorage.setItem('audit.email', 'ana@acme.it');
  });
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const api = await mockApi(page);
  await page.goto(`${base}/it/dove-serve-ai/`);
  await describeProcess(page);
  await page.getByText('Domanda 1', { exact: true }).waitFor();
  assert.equal(api.calls.some((c) => c.key.startsWith('POST /access/')), false);
  assert.equal(api.calls.find((c) => c.key === 'POST /audits').auth, 'Bearer tok-1');
  assert.equal(await page.evaluate(() => sessionStorage.getItem('audit.draft')), null);
  await context.close();
});

test('a session error at audit creation goes back to the email check with the draft kept', async () => {
  const context = await browser.newContext(PHONE);
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  let creates = 0;
  const api = await mockApi(page, { routes: { 'POST /audits': (body, st) => {
    creates += 1;
    if (creates === 1) return [401, { error: 'session' }];
    return [200, { audit_id: 'a1', question: st.questions[0] }];
  } } });
  await page.goto(`${base}/it/dove-serve-ai/`);
  await startAudit(page);
  const box = page.locator('[data-screen="email"]');
  await box.getByText('La sessione è scaduta', { exact: false }).waitFor();
  assert.equal(await box.isVisible(), true);
  assert.equal(await page.evaluate(() => sessionStorage.getItem('audit.token')), null);
  const draft = JSON.parse(await page.evaluate(() => sessionStorage.getItem('audit.draft')));
  assert.match(draft.process_text, /^Riceviamo richieste di preventivo/);
  assert.equal(await page.getByLabel('La tua email di lavoro').inputValue(), 'ana@acme.it');

  await page.getByRole('button', { name: 'Mandami il codice' }).click();
  await page.getByLabel('Codice di 6 cifre').fill('123456');
  await page.getByRole('button', { name: 'Conferma il codice' }).click();
  await page.getByText('Domanda 1', { exact: true }).waitFor();
  const created = api.calls.filter((c) => c.key === 'POST /audits');
  assert.equal(created.length, 2);
  assert.deepEqual(created[1].body, created[0].body);
  await context.close();
});

test('"Ricomincia" after an insufficient map goes to the process screen and keeps the session', async () => {
  const context = await browser.newContext(PHONE);
  await seedSession(context);
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const api = await mockApi(page, { routes: { 'POST /audits/a1/map': () => [422, { error: 'insufficient' }] } });
  api.qIndex = QUESTIONS.length;
  await page.goto(`${base}/it/dove-serve-ai/`);
  await page.getByRole('button', { name: 'Salta e crea la mappa' }).click();
  await page.locator('[data-screen="insufficient"]').getByRole('button', { name: 'Ricomincia' }).click();
  await page.getByRole('heading', { level: 1, name: 'Quale processo vuoi analizzare?' }).waitFor();
  assert.equal(await page.getByLabel('Descrivi il processo').inputValue(), '');
  assert.equal(await page.evaluate(() => sessionStorage.getItem('audit.token')), 'tok-1');
  await context.close();
});

// --- a map with no AI step, the systems to connect, "something else" in a choice -----------------

function noAiMap() {
  const m = makeMap();
  m.steps = [
    { ...m.steps[1], id: 's1', title: 'Cercare il cliente' },
    { ...m.steps[1], id: 's2', title: 'Calcolare il prezzo', some_cases: true },
    { ...m.steps[3], id: 's3' },
  ];
  m.build = { points: 6, size: 'small', buy_step_ids: [], build_step_ids: ['s1', 's2'],
    systems: [{ name: 'Danea', connection: 'documented' }, { name: 'gestionale', connection: 'unknown' },
      { name: 'Vecchio <b>', connection: 'files' }] };
  return m;
}

async function openMap(page, map) {
  await mockApi(page, { map, routes: {
    'GET /audits/a1': (body, st) => [200, { status: 'done', question: null, map: st.mapData }],
  } });
  await page.goto(`${base}/it/dove-serve-ai/`);
  await page.evaluate(() => {
    sessionStorage.setItem('audit.token', 'tok-1');
    sessionStorage.setItem('audit.id', 'a1');
  });
  await page.reload();
  const scene = page.locator('[data-screen="map"] [data-scene]');
  await scene.locator('svg.audit-map-svg').waitFor();
  return scene;
}

test('a map with no AI step says "after the work", explains it, and lists the systems to connect', async () => {
  const context = await browser.newContext({ ...PHONE, reducedMotion: 'reduce' });
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const scene = await openMap(page, noAiMap());
  const screen = page.locator('[data-screen="map"]');
  assert.equal(await scene.getByRole('button', { name: "Con l'AI", exact: true }).count(), 0);
  const after = scene.getByRole('button', { name: "Dopo l'intervento", exact: true });
  assert.equal(await after.getAttribute('aria-pressed'), 'true');
  assert.match(await scene.locator('.audit-scene-caption').textContent(), /^Dopo l'intervento ogni passaggio va a regole software o a una persona/);
  assert.deepEqual(await legendLabels(scene), ['Regole software', 'Da confermare insieme']);
  assert.match(await screen.locator('.audit-no-ai').textContent(), /^Nei passaggi valutati qui non serve l'AI/);
  const text = await screen.textContent();
  assert.equal(text.includes("Con l'AI"), false, 'nothing on the result says "Con l\'AI"');
  assert.ok(text.includes("Dopo l'intervento se ne occupa"));
  assert.equal(await screen.locator('li[data-step="s2"]').getByText('Solo in alcuni casi').count(), 1);
  assert.equal(await screen.locator('li[data-step="s1"]').getByText('Solo in alcuni casi').count(), 0);
  assert.ok(text.includes("Dopo l'intervento: "));
  assert.equal(text.includes('{after}'), false);
  assert.deepEqual(await screen.locator('.audit-systems li').allTextContents(), [
    'Danea: risulta disponibile un collegamento per programmi esterni, da confermare sulla tua versione.',
    'gestionale: come collegarsi si verifica insieme.',
    'Vecchio <b>: di solito scambia i dati tramite file da importare ed esportare, da confermare sulla tua versione.',
  ]);
  await page.screenshot({ path: '/tmp/audit-no-ai-phone.png', fullPage: true });
  await context.close();
});

test('a map with AI keeps "Con l\'AI" and a stored map without a systems list shows no list', async () => {
  const context = await browser.newContext({ ...PHONE, reducedMotion: 'reduce' });
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const scene = await openMap(page, makeMap());
  const screen = page.locator('[data-screen="map"]');
  assert.equal(await scene.getByRole('button', { name: "Con l'AI", exact: true }).getAttribute('aria-pressed'), 'true');
  assert.equal(await screen.locator('.audit-no-ai').count(), 0);
  assert.equal(await screen.locator('.audit-systems').count(), 0);
  assert.ok((await screen.textContent()).includes("Con l'AI: "));
  await context.close();
});

test('a choice question has "Altro" with a field, and sends what the visitor wrote', async () => {
  const context = await browser.newContext(PHONE);
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const api = await mockApi(page, { questions: [QUESTIONS[2], QUESTIONS[0]] });
  await page.goto(`${base}/it/dove-serve-ai/`);
  await startAudit(page);
  await page.getByText('Domanda 1', { exact: true }).waitFor();
  const field = page.getByLabel('Scrivi la tua risposta');
  assert.equal(await field.isVisible(), false);
  assert.equal(await page.getByRole('radio').count(), 4);
  await page.getByLabel('Altro', { exact: true }).check();
  await field.waitFor();
  await page.getByRole('button', { name: 'Avanti' }).click();   // chosen but empty: asks for an answer
  await page.getByText('Scrivi una risposta, oppure scegli «Non lo so».').waitFor();
  assert.equal(api.calls.filter((c) => c.key === 'POST /audits/a1/answers').length, 0);
  await field.fill('  Cercare il cliente nel gestionale ');
  await page.screenshot({ path: '/tmp/audit-choice-other-phone.png', fullPage: true });
  await page.getByRole('button', { name: 'Avanti' }).click();
  await page.getByText('Domanda 2', { exact: true }).waitFor();
  const answers = api.calls.filter((c) => c.key === 'POST /audits/a1/answers').map((c) => c.body.answer);
  assert.deepEqual(answers, ['Cercare il cliente nel gestionale']);
  await context.close();
});

test('the result screen has a way back to a new analysis', async () => {
  const context = await browser.newContext({ ...PHONE, reducedMotion: 'reduce' });
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  await openMap(page, makeMap());
  await page.locator('[data-screen="map"]').getByRole('button', { name: 'Analizza un altro processo' }).click();
  await page.getByRole('heading', { level: 1, name: 'Quale processo vuoi analizzare?' }).waitFor();
  assert.equal(await page.evaluate(() => sessionStorage.getItem('audit.id')), null);
  assert.equal(await page.evaluate(() => sessionStorage.getItem('audit.token')), 'tok-1');  // the session is kept
  assert.equal(await page.getByLabel('Descrivi il processo').inputValue(), '');
  await context.close();
});
