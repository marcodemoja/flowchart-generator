// Unit tests for the pure parts of web/assets/audit/render.js. Run: node --test web/tests/*.js
'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function load(lang) {
  const ctx = { window: {} };
  vm.createContext(ctx);
  for (const f of [`strings.${lang}.js`, 'render.js']) {
    vm.runInContext(fs.readFileSync(path.resolve(__dirname, '../assets/audit', f), 'utf8'), ctx);
  }
  return { R: ctx.window.AuditRender, S: ctx.window.AUDIT_STRINGS };
}

const N = (today, expected, cautious) => ({ hours_today: today, hours_after_expected: expected,
  hours_after_cautious: cautious });

test('hours below one say less than one hour, never 0', () => {
  const { R, S } = load('it');
  assert.deepEqual([...R.hourLines(N(0.36, 0.1, 0.2), S)],
    ['Ore al mese oggi: meno di 1 ora', "Con l'AI: meno di 1 ora al mese"]);
  assert.deepEqual([...R.hourLines(N(10.2, 0.4, 2.6), S)],
    ['Ore al mese oggi: 10', "Con l'AI: fino a 3 ore al mese"]);
  assert.deepEqual([...R.hourLines(N(75.8, 20.5, 30.2), S)],
    ['Ore al mese oggi: 76', "Con l'AI: tra 20 e 30 ore al mese"]);
  const en = load('en');
  assert.deepEqual([...en.R.hourLines(N(0.36, 0.1, 0.2), en.S)],
    ['Hours per month today: less than 1 hour', 'With AI: less than 1 hour per month']);
  assert.equal([...en.R.hourLines(N(10.2, 0.4, 2.6), en.S)][1], 'With AI: up to 3 hours per month');
});

test('hours: singular for 1, single value when low and high round the same', () => {
  const { R, S } = load('it');
  assert.deepEqual([...R.hourLines(N(1.2, 2.6, 3.4), S)],
    ['Ore al mese oggi: 1 ora', "Con l'AI: circa 3 ore al mese"]);
  assert.equal([...R.hourLines(N(10.2, 0.4, 1.2), S)][1], "Con l'AI: fino a 1 ora al mese");
  assert.equal([...R.hourLines(N(10.2, 1.0, 2.6), S)][1], "Con l'AI: tra 1 e 3 ore al mese");
  const en = load('en');
  assert.deepEqual([...en.R.hourLines(N(1.2, 2.6, 3.4), en.S)],
    ['Hours per month today: 1 hour', 'With AI: about 3 hours per month']);
  assert.equal([...en.R.hourLines(N(10.2, 0.4, 1.2), en.S)][1], 'With AI: up to 1 hour per month');
  assert.equal([...en.R.hourLines(N(10.2, 1.1, 1.3), en.S)][1], 'With AI: about 1 hour per month');
});

const role = (main, also = 'none', check = 'none') => ({ rule: 3, main, also, check, remaining_share: 0 });
const st = (r, to_verify = false) => ({ id: 's', title: 't', role: r, to_verify });

test('usesAI: AI leading or helping counts; rules, people alone and steps to verify do not', () => {
  const { R } = load('it');
  assert.equal(R.usesAI({ steps: [st(role('rules')), st(role('person'))] }), false);
  assert.equal(R.usesAI({ steps: [st(role('rules')), st(null, true)] }), false);
  assert.equal(R.usesAI({ steps: [st(role('ai', 'rules_check'))] }), true);
  assert.equal(R.usesAI({ steps: [st(role('rules', 'ai_exceptions'))] }), true);
  assert.equal(R.usesAI({ steps: [st(role('person', 'ai_prepares'))] }), true);
  assert.equal(R.usesAI({}), false);
});

test('hasAiHelp: only where AI helps without leading', () => {
  const { R } = load('it');
  assert.equal(R.hasAiHelp(st(role('rules', 'ai_exceptions'))), true);
  assert.equal(R.hasAiHelp(st(role('person', 'ai_draft'))), true);
  assert.equal(R.hasAiHelp(st(role('ai', 'rules_check'))), false);
  assert.equal(R.hasAiHelp(st(role('rules'))), false);
  assert.equal(R.hasAiHelp(st(null, true)), false);
});

test('hours after: "with AI" by default, "after the work" for a map with no AI', () => {
  for (const [lang, withAi, noAi] of [['it', "Con l'AI: ", "Dopo l'intervento: "], ['en', 'With AI: ', 'After the work: ']]) {
    const { R, S } = load(lang);
    for (const n of [N(40, 12, 20), N(40, 0.2, 0.6), N(40, 0.4, 3), N(40, 5.1, 5.3), N(40, 0.6, 1.2), N(40, 1.1, 1.3)]) {
      assert.ok(R.hourLines(n, S)[1].startsWith(withAi), R.hourLines(n, S)[1]);
      assert.ok(R.hourLines(n, S, true)[1].startsWith(withAi));
      assert.ok(R.hourLines(n, S, false)[1].startsWith(noAi), R.hourLines(n, S, false)[1]);
      assert.equal(R.hourLines(n, S, false)[1].includes('{'), false);
    }
  }
});

test('strings: "only in some cases" exists in both languages', () => {
  assert.equal(load('it').S.some_cases, 'Solo in alcuni casi');
  assert.equal(load('en').S.some_cases, 'Only in some cases');
  assert.equal(load('it').S.col_cases, 'Casi');
});
