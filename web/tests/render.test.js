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
