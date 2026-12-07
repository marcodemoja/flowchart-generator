// The 3D map as plain data: node shapes and positions, the path, the branches to a person, the moving
// items. Pure: no THREE, no DOM. Positions depend only on the number of steps and on `narrow` (a scene
// narrower than NARROW_PX, e.g. a phone): narrow wraps 4-6 steps at 3 per row; 7 or more steps always
// use two rows of ceil(n/2).

export const SPACING = 2.6;      // between neighbouring nodes in a row
export const ROW_GAP = 4.2;      // between the two rows
export const MAX_PER_ROW = 6;   // wide: up to 6 steps on one row
export const NARROW_PER_ROW = 3; // narrow: 4-6 steps wrap at 3 per row
export const NARROW_PX = 560;    // a scene narrower than this uses the narrow layout
const WAVE = 0.35;               // height of the S-curve inside a row
const DEPTH = 0.5;               // the row bows towards the camera
const SAMPLES = 6;               // path points per gap between two nodes
const LEAD = 0.9;                // inlet and outlet, in spacings

const SHAPES = { rules: 'cube', ai: 'octahedron', person: 'sphere' };
const CHECK_SHARE = { person_sample: 0.05, person_uncertain: 0.25, person_all: 1.0 };

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

// Point on the curve of row `r` at column position `c` (0 .. perRow-1, may run past both ends).
function rowPoint(r, c, perRow, rows) {
  const span = Math.max(1, perRow - 1);
  const t = c / span;
  const dir = r % 2 === 0 ? 1 : -1;  // the second row runs back, right to left
  const x = dir * (c - (perRow - 1) / 2) * SPACING;
  const y = (rows === 1 ? 0 : (rows - 1) / 2 * ROW_GAP - r * ROW_GAP) + dir * WAVE * Math.sin(2 * Math.PI * t);
  const z = perRow > 1 ? DEPTH * Math.sin(Math.PI * clamp(t, 0, 1)) : 0;
  return { x, y, z };
}

const cache = new Map();

// Steps per row and number of rows (two at most) for `count` steps.
export function rowsFor(count, narrow) {
  if (count > MAX_PER_ROW) return { rows: 2, perRow: Math.ceil(count / 2) };
  if (narrow && count > NARROW_PER_ROW) return { rows: 2, perRow: NARROW_PER_ROW };
  return { rows: 1, perRow: Math.max(1, count) };
}

// Node positions and the path through them, for `n` steps.
export function layoutFor(n, narrow = false) {
  const count = Math.max(0, n | 0);
  const key = count + (narrow ? 'n' : 'w');
  if (cache.has(key)) return cache.get(key);
  const { rows, perRow } = rowsFor(count, !!narrow);
  const positions = [];
  const path = [];
  const nodePathIndex = [];
  for (let r = 0; r < rows; r++) {
    const inRow = r === 0 ? Math.min(count, perRow) : count - perRow;
    if (inRow <= 0) break;
    const lead = (from, to) => {  // points strictly between column positions `from` and `to`
      for (let k = 1; k < SAMPLES; k++) path.push(rowPoint(r, from + (to - from) * (k / SAMPLES), perRow, rows));
    };
    if (r === 0) {
      path.push(rowPoint(r, -LEAD, perRow, rows));
      lead(-LEAD, 0);
    }
    for (let c = 0; c < inRow; c++) {
      const p = rowPoint(r, c, perRow, rows);
      nodePathIndex.push(path.length);
      positions.push(p);
      path.push(p);
      if (c < inRow - 1) lead(c, c + 1);
    }
    if (r === rows - 1) {
      lead(inRow - 1, inRow - 1 + LEAD);
      path.push(rowPoint(r, inRow - 1 + LEAD, perRow, rows));
    }
  }
  const out = { positions, path, nodePathIndex, rows, perRow };
  cache.set(key, out);
  return out;
}

function stepShape(step, mode) {
  if (mode !== 'after') return 'sphere';
  if (!step.role || step.to_verify) return 'ghost';
  return SHAPES[step.role.main] || 'ghost';
}

// What the step is in this mode: rules | ai | person | verify. Today a person does every step.
export function stepKind(step, mode) {
  if (mode !== 'after') return 'person';
  if (!step.role || step.to_verify) return 'verify';
  return step.role.main;
}

export function describeScene(map, mode, opts) {
  const steps = (map && map.steps) || [];
  const after = mode === 'after';
  const lay = layoutFor(steps.length, !!(opts && opts.narrow));
  const nodes = steps.map((s, i) => ({
    id: s.id, shape: stepShape(s, mode), kind: stepKind(s, mode), label: s.title,
    x: lay.positions[i].x, y: lay.positions[i].y, z: lay.positions[i].z,
  }));
  const branches = [];
  if (after) {
    steps.forEach((s) => {
      const p = s.role && !s.to_verify ? CHECK_SHARE[s.role.check] : undefined;
      const share = p === undefined ? 0 : clamp(p * (s.applies_to_share ?? 1), 0, 1);
      if (share > 0) branches.push({ fromId: s.id, share });
    });
  }
  const numbers = map && map.numbers;
  const itemCount = numbers ? clamp(Math.round(numbers.cases_per_month / 10), 4, 24) : 8;
  const personShare = after && numbers ? clamp(numbers.person_cases_share, 0, 1) : 1;
  return {
    nodes,
    path: lay.path.map((p) => ({ ...p })),
    branches,
    itemCount,
    personShare,
  };
}
