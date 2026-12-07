// The 3D process map (spec §8), on the site's global THREE (r128, /assets/js/three.min.js).
// Steps sit on a path: cube = software rules, octahedron = AI, sphere = person, wire sphere = to verify.
// Work items travel the path; after an AI check the share needing review leaves to a person.
// The canvas is decoration (aria-hidden): the step list under it is the accessible content.
// Step text is set with textContent only.
import { describeScene, layoutFor } from './layout.js';

const COLOURS = { rules: 0x8CC8FF, ai: 0xFFC65C, person: 0xFF9FBF, verify: 0xB8C4D4 };
const PALE = 0xC9D4E6;
const MAX_ITEMS = 24;
const MORPH_S = 1.2;           // today <-> after
const LAP_S = 16;              // one item crosses the whole path
const DETOUR = 1.8;            // path length an item spends on a review branch
const REVIEW_OFFSET = { x: 0, y: -1.35, z: 0.9 };
const OFF = -1e5;              // hidden instances go here, never scaled to zero

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const smooth = (x) => x * x * (3 - 2 * x);

let webgl = null;
export function canRender3D() {
  if (typeof window === 'undefined' || !window.THREE) return false;
  if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return false;
  if (webgl === null) {
    try {
      const c = document.createElement('canvas');
      const gl = c.getContext('webgl') || c.getContext('experimental-webgl');
      webgl = !!gl;
      const lose = gl && gl.getExtension('WEBGL_lose_context');
      if (lose) lose.loseContext();
    } catch (e) {
      webgl = false;
    }
  }
  return webgl;
}

function fmt(str, vars) {
  return String(str || '').replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m));
}

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = String(text);
  return n;
}

// A fixed pseudo-random number in [0, 1) for item i and salt k: the same items branch every lap.
function hash(i, k) {
  const s = Math.sin(i * 127.1 + k * 311.7) * 43758.5453;
  return s - Math.floor(s);
}

