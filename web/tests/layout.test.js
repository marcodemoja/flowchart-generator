// Unit tests for the pure scene description (web/assets/audit/layout.js). Run: node --test web/tests/*.js
'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const LAYOUT = path.resolve(__dirname, '../assets/audit/layout.js');
const EXAMPLE = path.resolve(__dirname, '../assets/audit/example-map.json');
const load = () => import(LAYOUT);

function role(main, check = 'none', rule = 3, also = 'none') {
  return { rule, main, also, check, remaining_share: main === 'person' ? 1 : 0.25 };
}

function step(id, r, extra = {}) {
  return {
    id, title: 'Passaggio ' + id, quote: 'q', weight: 1, applies_to_share: 1, judgement: null,
    role: r, reason: 'motivo', to_verify: r === null, ...extra,
  };
}

function makeMap(steps, numbers = { volume_per_week: 30, minutes_per_case: 35, cases_per_month: 129.9,
  hours_today: 75.8, hours_after_expected: 20, hours_after_cautious: 30, person_cases_share: 0.4 }) {
  return { audit_id: 'a1', lang: 'it', main_finding: 'x', steps, numbers,
    build: { points: 1, size: 'small', buy_step_ids: [], build_step_ids: [] }, missing: [], partner: null };
}

const MIXED = makeMap([
  step('s1', role('rules')),
  step('s2', role('ai', 'person_uncertain', 4, 'rules_check')),
  step('s3', role('person', 'none', 1, 'ai_prepares')),
  step('s4', null),
]);

function nSteps(n) {
  return makeMap(Array.from({ length: n }, (_, i) => step('s' + (i + 1), role('rules'))));
}

function dist(a, b) {
  return Math.hypot(a.x - b.x, a.y - b.y, a.z - b.z);
}

function assertNoOverlap(nodes) {
  for (let i = 0; i < nodes.length; i++) {
    for (let j = i + 1; j < nodes.length; j++) {
      assert.ok(dist(nodes[i], nodes[j]) >= 1.5, `nodes ${i} and ${j} are too close`);
    }
  }
}

test('today mode is all spheres with no branches', async () => {
  const { describeScene } = await load();
  const d = describeScene(MIXED, 'today');
  assert.equal(d.nodes.length, 4);
  assert.deepEqual(d.nodes.map((n) => n.shape), ['sphere', 'sphere', 'sphere', 'sphere']);
  assert.deepEqual(d.branches, []);
  assert.equal(d.personShare, 1);
});

test('after mode maps roles to shapes', async () => {
  const { describeScene } = await load();
  const d = describeScene(MIXED, 'after');
  assert.deepEqual(d.nodes.map((n) => n.shape).slice(0, 3), ['cube', 'octahedron', 'sphere']);
  assert.deepEqual(d.nodes.map((n) => n.id), ['s1', 's2', 's3', 's4']);
  assert.deepEqual(d.nodes.map((n) => n.label), MIXED.steps.map((s) => s.title));
  assert.equal(d.personShare, 0.4);
});

test('to_verify becomes ghost', async () => {
  const { describeScene } = await load();
  assert.equal(describeScene(MIXED, 'after').nodes[3].shape, 'ghost');
  assert.equal(describeScene(MIXED, 'today').nodes[3].shape, 'sphere');
});

test('branch share follows the check and applies_to_share', async () => {
  const { describeScene } = await load();
  const m = makeMap([
    step('a', role('ai', 'person_sample', 6)),
    step('b', role('ai', 'person_uncertain', 4), { applies_to_share: 0.5 }),
    step('c', role('rules', 'person_all', 5)),
    step('d', role('rules', 'none')),
    step('e', role('person', 'none', 1)),
    step('f', null),
  ]);
  const d = describeScene(m, 'after');
  assert.equal(d.branches.length, 3);
  const by = Object.fromEntries(d.branches.map((b) => [b.fromId, b.share]));
  assert.ok(Math.abs(by.a - 0.05) < 1e-9);
  assert.ok(Math.abs(by.b - 0.125) < 1e-9);
  assert.ok(Math.abs(by.c - 1.0) < 1e-9);
  d.branches.forEach((b) => assert.ok(b.share >= 0 && b.share <= 1));
});

test('item count is clamped to 4..24 and is 8 without numbers', async () => {
  const { describeScene } = await load();
  const withCases = (c) => makeMap(MIXED.steps, { ...MIXED.numbers, cases_per_month: c });
  assert.equal(describeScene(withCases(129.9), 'after').itemCount, 13);
  assert.equal(describeScene(withCases(5), 'after').itemCount, 4);
  assert.equal(describeScene(withCases(10000), 'today').itemCount, 24);
  const none = describeScene(makeMap(MIXED.steps, null), 'after');
  assert.equal(none.itemCount, 8);
  assert.equal(none.personShare, 1);
});

