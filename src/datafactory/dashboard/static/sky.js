// The night sky behind everything: a few thousand stars drawn once on this machine,
// a faint band of the galaxy, a slow twinkle, and now and then something falling.
// It also carries the pointer position to the page, for the light that follows it over cards.

const canvas = document.getElementById('sky');
const ctx = canvas.getContext('2d');
const still = window.matchMedia('(prefers-reduced-motion: reduce)');
let stars = [], w = 0, h = 0, ratio = 1, frame = 0, streak = null, nextStreak = 9000;

function seeded(seed) {       // the same sky every night
  let a = seed >>> 0;
  return () => { a = (a + 0x6d2b79f5) >>> 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}

function build() {
  ratio = Math.min(2, window.devicePixelRatio || 1);
  w = window.innerWidth; h = window.innerHeight;
  canvas.width = Math.round(w * ratio); canvas.height = Math.round(h * ratio);
  const rand = seeded(19870612), count = Math.round((w * h) / 2600);
  stars = [];
  for (let i = 0; i < count; i += 1) {
    // Two thirds scattered evenly; a third gathered along a tilted band, the galaxy seen edge on.
    let x = rand(), y = rand();
    if (i % 3 === 0) { const along = rand(), across = (rand() + rand() + rand() - 1.5) * 0.16; x = along; y = 0.82 - along * 0.62 + across; }
    const size = rand() ** 6 * 1.5 + 0.25, warmth = rand();
    stars.push({ x, y, r: size, a: 0.25 + rand() * 0.75, speed: 0.4 + rand() * 1.6, phase: rand() * 6.28,
      hue: warmth > 0.9 ? '255,214,170' : warmth < 0.14 ? '176,205,255' : '255,255,255' });
  }
}

function draw(now) {
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, w, h);
  const band = ctx.createLinearGradient(0, h * 0.95, w, h * 0.1);
  band.addColorStop(0, 'rgba(70, 92, 160, 0)'); band.addColorStop(0.45, 'rgba(96, 110, 170, 0.07)');
  band.addColorStop(0.6, 'rgba(150, 120, 150, 0.05)'); band.addColorStop(1, 'rgba(70, 92, 160, 0)');
  ctx.fillStyle = band; ctx.fillRect(0, 0, w, h);
  for (const s of stars) {
    const tw = still.matches ? 1 : 0.72 + 0.28 * Math.sin(s.phase + (now / 1000) * s.speed);
    ctx.fillStyle = `rgba(${s.hue},${(s.a * tw).toFixed(3)})`;
    ctx.beginPath(); ctx.arc(s.x * w, s.y * h, s.r, 0, 6.2832); ctx.fill();
    if (s.r > 1.25) { ctx.fillStyle = `rgba(${s.hue},${(0.07 * tw).toFixed(3)})`; ctx.beginPath(); ctx.arc(s.x * w, s.y * h, s.r * 4.5, 0, 6.2832); ctx.fill(); }
  }
  if (streak) {
    const f = (now - streak.t) / 900;
    if (f >= 1) streak = null;
    else {
      const x = streak.x + streak.dx * f, y = streak.y + streak.dy * f, g = ctx.createLinearGradient(x, y, x - streak.dx * 0.18, y - streak.dy * 0.18);
      g.addColorStop(0, `rgba(255,244,220,${0.8 * Math.sin(f * Math.PI)})`); g.addColorStop(1, 'rgba(255,244,220,0)');
      ctx.strokeStyle = g; ctx.lineWidth = 1.2; ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x - streak.dx * 0.18, y - streak.dy * 0.18); ctx.stroke();
    }
  }
}

function loop(now) {
  frame = requestAnimationFrame(loop);
  if (document.hidden) return;
  if (!streak && now > nextStreak) {
    streak = { t: now, x: Math.random() * w * 0.8, y: Math.random() * h * 0.4, dx: 260 + Math.random() * 240, dy: 120 + Math.random() * 120 };
    nextStreak = now + 14000 + Math.random() * 26000;
  }
  draw(now);
}

function start() {
  cancelAnimationFrame(frame);
  build();
  if (still.matches) draw(0); else frame = requestAnimationFrame(loop);
}

window.addEventListener('resize', start);
still.addEventListener('change', start);
start();

// The light that follows the pointer across cards (see .card::before in life.css).
document.addEventListener('pointermove', (event) => {
  const card = event.target instanceof Element ? event.target.closest('.card, .tile, .journey-card, .otd-card') : null;
  if (!card) return;
  const box = card.getBoundingClientRect();
  card.style.setProperty('--mx', `${event.clientX - box.left}px`);
  card.style.setProperty('--my', `${event.clientY - box.top}px`);
}, { passive: true });