export function mountScene(container, map, opts) {
  const THREE = window.THREE;
  const S = (opts && opts.strings) || {};
  const steps = (map && map.steps) || [];
  const D = { today: describeScene(map, 'today'), after: describeScene(map, 'after') };
  const lay = layoutFor(steps.length);
  let mode = opts && opts.mode === 'today' ? 'today' : 'after';
  let morph = mode === 'after' ? 1 : 0;      // 0 = today, 1 = after
  let morphFrom = morph;
  let morphStart = -1;

  // --- DOM ----------------------------------------------------------------------------------
  const stage = el('div', 'audit-scene-stage');
  const canvas = el('canvas', 'audit-scene-canvas');
  canvas.setAttribute('aria-hidden', 'true');
  const badges = el('div', 'audit-scene-badges');
  badges.setAttribute('aria-hidden', 'true');
  const panel = el('div', 'audit-scene-panel');
  panel.setAttribute('aria-live', 'polite');
  panel.hidden = true;
  const pTitle = el('p', 'audit-scene-panel-title');
  const pRole = el('p', 'audit-scene-panel-role');
  const pReason = el('p', 'audit-scene-panel-reason');
  panel.append(pTitle, pRole, pReason);
  const keys = el('ul', 'audit-scene-keys');
  if (S.scene_keys_label) keys.setAttribute('aria-label', S.scene_keys_label);
  const keyButtons = steps.map((s, i) => {
    const li = el('li');
    const b = el('button', null, fmt(S.step_button || '{n}. {title}', { n: i + 1, title: s.title }));
    b.type = 'button';
    b.setAttribute('aria-expanded', 'false');
    li.appendChild(b);
    keys.appendChild(li);
    return b;
  });
  const badgeEls = steps.map((s, i) => {
    const b = el('span', 'audit-scene-badge', i + 1);
    badges.appendChild(b);
    return b;
  });
  stage.append(canvas, badges, panel);
  container.append(stage, keys);

  // --- three ---------------------------------------------------------------------------------
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
  renderer.setClearColor(0x000000, 0);
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(40, 1, 0.1, 200);
  scene.add(new THREE.AmbientLight(0xffffff, 0.7));
  const sun = new THREE.DirectionalLight(0xffffff, 0.7);
  sun.position.set(8, 14, 16);
  scene.add(sun);

  const disposables = [];
  const keep = (x) => { disposables.push(x); return x; };
  const geo = {
    cube: keep(new THREE.BoxGeometry(1.0, 1.0, 1.0)),
    octahedron: keep(new THREE.OctahedronGeometry(0.78)),
    sphere: keep(new THREE.SphereGeometry(0.6, 32, 20)),
    ghost: keep(new THREE.SphereGeometry(0.6, 12, 8)),
    review: keep(new THREE.SphereGeometry(0.26, 20, 12)),
    item: keep(new THREE.BoxGeometry(0.26, 0.26, 0.26)),
  };
  const solid = (c) => keep(new THREE.MeshLambertMaterial({
    color: c, emissive: new THREE.Color(c).multiplyScalar(0.22), transparent: true, opacity: 0.92,
  }));
  const mat = {
    rules: solid(COLOURS.rules), ai: solid(COLOURS.ai), person: solid(COLOURS.person),
    verify: keep(new THREE.MeshBasicMaterial({ color: COLOURS.verify, wireframe: true, transparent: true, opacity: 0.55 })),
    path: keep(new THREE.LineBasicMaterial({ color: 0x8CC8FF, transparent: true, opacity: 0.32 })),
    branch: keep(new THREE.LineBasicMaterial({ color: COLOURS.person, transparent: true, opacity: 0 })),
    item: keep(new THREE.MeshLambertMaterial({ color: 0xffffff })),
  };
  const matFor = (shape, kind) => (shape === 'ghost' ? mat.verify : mat[kind] || mat.person);

  const pathGeo = keep(new THREE.BufferGeometry().setFromPoints(D.after.path.map((p) => new THREE.Vector3(p.x, p.y, p.z))));
  scene.add(new THREE.Line(pathGeo, mat.path));

  // each node has its today shape and its after shape; only one is visible at a time
  const nodes = steps.map((s, i) => {
    const pos = D.after.nodes[i];
    const make = (d) => {
      const n = d.nodes[i];
      const m = new THREE.Mesh(geo[n.shape], matFor(n.shape, n.kind));
      m.position.set(pos.x, pos.y, pos.z);
      m.userData.index = i;
      if (n.shape === 'cube') m.rotation.set(0.35, 0.6, 0);
      scene.add(m);
      return m;
    };
    return { today: make(D.today), after: make(D.after), pos };
  });

  // review branches: a curve down to a small person sphere and back onto the path
  const byId = {};
  steps.forEach((s, i) => { byId[s.id] = i; });
  const branchOf = new Array(steps.length).fill(0);   // share per node, after mode
  const reviewMarks = [];
  D.after.branches.forEach((b) => {
    const i = byId[b.fromId];
    if (i === undefined) return;
    branchOf[i] = b.share;
    const p = nodes[i].pos;
    const r = new THREE.Vector3(p.x + REVIEW_OFFSET.x, p.y + REVIEW_OFFSET.y, p.z + REVIEW_OFFSET.z);
    const curve = new THREE.QuadraticBezierCurve3(new THREE.Vector3(p.x, p.y, p.z),
      new THREE.Vector3(r.x - 0.3, r.y, r.z), r);
    const g = keep(new THREE.BufferGeometry().setFromPoints(curve.getPoints(16)));
    scene.add(new THREE.Line(g, mat.branch));
    const mark = new THREE.Mesh(geo.review, mat.person);
    mark.position.copy(r);
    scene.add(mark);
    reviewMarks.push(mark);
  });

  // the path by length, so items move at an even speed
  const pts = D.after.path;
  const cum = [0];
  for (let k = 1; k < pts.length; k++) {
    const a = pts[k - 1], b = pts[k];
    cum.push(cum[k - 1] + Math.hypot(b.x - a.x, b.y - a.y, b.z - a.z));
  }
  const total = cum[cum.length - 1] || 1;
  const nodeAt = lay.nodePathIndex.map((k) => cum[k]);
  function along(s, out) {
    let lo = 0, hi = cum.length - 1;
    while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (cum[mid] <= s) lo = mid; else hi = mid; }
    const a = pts[lo], b = pts[hi] || a;
    const f = cum[hi] > cum[lo] ? (s - cum[lo]) / (cum[hi] - cum[lo]) : 0;
    out.set(a.x + (b.x - a.x) * f, a.y + (b.y - a.y) * f, a.z + (b.z - a.z) * f);
    return out;
  }

  const items = new THREE.InstancedMesh(geo.item, mat.item, MAX_ITEMS);
  items.frustumCulled = false;
  scene.add(items);
  const dummy = new THREE.Object3D();
  const v = new THREE.Vector3(), v2 = new THREE.Vector3(), vr = new THREE.Vector3();
  const col = new THREE.Color();
  const pale = new THREE.Color(PALE);
  const kindColour = {};
  Object.keys(COLOURS).forEach((k) => { kindColour[k] = new THREE.Color(COLOURS[k]); });
  const count = D.after.itemCount;
  for (let i = 0; i < MAX_ITEMS; i++) items.setColorAt(i, pale);

  // --- camera framing ------------------------------------------------------------------------
  let W = 0, H = 0;
  const box = { minX: Infinity, maxX: -Infinity, minY: Infinity, maxY: -Infinity, maxZ: 0 };
  // frame the steps (the inlet and outlet of the path may run past the edges)
  nodes.forEach(({ pos: p }) => {
    box.minX = Math.min(box.minX, p.x); box.maxX = Math.max(box.maxX, p.x);
    box.minY = Math.min(box.minY, p.y); box.maxY = Math.max(box.maxY, p.y);
    box.maxZ = Math.max(box.maxZ, p.z);
  });
  if (!nodes.length) Object.assign(box, { minX: -1, maxX: 1, minY: -1, maxY: 1 });
  box.minX -= 1.1; box.maxX += 1.1; box.maxY += 1.0;
  box.minY -= reviewMarks.length ? 1.9 : 1.3;  // room for the review branches and the step numbers
  const cx = (box.minX + box.maxX) / 2, cy = (box.minY + box.maxY) / 2;
  const halfW = (box.maxX - box.minX) / 2, halfH = (box.maxY - box.minY) / 2;

  function fit() {
    const w = stage.clientWidth;
    if (!w) return false;
    // the stage height follows the map's shape, so one row stays low and two rows get room
    const h = Math.round(clamp(w * (halfH / halfW) * 1.05, 180, 480));
    if (w === W && h === H) return false;
    W = w; H = h;
    stage.style.height = h + 'px';
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    const tan = Math.tan((camera.fov * Math.PI) / 360);
    const dist = Math.max(halfH / tan, halfW / (tan * camera.aspect)) * 1.04 + box.maxZ;
    camera.position.set(cx, cy + dist * 0.16, dist);
    camera.lookAt(cx, cy, 0);
    camera.updateProjectionMatrix();
    camera.updateMatrixWorld();
    placeBadges();
    return true;
  }

  function project(p, out) {
    v2.set(p.x, p.y, p.z).project(camera);
    out.x = (v2.x + 1) / 2 * W;
    out.y = (1 - v2.y) / 2 * H;
    return out;
  }

  const scr = { x: 0, y: 0 };
  function placeBadges() {
    nodes.forEach((n, i) => {
      project({ x: n.pos.x, y: n.pos.y - 0.95, z: n.pos.z }, scr);
      badgeEls[i].style.transform = `translate(${Math.round(scr.x)}px, ${Math.round(scr.y)}px) translate(-50%, 0)`;
    });
    placePanel();
  }

  // --- panel ---------------------------------------------------------------------------------
  let open = -1;
  function roleText(i) {
    const kind = (mode === 'after' ? D.after : D.today).nodes[i].kind;
    return kind === 'verify' ? S.to_verify : S['role_' + kind];
  }
  function fillPanel() {
    if (open < 0) return;
    pTitle.textContent = steps[open].title || '';
    pRole.textContent = roleText(open) || '';
    pReason.textContent = steps[open].reason || '';
    pReason.hidden = !steps[open].reason;
    placePanel();
  }
  // Above the node, else below, else beside it; kept inside the map view (switch, caption and stage),
  // so on a phone the panel may use the room above the stage instead of covering the node.
  const bounds = (container.closest && container.closest('.audit-scene')) || container;
  function placePanel() {
    if (open < 0 || !W) return;
    project(nodes[open].pos, scr);
    const sr = stage.getBoundingClientRect();
    const br = bounds.getBoundingClientRect();
    const pw = panel.offsetWidth, ph = panel.offsetHeight, gap = 34;
    const minX = br.left - sr.left + 8, maxX = Math.max(minX, br.right - sr.left - pw - 8);
    const minY = br.top - sr.top + 8, maxY = Math.max(minY, br.bottom - sr.top - ph - 8);
    let x = clamp(scr.x - pw / 2, minX, maxX);
    let y;
    if (scr.y - gap - ph >= minY) y = scr.y - gap - ph;
    else if (scr.y + gap <= maxY) y = scr.y + gap;
    else {
      y = clamp(scr.y - ph / 2, minY, maxY);
      if (scr.x + gap <= maxX) x = scr.x + gap;
      else if (scr.x - gap - pw >= minX) x = scr.x - gap - pw;
      else y = minY;
    }
    panel.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
  }
  function openPanel(i) {
    if (open >= 0) keyButtons[open].setAttribute('aria-expanded', 'false');
    open = i;
    keyButtons[i].setAttribute('aria-expanded', 'true');
    panel.hidden = false;
    panel.setAttribute('data-step', steps[i].id);
    fillPanel();
  }
  function closePanel() {
    if (open < 0) return;
    keyButtons[open].setAttribute('aria-expanded', 'false');
    open = -1;
    panel.hidden = true;
    panel.removeAttribute('data-step');
  }

  // --- picking -------------------------------------------------------------------------------
  const ray = new THREE.Raycaster();
  const ndc = new THREE.Vector2();
  function pick(ev) {
    const r = canvas.getBoundingClientRect();
    if (!r.width || !r.height) return -1;
    ndc.set(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
    ray.setFromCamera(ndc, camera);
    const targets = [];
    nodes.forEach((n) => { if (n.today.visible) targets.push(n.today); if (n.after.visible) targets.push(n.after); });
    const hit = ray.intersectObjects(targets, false)[0];
    return hit ? hit.object.userData.index : -1;
  }
  const onCanvasClick = (ev) => {
    const i = pick(ev);
    if (i >= 0) openPanel(i);
  };
  const onCanvasMove = (ev) => {
    if (ev.pointerType && ev.pointerType !== 'mouse') return;
    canvas.style.cursor = pick(ev) >= 0 ? 'pointer' : '';
  };
  // a tap anywhere else closes the panel (the canvas handler then reopens it on a node)
  const onDocDown = (ev) => {
    if (open < 0) return;
    if (panel.contains(ev.target) || keys.contains(ev.target)) return;
    closePanel();
  };
  const onKey = (ev) => {
    if (ev.key === 'Escape' && open >= 0) closePanel();
  };
  const keyHandlers = keyButtons.map((b, i) => {
    const h = () => { if (open === i) closePanel(); else openPanel(i); };
    b.addEventListener('click', h);
    return h;
  });
  canvas.addEventListener('click', onCanvasClick);
  canvas.addEventListener('pointermove', onCanvasMove);
  document.addEventListener('pointerdown', onDocDown, true);
  document.addEventListener('keydown', onKey);

  // --- animation -----------------------------------------------------------------------------
  let raf = 0, last = -1, clock = 0, onScreen = true, dead = false;

  function applyMorph() {
    const e = smooth(morph);
    nodes.forEach((n) => {
      // first half: the today shape shrinks; second half: the after shape grows (never to zero)
      const showAfter = e >= 0.5;
      const k = showAfter ? 0.4 + (e - 0.5) * 1.2 : 1 - e * 1.2;
      n.today.visible = !showAfter;
      n.after.visible = showAfter;
      (showAfter ? n.after : n.today).scale.setScalar(clamp(k, 0.4, 1));
    });
    mat.branch.opacity = 0.55 * e;
    reviewMarks.forEach((m) => { m.visible = e > 0.02; m.scale.setScalar(0.4 + 0.6 * e); });
  }

  function frame(now) {
    raf = 0;
    if (dead) return;
    const dt = last < 0 ? 0 : clamp((now - last) / 1000, 0, 0.05);
    last = now;
    clock += dt;
    if (fit()) fillPanel();
    if (morphStart >= 0) {
      const target = mode === 'after' ? 1 : 0;
      const f = clamp((clock - morphStart) / MORPH_S, 0, 1);
      morph = morphFrom + (target - morphFrom) * f;
      if (f >= 1) morphStart = -1;
    }
    applyMorph();
    const e = smooth(morph);
    const personShare = 1 + (D.after.personShare - 1) * e;

    nodes.forEach((n, i) => {
      const m = n.after.visible ? n.after : n.today;
      if (m.geometry === geo.octahedron) m.rotation.y = clock * 0.6;
      else if (m.geometry === geo.cube) m.rotation.y = 0.6 + clock * 0.25;
      else m.rotation.y = clock * 0.15 + i;
    });

    for (let i = 0; i < MAX_ITEMS; i++) {
      if (i >= count || !pts.length) {
        dummy.position.set(0, OFF, 0);
        dummy.scale.setScalar(1);
        dummy.updateMatrix();
        items.setMatrixAt(i, dummy.matrix);
        continue;
      }
      const s = ((clock / LAP_S + i / count) % 1) * total;
      along(s, v);
      let passed = -1;
      for (let k = 0; k < nodeAt.length; k++) if (nodeAt[k] <= s) passed = k;
      // a share of the items leave the path at a checked step, see a person, and come back
      let lift = 0;
      if (passed >= 0 && branchOf[passed] > 0 && hash(i, passed) < branchOf[passed] * e && s - nodeAt[passed] < DETOUR) {
        lift = Math.sin(Math.PI * ((s - nodeAt[passed]) / DETOUR));
        const p = nodes[passed].pos;
        vr.set(p.x + REVIEW_OFFSET.x, p.y + REVIEW_OFFSET.y, p.z + REVIEW_OFFSET.z);
        v.lerp(vr, lift);
      }
      // colour: pale before the first step, then the colour of the last step passed;
      // after the last step, pink for the share of cases a person still handled
      const kinds = (e >= 0.5 ? D.after : D.today).nodes;
      if (passed < 0) col.copy(pale);
      else if (passed === nodeAt.length - 1 && s > nodeAt[passed] + 0.4) {
        col.copy(hash(i, 99) < personShare ? kindColour.person : kindColour.rules);
      } else col.copy(pale).lerp(kindColour[kinds[passed].kind] || pale, 0.75);
      if (lift > 0.5) col.copy(kindColour.person);
      items.setColorAt(i, col);
      const edge = Math.min(s, total - s);
      dummy.position.copy(v);
      dummy.scale.setScalar(clamp(0.4 + edge, 0.4, 1));
      dummy.rotation.set(clock * 0.8 + i, clock * 0.5 + i * 0.7, 0);
      dummy.updateMatrix();
      items.setMatrixAt(i, dummy.matrix);
    }
    items.instanceMatrix.needsUpdate = true;
    if (items.instanceColor) items.instanceColor.needsUpdate = true;
    if (W && H) renderer.render(scene, camera);
    schedule();
  }

  function running() {
    return !dead && onScreen && !document.hidden;
  }
  function schedule() {
    if (!raf && running()) raf = requestAnimationFrame(frame);
  }
  function stop() {
    if (raf) cancelAnimationFrame(raf);
    raf = 0;
    last = -1;
  }

  const ro = typeof ResizeObserver === 'function' ? new ResizeObserver(() => {
    if (fit()) { if (!raf && W && H) renderer.render(scene, camera); }
  }) : null;
  if (ro) ro.observe(stage);
  const io = typeof IntersectionObserver === 'function' ? new IntersectionObserver((entries) => {
    onScreen = entries.some((en) => en.isIntersecting);
    if (onScreen) schedule(); else stop();
  }) : null;
  if (io) io.observe(stage);
  const onVisibility = () => { if (document.hidden) stop(); else schedule(); };
  document.addEventListener('visibilitychange', onVisibility);

  fit();
  applyMorph();
  schedule();

  return {
    setMode(next) {
      const m = next === 'today' ? 'today' : 'after';
      if (m === mode || dead) return;
      mode = m;
      morphFrom = morph;
      morphStart = clock;
      fillPanel();
      schedule();
    },
    destroy() {
      if (dead) return;
      dead = true;
      stop();
      if (ro) ro.disconnect();
      if (io) io.disconnect();
      document.removeEventListener('visibilitychange', onVisibility);
      document.removeEventListener('pointerdown', onDocDown, true);
      document.removeEventListener('keydown', onKey);
      canvas.removeEventListener('click', onCanvasClick);
      canvas.removeEventListener('pointermove', onCanvasMove);
      keyButtons.forEach((b, i) => b.removeEventListener('click', keyHandlers[i]));
      if (typeof items.dispose === 'function') items.dispose();
      disposables.forEach((d) => d.dispose());
      renderer.dispose();
      renderer.forceContextLoss();
      stage.remove();
      keys.remove();
    },
  };
}

window.AuditScene = { mountScene, canRender3D };