test('same count and same hint give the same positions', async () => {
  const { describeScene } = await load();
  const pos = (d) => d.nodes.map((n) => [n.x, n.y, n.z]);
  const a = describeScene(MIXED, 'after');
  const b = describeScene(nSteps(4), 'today');
  assert.deepEqual(pos(a), pos(b));
  assert.deepEqual(describeScene(MIXED, 'today').path, a.path);
  assert.notDeepEqual(pos(describeScene(nSteps(5), 'after')).slice(0, 4), pos(a));
  const na = describeScene(MIXED, 'after', { narrow: true });
  assert.deepEqual(pos(na), pos(describeScene(nSteps(4), 'today', { narrow: true })));
  assert.deepEqual(describeScene(MIXED, 'today', { narrow: true }).path, na.path);
  assert.notDeepEqual(pos(na), pos(a), 'the narrow hint changes the layout of 4 steps');
  assert.deepEqual(pos(describeScene(nSteps(9), 'after', { narrow: true })), pos(describeScene(nSteps(9), 'after')));
});

const rowCount = (nodes) => new Set(nodes.map((node) => Math.round(node.y / 2))).size;

test('twelve steps fit two rows and no two nodes overlap', async () => {
  const { describeScene } = await load();
  for (let n = 1; n <= 12; n++) {
    const d = describeScene(nSteps(n), 'after');
    assert.equal(d.nodes.length, n);
    assertNoOverlap(d.nodes);
    assert.ok(rowCount(d.nodes) <= (n > 6 ? 2 : 1), `${n} steps use ${rowCount(d.nodes)} rows`);
  }
  const twelve = describeScene(nSteps(12), 'after').nodes;
  const top = twelve.filter((node) => node.y > 0).length;
  assert.equal(top, 6);
  assert.ok(describeScene(nSteps(6), 'after').nodes.every((node, i, all) => i === 0 || node.x > all[i - 1].x));
});

test('narrow wraps 4 to 6 steps at 3 per row, never more than two rows, and no two nodes overlap', async () => {
  const { describeScene } = await load();
  for (let n = 1; n <= 12; n++) {
    const d = describeScene(nSteps(n), 'after', { narrow: true });
    assert.equal(d.nodes.length, n);
    assertNoOverlap(d.nodes);
    assert.equal(rowCount(d.nodes), n > 3 ? 2 : 1, `${n} steps, narrow`);
    const perRow = n <= 3 ? n : n <= 6 ? 3 : Math.ceil(n / 2);
    assert.equal(d.nodes.filter((node) => node.y > 0 || rowCount(d.nodes) === 1).length, perRow, `${n} steps, top row`);
  }
});

test('the path passes through every node in order', async () => {
  const { describeScene } = await load();
  const d = describeScene(nSteps(9), 'after');
  let from = 0;
  d.nodes.forEach((node) => {
    const at = d.path.findIndex((p, i) => i >= from && dist(p, node) < 1e-9);
    assert.ok(at >= from, `node ${node.id} is not on the path after index ${from}`);
    from = at + 1;
  });
});

test('example-map.json passes the same assertions and has 6 steps', async () => {
  const { describeScene } = await load();
  const json = JSON.parse(fs.readFileSync(EXAMPLE, 'utf8'));
  for (const m of [json, json.en]) {
    assert.ok(m && Array.isArray(m.steps), 'map shape');
    assert.equal(m.steps.length, 6);
    const today = describeScene(m, 'today');
    assert.ok(today.nodes.every((n) => n.shape === 'sphere'));
    assert.deepEqual(today.branches, []);
    const after = describeScene(m, 'after');
    assert.deepEqual(after.nodes.map((n) => n.shape), ['octahedron', 'cube', 'cube', 'sphere', 'cube', 'cube']);
    assert.deepEqual(after.branches, [{ fromId: 's1', share: 0.25 }]);
    assert.equal(after.itemCount, 13);
    assert.equal(after.personShare, m.numbers.person_cases_share);
    assertNoOverlap(after.nodes);
    assertNoOverlap(describeScene(m, 'after', { narrow: true }).nodes);
  }
  assert.equal(json.lang, 'it');
  assert.equal(json.en.lang, 'en');
  assert.deepEqual(json.en.numbers, json.numbers);
  assert.deepEqual(json.en.steps.map((s) => s.role), json.steps.map((s) => s.role));
});
