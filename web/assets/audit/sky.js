/* "Dove serve l'AI?" pages: the landing page's night sky behind the tool, and its boxes fading in.
   The sky's look (aurora colours, drift, grain, star layers) comes from the site's site.css (#sky rules);
   this file builds the same markup, draws the same three star layers, moves them a little with the
   scroll on desktop, picks the aurora colour from the screen on show, and fades boxes in as they arrive.
   Without JavaScript, or with reduced motion, the page shows everything at once. */
'use strict';
(function () {
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const coarse = matchMedia('(pointer:coarse),(max-width:900px)').matches;
  const root = document.getElementById('audit');
  if (!root) return;

  // ---- the sky: same layers as the landing page (far stars, middle stars, five auroras, near stars, grain)
  const sky = document.createElement('div');
  sky.id = 'sky';
  sky.className = 'audit-sky';
  sky.setAttribute('aria-hidden', 'true');
  let html = '<div class="st s1"></div><div class="st s2"></div>';
  for (let i = 1; i <= 5; i++) html += '<div class="au a' + i + '"><i></i><i></i><i></i></div>';
  html += '<div class="st s3"></div><div class="grain"></div>';
  sky.innerHTML = html;
  document.body.insertBefore(sky, document.body.firstChild);

  // star tiles, drawn once with the landing page's seeds so the two skies look the same
  const tile = (n, r0, r1, seed, cols, glow) => {
    const c = document.createElement('canvas');
    c.width = c.height = 1024;
    const g = c.getContext('2d');
    let q = seed;
    const rnd = () => (q = q * 16807 % 2147483647) / 2147483647;
    g.scale(2, 2);
    for (let i = 0; i < n; i++) {
      const x = rnd() * 512, y = rnd() * 512, r = r0 + rnd() * (r1 - r0), a = .3 + rnd() * .7, col = cols[i % cols.length];
      for (const dx of [-512, 0, 512]) for (const dy of [-512, 0, 512]) {
        if (glow) {
          const gr = g.createRadialGradient(x + dx, y + dy, 0, x + dx, y + dy, r * 4);
          gr.addColorStop(0, 'rgba(' + col + ',' + (a * .35).toFixed(2) + ')');
          gr.addColorStop(1, 'rgba(' + col + ',0)');
          g.fillStyle = gr; g.beginPath(); g.arc(x + dx, y + dy, r * 4, 0, 7); g.fill();
        }
        g.fillStyle = 'rgba(' + col + ',' + a.toFixed(2) + ')';
        g.beginPath(); g.arc(x + dx, y + dy, r, 0, 7); g.fill();
      }
    }
    return 'url(' + c.toDataURL() + ')';
  };
  const W3 = '242,246,252', SW = '140,200,255', AI = '255,198,92', PE = '255,159,191';
  const stars = [...sky.querySelectorAll('.st')], rate = [.035, .085, .17];
  try {
    stars[0].style.backgroundImage = tile(90, .35, .7, 7, [W3, SW, W3], 0); stars[0].style.opacity = '.75';
    stars[1].style.backgroundImage = tile(34, .6, 1.05, 91, [W3, SW, W3, AI, W3, PE], 0);
    stars[2].style.backgroundImage = tile(9, .9, 1.5, 333, [W3, SW, AI, W3, PE], 1);
  } catch (e) { /* no canvas: the aurora alone */ }

  // the aurora follows the visitor's step: blue to start, gold while describing, blue and pink on the map,
  // pink when the report is on its way (the landing page's colours for its sections)
  const SKY = { start: 'about', email: 'about', code: 'about', process: 'craft', question: 'craft', example: 'craft',
    loading: 'method', building: 'method', map: 'work', sent: 'contact' };
  const screens = [...root.querySelectorAll('[data-screen]')];
  function pickSky() {
    const on = screens.find((s) => !s.hidden);
    const k = (on && SKY[on.getAttribute('data-screen')]) || 'method';
    if (sky.dataset.s !== k) sky.dataset.s = k;
  }
  pickSky();

  // ---- boxes fade in as they arrive, like the landing page's cards (site.css .rv / .in)
  const SEL = '.audit-main h1, .audit-lead, .audit-how-title, .audit-how li, .audit-start-actions, .audit-block,' +
    ' .audit-card, .audit-form > p, .audit-field, .audit-chips, .audit-choice, .audit-check, .audit-notice,' +
    ' .audit-finding, .audit-scene, .audit-step, .audit-privacy';
  const io = !reduce && 'IntersectionObserver' in window
    ? new IntersectionObserver((es) => es.forEach((en) => {
      if (!en.isIntersecting) return;
      const t = en.target;
      t.classList.add('in');
      io.unobserve(t);
      setTimeout(() => { t.style.transitionDelay = ''; t.classList.add('done'); }, 1500);
    }), { rootMargin: '0px 0px -6% 0px' })
    : null;
  function watch(scope) {
    if (!io) return;
    const found = [];
    if (scope.matches && scope.matches(SEL)) found.push(scope);
    if (scope.querySelectorAll) found.push(...scope.querySelectorAll(SEL));
    found.forEach((e) => {
      if (e.classList.contains('rv')) return;
      // a box nested in one that already fades does not fade a second time
      if (e.parentElement && e.parentElement.closest('.rv:not(.in)')) return;
      e.classList.add('rv');
      // the four steps and the step list arrive one after the other
      if (e.matches('.audit-how li, .audit-step')) {
        const i = [...e.parentNode.children].indexOf(e);
        if (i > 0) e.style.transitionDelay = Math.min(i * .1, .6) + 's';
      }
      io.observe(e);
    });
  }
  watch(root);

  // screens switch by the hidden attribute and the map is drawn later: follow both
  new MutationObserver((ms) => {
    let screenChanged = false;
    ms.forEach((m) => {
      if (m.type === 'attributes') { if (m.target.hasAttribute('data-screen')) screenChanged = true; return; }
      m.addedNodes.forEach((n) => { if (n.nodeType === 1) watch(n); });
    });
    if (screenChanged) pickSky();
  }).observe(root, { subtree: true, childList: true, attributes: true, attributeFilter: ['hidden'] });

  // ---- the star layers drift at three speeds with the scroll (desktop only, as on the landing page)
  if (!reduce && !coarse) {
    let tick = 0;
    const move = () => {
      tick = 0;
      stars.forEach((e, i) => { e.style.transform = 'translate3d(0,' + (-((scrollY * rate[i]) % 512)).toFixed(1) + 'px,0)'; });
    };
    addEventListener('scroll', () => { if (!tick) tick = requestAnimationFrame(move); }, { passive: true });
    move();
  }
})();
