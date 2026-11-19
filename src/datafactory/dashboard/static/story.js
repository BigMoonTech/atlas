// A storyline as something to travel through. The events hang on one thin filament of light, oldest
// on the left; scrolling carries you along it while the scenery behind moves from open space to the
// Earth, to a tree in moonlight, and at last into the lattice beyond. Cards unfold out of that
// lattice as they arrive and fold back into it as they leave. The filament can be taken hold of and
// pulled; it springs back. Everything here is drawn on this machine: no image is fetched from anywhere
// but the owner's own photos, which stay on this server.

import { h, put, icon, fmtNum, fmtDate } from './ui.js';

const WORDS = ['Almost no chance', 'Very unlikely', 'Unlikely', 'Roughly even chance', 'Likely', 'Very likely', 'Almost certain'];
const MODES = { onsite: 'In person', at_home: 'At your place', remote: 'Remote', mixed: 'In person and remote', unknown: 'Place not on record' };
const SCENES = ['Among the stars', 'Home', 'The tree', 'Beyond'];
const GAP = 340, STEM = 44, TAU = Math.PI * 2;
const still = window.matchMedia('(prefers-reduced-motion: reduce)');
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
const ease = (t) => t * t * (3 - 2 * t);
const isDate = (x) => /^\d{4}-\d{2}-\d{2}$/.test(String(x || ''));

function seeded(seed) {
  let a = seed >>> 0;
  return () => { a = (a + 0x6d2b79f5) >>> 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}

const firstSentences = (text, most) => {
  const plain = String(text || '').replace(/\s*\[[^\]]*\]/g, '').replace(/\s+/g, ' ').trim();
  if (plain.length <= most) return plain;
  const cut = plain.slice(0, most), stop = Math.max(cut.lastIndexOf('. '), cut.lastIndexOf('? '));
  return stop > most * 0.45 ? cut.slice(0, stop + 1) : `${cut.slice(0, cut.lastIndexOf(' '))}…`;
};

// ------------------------------------------------------------------ scenery --

/** The four places the story passes through, painted on one canvas and cross-faded by how far along you are. */
export function scenery(canvas) {
  const g = canvas.getContext('2d');
  let W = 0, H = 0, tree = null, lights = [], leaves = [], flies = [], strands = [];

  function build(w, hgt, ratio) {
    W = w; H = hgt;
    canvas.width = Math.round(W * ratio); canvas.height = Math.round(H * ratio);
    g.setTransform(ratio, 0, 0, ratio, 0, 0);
    const rand = seeded(20261111);
    // City lights on the night side of the Earth: gathered in a few dozen clusters, as people are.
    lights = [];
    for (let c = 0; c < 46; c += 1) {
      const ca = rand() * TAU, cd = rand() ** 0.7 * 0.5, n = 6 + Math.floor(rand() * 26), spread = 0.012 + rand() * 0.05;
      for (let i = 0; i < n; i += 1) lights.push({ a: ca + (rand() - 0.5) * spread * 3, d: clamp(cd + (rand() - 0.5) * spread, 0.004, 0.6), r: 0.4 + rand() ** 3 * 1.3, k: 0.35 + rand() * 0.65 });
    }
    // The tree is drawn once: trunk, boughs and roots in silhouette with a rim of moonlight.
    tree = document.createElement('canvas');
    tree.width = Math.round(W * ratio); tree.height = Math.round(H * ratio);
    const t = tree.getContext('2d');
    t.setTransform(ratio, 0, 0, ratio, 0, 0);
    leaves = [];
    const ground = H * 0.84, size = Math.min(H * 0.2, W * 0.14);
    const hill = t.createLinearGradient(0, ground - 30, 0, H);
    hill.addColorStop(0, 'rgba(6,10,20,0.96)'); hill.addColorStop(1, 'rgba(0,0,0,1)');
    t.fillStyle = hill;
    t.beginPath(); t.moveTo(0, H); t.lineTo(0, ground + 26);
    t.bezierCurveTo(W * 0.25, ground - 6, W * 0.42, ground - 22, W * 0.5, ground - 22);
    t.bezierCurveTo(W * 0.6, ground - 22, W * 0.8, ground + 4, W, ground + 30); t.lineTo(W, H); t.closePath(); t.fill();
    t.strokeStyle = 'rgba(170,200,255,0.28)'; t.lineWidth = 1;
    t.beginPath(); t.moveTo(0, ground + 26); t.bezierCurveTo(W * 0.25, ground - 6, W * 0.42, ground - 22, W * 0.5, ground - 22);
    t.bezierCurveTo(W * 0.6, ground - 22, W * 0.8, ground + 4, W, ground + 30); t.stroke();
    const limb = (x, y, angle, len, width, depth, root) => {
      const bend = (rand() - 0.5) * 0.5, x2 = x + Math.cos(angle + bend * 0.5) * len, y2 = y + Math.sin(angle + bend * 0.5) * len;
      const mx = x + Math.cos(angle) * len * 0.5 + Math.cos(angle + 1.57) * bend * len * 0.3, my = y + Math.sin(angle) * len * 0.5 + Math.sin(angle + 1.57) * bend * len * 0.3;
      t.lineCap = 'round';
      if (root) {
        t.strokeStyle = `rgba(255,214,150,${0.05 + depth * 0.022})`; t.lineWidth = Math.max(0.5, width * 0.5);
        t.beginPath(); t.moveTo(x, y); t.quadraticCurveTo(mx, my, x2, y2); t.stroke();
      } else {
        t.strokeStyle = '#04070e'; t.lineWidth = width;
        t.beginPath(); t.moveTo(x, y); t.quadraticCurveTo(mx, my, x2, y2); t.stroke();
        t.strokeStyle = `rgba(176,205,255,${0.1 + Math.min(0.26, width * 0.018)})`; t.lineWidth = Math.max(0.5, width * 0.16);
        t.beginPath(); t.moveTo(x + width * 0.34, y - width * 0.1); t.quadraticCurveTo(mx + width * 0.34, my - width * 0.1, x2 + width * 0.2, y2 - width * 0.06); t.stroke();
      }
      if (depth <= 0) { if (!root) for (let i = 0; i < 5; i += 1) leaves.push({ x: x2 + (rand() - 0.5) * 30, y: y2 + (rand() - 0.5) * 26, r: 0.6 + rand() ** 2 * 2, p: rand() * TAU, s: 0.4 + rand() * 1.5, c: rand() }); return; }
      const kids = depth > 5 ? 2 : 2 + (rand() > 0.55 ? 1 : 0);
      for (let i = 0; i < kids; i += 1) {
        const turn = ((i / (kids - 1 || 1)) - 0.5) * (root ? 1.5 : 1.25) + (rand() - 0.5) * 0.5;
        limb(x2, y2, angle + turn, len * (0.7 + rand() * 0.14), width * 0.66, depth - 1, root);
      }
    };
    limb(W * 0.5, ground - 16, Math.PI / 2, size * 0.34, size * 0.11, 5, true);       // roots, lit faintly from below
    limb(W * 0.5, ground - 14, -Math.PI / 2, size, size * 0.17, 8, false);            // the tree
    flies = Array.from({ length: 34 }, () => ({ x: rand(), y: 0.35 + rand() * 0.5, p: rand() * TAU, s: 0.2 + rand() * 0.5 }));
    // Strands of the lattice beyond: lines that run from the edge of sight to its centre.
    strands = [];
    for (let wall = 0; wall < 4; wall += 1) for (let i = 0; i < 26; i += 1) strands.push({ wall, u: (i + rand() * 0.8) / 26 * 2 - 1, k: rand(), p: rand() * TAU, s: 0.3 + rand() * 1.4, hot: rand() > 0.72 });
  }

  function space(a, p, t) {
    if (a <= 0.01) return;
    g.globalCompositeOperation = 'lighter';
    for (const [fx, fy, r, col] of [[0.22 + p * 0.1, 0.3, 0.62, '255,196,130'], [0.8 - p * 0.12, 0.66, 0.7, '120,170,255'], [0.55, 0.12, 0.4, '150,120,255']]) {
      const x = W * fx + Math.sin(t * 0.00006 + fy * 9) * 30, y = H * fy, rad = Math.max(W, H) * r;
      const glow = g.createRadialGradient(x, y, 0, x, y, rad);
      glow.addColorStop(0, `rgba(${col},${0.085 * a})`); glow.addColorStop(1, `rgba(${col},0)`);
      g.fillStyle = glow; g.fillRect(0, 0, W, H);
    }
    g.globalCompositeOperation = 'source-over';
  }

  function earth(a, zoom, t) {
    if (a <= 0.01) return;
    const R = Math.max(W * 0.74, H * 0.9) * zoom, cx = W * 0.5, cy = H * 0.5 + R * (0.86 - (zoom - 1) * 0.45);
    g.globalAlpha = a;
    const air = g.createRadialGradient(cx, cy, R * 0.985, cx, cy, R * 1.085);
    air.addColorStop(0, 'rgba(120,186,255,0.62)'); air.addColorStop(0.35, 'rgba(90,150,255,0.2)'); air.addColorStop(1, 'rgba(60,110,255,0)');
    g.fillStyle = air; g.beginPath(); g.arc(cx, cy, R * 1.09, 0, TAU); g.fill();
    const body = g.createRadialGradient(cx - R * 0.35, cy - R * 0.75, R * 0.1, cx, cy, R);
    body.addColorStop(0, '#0f2a52'); body.addColorStop(0.45, '#071530'); body.addColorStop(1, '#01040c');
    g.fillStyle = body; g.beginPath(); g.arc(cx, cy, R, 0, TAU); g.fill();
    g.save(); g.beginPath(); g.arc(cx, cy, R, 0, TAU); g.clip();
    g.globalCompositeOperation = 'lighter';
    const turn = t * 0.000012;
    for (const s of lights) {
      const ang = -Math.PI / 2 + Math.sin(s.a + turn) * 0.62, rad = R * (1 - s.d * 0.42);
      const x = cx + Math.cos(ang) * rad, y = cy + Math.sin(ang) * rad;
      if (y > H + 4 || x < -4 || x > W + 4) continue;
      g.fillStyle = `rgba(255,${196 + Math.round(s.k * 40)},${120 + Math.round(s.k * 60)},${(0.3 + 0.5 * s.k) * (0.75 + 0.25 * Math.sin(t * 0.001 * s.k + s.a))})`;
      g.beginPath(); g.arc(x, y, s.r * Math.min(1.6, zoom), 0, TAU); g.fill();
    }
    g.restore();
    g.globalCompositeOperation = 'lighter';
    const rim = g.createLinearGradient(cx - R * 0.6, 0, cx + R * 0.6, 0);
    rim.addColorStop(0, 'rgba(140,200,255,0)'); rim.addColorStop(0.42, 'rgba(190,225,255,0.9)'); rim.addColorStop(0.6, 'rgba(255,240,214,0.75)'); rim.addColorStop(1, 'rgba(140,200,255,0)');
    g.strokeStyle = rim; g.lineWidth = 1.4; g.beginPath(); g.arc(cx, cy, R, -Math.PI * 0.86, -Math.PI * 0.14); g.stroke();
    g.globalCompositeOperation = 'source-over'; g.globalAlpha = 1;
  }

  function treeScene(a, zoom, t) {
    if (a <= 0.01 || !tree) return;
    g.save();
    g.globalAlpha = a;
    const mx = W * 0.76, my = H * 0.2, mr = Math.min(W, H) * 0.062;
    const halo = g.createRadialGradient(mx, my, mr * 0.6, mx, my, mr * 7);
    halo.addColorStop(0, 'rgba(196,218,255,0.34)'); halo.addColorStop(0.25, 'rgba(150,185,255,0.1)'); halo.addColorStop(1, 'rgba(120,160,255,0)');
    g.fillStyle = halo; g.fillRect(0, 0, W, H);
    const moon = g.createRadialGradient(mx - mr * 0.3, my - mr * 0.3, mr * 0.1, mx, my, mr);
    moon.addColorStop(0, '#fffdf4'); moon.addColorStop(0.7, '#e3ecff'); moon.addColorStop(1, '#b9cdf6');
    g.fillStyle = moon; g.beginPath(); g.arc(mx, my, mr, 0, TAU); g.fill();
    g.fillStyle = 'rgba(150,170,214,0.22)';
    for (const [dx, dy, r] of [[-0.3, -0.1, 0.2], [0.25, 0.3, 0.14], [0.1, -0.4, 0.1], [-0.15, 0.45, 0.09]]) { g.beginPath(); g.arc(mx + dx * mr, my + dy * mr, r * mr, 0, TAU); g.fill(); }
    // Zooming is toward the crown of the tree, so passing through it leads on into the lattice.
    const ox = W * 0.5, oy = H * 0.5;
    g.translate(ox, oy); g.scale(zoom, zoom); g.translate(-ox, -oy);
    g.drawImage(tree, 0, 0, W, H);
    g.globalCompositeOperation = 'lighter';
    for (const leaf of leaves) {
      const pulse = 0.35 + 0.65 * (0.5 + 0.5 * Math.sin(t * 0.0011 * leaf.s + leaf.p));
      const sway = Math.sin(t * 0.0006 + leaf.p) * 2.2;
      g.fillStyle = leaf.c > 0.72 ? `rgba(134,240,198,${0.5 * pulse})` : leaf.c < 0.2 ? `rgba(200,222,255,${0.6 * pulse})` : `rgba(255,214,150,${0.62 * pulse})`;
      g.beginPath(); g.arc(leaf.x + sway, leaf.y, leaf.r, 0, TAU); g.fill();
    }
    for (const f of flies) {
      const x = (f.x + Math.sin(t * 0.00012 * f.s + f.p) * 0.05) * W, y = (f.y + Math.cos(t * 0.00017 * f.s + f.p) * 0.04) * H;
      const glow = 0.5 + 0.5 * Math.sin(t * 0.002 * f.s + f.p);
      g.fillStyle = `rgba(255,236,170,${0.55 * glow})`; g.beginPath(); g.arc(x, y, 1.2, 0, TAU); g.fill();
      g.fillStyle = `rgba(255,220,140,${0.1 * glow})`; g.beginPath(); g.arc(x, y, 5, 0, TAU); g.fill();
    }
    g.restore();
    g.globalCompositeOperation = 'source-over';
  }

  function beyond(a, zoom, t) {
    if (a <= 0.01) return;
    const vx = W * 0.5, vy = H * 0.5, hw = W * 0.62 * zoom, hh = H * 0.6 * zoom, far = 0.035;
    g.save();
    g.globalAlpha = a; g.globalCompositeOperation = 'lighter';
    const core = g.createRadialGradient(vx, vy, 0, vx, vy, Math.max(W, H) * 0.5);
    core.addColorStop(0, 'rgba(255,236,196,0.22)'); core.addColorStop(0.2, 'rgba(255,196,120,0.07)'); core.addColorStop(1, 'rgba(255,196,120,0)');
    g.fillStyle = core; g.fillRect(0, 0, W, H);
    // The strands: every wall of the corridor is lined with them, as a library is lined with spines.
    for (const s of strands) {
      const flick = 0.35 + 0.65 * (0.5 + 0.5 * Math.sin(t * 0.0013 * s.s + s.p));
      const [nx, ny] = s.wall === 0 ? [-hw, s.u * hh] : s.wall === 1 ? [hw, s.u * hh] : s.wall === 2 ? [s.u * hw, -hh] : [s.u * hw, hh];
      const side = s.wall < 2;
      g.strokeStyle = side ? `rgba(255,${190 + Math.round(s.k * 50)},${110 + Math.round(s.k * 70)},${(s.hot ? 0.5 : 0.16) * flick})` : `rgba(${150 + Math.round(s.k * 60)},${190 + Math.round(s.k * 40)},255,${(s.hot ? 0.42 : 0.13) * flick})`;
      g.lineWidth = s.hot ? 1.1 : 0.6;
      g.beginPath(); g.moveTo(vx + nx, vy + ny); g.lineTo(vx + nx * far, vy + ny * far); g.stroke();
      if (s.hot) {   // something moving along the strand, toward you
        const z = 1 - ((t * 0.00009 * s.s + s.k) % 1), k1 = far + (1 - far) * (1 - z) ** 2.2, k2 = Math.min(1, k1 * 1.22 + 0.004);
        g.strokeStyle = `rgba(255,248,230,${0.85 * (1 - z)})`; g.lineWidth = 1.6;
        g.beginPath(); g.moveTo(vx + nx * k1, vy + ny * k1); g.lineTo(vx + nx * k2, vy + ny * k2); g.stroke();
      }
    }
    // The ribs: frame after frame receding, each a moment, drifting toward you.
    const flow = (t * 0.00007) % 1;
    for (let i = 0; i < 16; i += 1) {
      const z = (i + 1 - flow) / 16, k = far + (1 - far) * (1 - z) ** 2.4, alpha = 0.34 * (1 - z) ** 1.3;
      g.strokeStyle = `rgba(255,222,170,${alpha})`; g.lineWidth = 0.6 + (1 - z) * 0.9;
      g.strokeRect(vx - hw * k, vy - hh * k, hw * 2 * k, hh * 2 * k);
    }
    g.restore();
    g.globalCompositeOperation = 'source-over';
  }

  /** p: how far along the story, 0 to 1. t: milliseconds. */
  function draw(p, t) {
    g.clearRect(0, 0, W, H);
    const weight = (c) => ease(clamp(1 - Math.abs(p - c) * 2.6, 0, 1));
    const zoom = (c) => 1 + (p - c) * 1.5;
    space(weight(0) * 0.9 + 0.25, p, t);
    earth(weight(1 / 3), Math.max(0.55, zoom(1 / 3)), t);
    treeScene(weight(2 / 3), Math.max(1, 1.12 + (p - 2 / 3) * 1.7), t);
    beyond(ease(clamp(1 - Math.abs(p - 1) * 2.2, 0, 1)), Math.max(0.5, zoom(1)), t);
    return Math.round(clamp(p, 0, 1) * 3);
  }
  return { build, draw };
}

// ----------------------------------------------------------------- filament --

/** A string of light under tension. Points along it are pulled to rest, to each other, and by your hand. */
export function filament(canvas) {
  const g = canvas.getContext('2d');
  const STEP = 18;
  let W = 0, H = 0, y = [], v = [], held = -1, heldY = 0;
  const rest = (i, base, scroll) => { const x = i * STEP - 54 + scroll; return base + Math.sin(x * 0.0031) * 13 + Math.sin(x * 0.0011 + 1.3) * 9; };

  function build(w, hgt, ratio, base) {
    W = w; H = hgt;
    canvas.width = Math.round(W * ratio); canvas.height = Math.round(H * ratio);
    g.setTransform(ratio, 0, 0, ratio, 0, 0);
    const n = Math.ceil((W + 108) / STEP) + 1;
    y = Array.from({ length: n }, (_, i) => rest(i, base, 0)); v = new Array(n).fill(0);
  }
  function step(base, scroll, push) {
    for (let i = 0; i < y.length; i += 1) {
      if (i === held) { y[i] += (heldY - y[i]) * 0.5; v[i] = 0; continue; }
      const left = y[i - 1] ?? y[i], right = y[i + 1] ?? y[i];
      v[i] += 0.03 * (rest(i, base, scroll) - y[i]) + 0.3 * (left + right - 2 * y[i]) - 0.07 * v[i];
      v[i] += push * Math.sin(i * 0.9) * 0.02;                     // moving along it sets it trembling
    }
    for (let i = 0; i < y.length; i += 1) if (i !== held) y[i] += v[i];
  }
  const at = (x) => { const f = clamp((x + 54) / STEP, 0, y.length - 1.001), i = Math.floor(f); return y[i] + (y[i + 1] - y[i]) * (f - i); };
  const grab = (x, py) => { held = clamp(Math.round((x + 54) / STEP), 1, y.length - 2); heldY = py; };
  const pull = (py, base) => { heldY = clamp(py, base - 230, base + 230); };
  const release = () => { held = -1; };
  const settle = (base, scroll) => { y = y.map((_, i) => rest(i, base, scroll)); v.fill(0); };

  function draw(t, nodes, lanes, main) {
    g.clearRect(0, 0, W, H);
    const trace = (offset) => {
      g.beginPath(); g.moveTo(-54, y[0] + offset);
      for (let i = 1; i < y.length - 1; i += 1) { const x = i * STEP - 54; g.quadraticCurveTo(x, y[i] + offset, x + STEP / 2, (y[i] + y[i + 1]) / 2 + offset); }
    };
    g.lineCap = 'round'; g.globalCompositeOperation = 'lighter';
    for (const lane of lanes) {            // the threads of the People view, one per person
      g.strokeStyle = 'rgba(255,214,160,0.1)'; g.lineWidth = 4; trace(lane); g.stroke();
      g.strokeStyle = 'rgba(255,240,214,0.7)'; g.lineWidth = 0.8; trace(lane); g.stroke();
    }
    if (main) {
      g.strokeStyle = 'rgba(255,206,140,0.07)'; g.lineWidth = 9; trace(0); g.stroke();
      g.strokeStyle = 'rgba(255,214,160,0.2)'; g.lineWidth = 3; trace(0); g.stroke();
      g.shadowColor = 'rgba(255,220,170,0.9)'; g.shadowBlur = 10;
      g.strokeStyle = 'rgba(255,246,228,0.95)'; g.lineWidth = 0.9; trace(0); g.stroke();
      g.shadowBlur = 0;
    }
    for (let k = 0; k < (main ? 3 : 0); k += 1) {       // glints running along it
      const x = ((t * 0.05 * (0.6 + k * 0.3) + k * W * 0.4) % (W + 200)) - 100, yy = at(x);
      const glow = g.createRadialGradient(x, yy, 0, x, yy, 26);
      glow.addColorStop(0, 'rgba(255,250,236,0.6)'); glow.addColorStop(1, 'rgba(255,220,160,0)');
      g.fillStyle = glow; g.fillRect(x - 26, yy - 26, 52, 52);
    }
    for (const node of nodes) {            // where each event is tied on, and the stem up or down to its card
      g.strokeStyle = `rgba(255,226,180,${0.5 * node.a})`; g.lineWidth = 0.7;
      g.beginPath(); g.moveTo(node.x, node.y); g.lineTo(node.x, node.to); g.stroke();
      g.fillStyle = `rgba(255,248,232,${0.95 * node.a})`; g.beginPath(); g.arc(node.x, node.y, node.focus ? 3.4 : 2.2, 0, TAU); g.fill();
      const halo = g.createRadialGradient(node.x, node.y, 0, node.x, node.y, node.focus ? 22 : 12);
      halo.addColorStop(0, `rgba(255,214,150,${0.5 * node.a})`); halo.addColorStop(1, 'rgba(255,214,150,0)');
      g.fillStyle = halo; g.beginPath(); g.arc(node.x, node.y, node.focus ? 22 : 12, 0, TAU); g.fill();
    }
    g.globalCompositeOperation = 'source-over';
  }
  return { build, step, at, grab, pull, release, settle, draw, held: () => held >= 0 };
}

// --------------------------------------------------------------------- view --

export async function storyView(ctx, kit) {
  kit.setTitle('Story');
  const d = await kit.api('case', { id: ctx.arg });
  if (!ctx.alive()) return;
  kit.setTitle(d.title || d.id);
  const work = (d.lens || 'work') === 'work';
  let people = (d.stats || []).map((s) => String(s.who || '')).filter(Boolean);
  if (!people.length && d.everyone) {
    // A story about everybody has no people named up front: the threads of its People view are the ones met most often.
    const tally = new Map();
    for (const ep of d.episodes || []) for (const name of new Set((ep.evidence || []).map((line) => String(line.with || '')).filter(Boolean))) tally.set(name, (tally.get(name) || 0) + 1);
    people = [...tally.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).slice(0, 6).map(([name]) => name);
  }

  const all = (d.episodes || []).map((ep, i) => {
    const worked = (ep.work_dates || []).filter(isDate).sort();
    const when = worked.length ? worked[worked.length - 1] : (isDate(ep.end) ? ep.end : ep.start);
    const conf = ep.confidence || {};
    const who = [...new Set((ep.evidence || []).map((line) => String(line.with || '').toLowerCase()).filter(Boolean))];
    return { ep, n: i + 1, when, from: worked[0] || ep.start, to: when, band: Math.max(0, WORDS.indexOf(conf.likelihood)), word: conf.likelihood || '',
      verdict: ep.owner ? ep.owner.verdict : '', who, photos: null, node: null, height: 0,
      lanes: people.map((name, k) => (who.some((x) => x.includes(name.toLowerCase())) ? k : -1)).filter((k) => k >= 0) };
  }).filter((j) => isDate(j.when)).sort((a, b) => a.when.localeCompare(b.when) || a.n - b.n);
  const names = all.some((j) => !j.lanes.length) || !people.length ? [...people, d.everyone ? 'everyone else' : 'not tied to one person'] : people;
  for (const j of all) if (!j.lanes.length) j.lanes = [names.length - 1];

  // Chapters: events tied together by the records themselves (the same thread carrying on, the same words sent
  // to several people, rare words shared within a few days, one stay away). Worked out without a model.
  const byId = new Map(all.map((j) => [j.ep.id, j]));
  const noun = d.read_once ? 'moment' : 'event';
  const chapterItems = (d.chapters || []).map((c) => {
    const members = c.events.map((id) => byId.get(id)).filter(Boolean);
    const lead = byId.get(c.lead) || members[0];
    if (!lead || members.length < 2) return null;
    for (const m of members) m.inChapter = c;
    return { chapter: c, members, ep: { id: c.id, title: c.title, confidence: lead.ep.confidence, evidence: [], start: c.start, end: c.end },
      n: lead.n, when: c.start, from: c.start, to: c.end, band: lead.band, word: lead.word, verdict: '', who: [], photos: null, node: null, height: 0, lanes: lead.lanes };
  }).filter(Boolean);
  // In a Moments story most of what is found is small. What stands out: a high point or a milestone, or anything you said yes to.
  const standout = (j) => !d.read_once || (j.ep.strength && j.ep.strength !== 'nice') || j.verdict === 'yes';
  const anyStandout = Boolean(d.read_once) && all.some(standout) && !all.every(standout);
  const chapterView = [...chapterItems, ...all.filter((j) => !j.inChapter && standout(j))].sort((a, b) => a.when.localeCompare(b.when) || a.n - b.n);
  const state = { mode: ['people', 'events', 'chapters'].includes(ctx.params.view) ? ctx.params.view : (d.read_once && chapterItems.length ? 'chapters' : 'events'),
    show: ctx.params.show === 'all' || !anyStandout ? 'all' : 'best', span: ctx.params.span || 'all', scroll: 0, target: 0, open: null };
  if (state.mode === 'chapters' && !chapterItems.length) state.mode = 'events';
  const years = [...new Set(all.map((j) => j.when.slice(0, 4)))].sort().reverse();
  const yearAgo = (() => { const now = new Date(); now.setFullYear(now.getFullYear() - 1); return now.toISOString().slice(0, 10); })();
  const inSpan = (j) => state.span === 'all' || (state.span === 'year' ? j.when >= yearAgo : j.when.startsWith(state.span));
  let shown = [];

  // ---- the stage
  const scene = h('canvas', { class: 'story-scene', 'aria-hidden': 'true' });
  const thread = h('canvas', { class: 'story-thread', 'aria-hidden': 'true' });
  const world = h('div', { class: 'story-world' });
  const lanesBox = h('div', { class: 'story-lanes', 'aria-hidden': 'true' });
  const countLine = h('span', { class: 'story-count' });
  const sceneLine = h('ol', { class: 'story-scenes', 'aria-hidden': 'true' }, SCENES.map((name) => h('li', null, name)));
  const railDot = h('i', { class: 'story-rail-dot' });
  const railLabel = h('span', { class: 'story-rail-label' });
  const rail = h('div', { class: 'story-rail', role: 'slider', tabindex: '0', 'aria-label': 'Where you are in the story', 'aria-valuemin': '1' }, h('i', { class: 'story-rail-line' }), railDot, railLabel);
  const detail = h('div', { class: 'story-detail', hidden: true });
  const seg = (label, items, current, pick) => h('div', { class: 'story-seg', role: 'group', 'aria-label': label },
    items.map(([value, text]) => h('button', { type: 'button', 'aria-pressed': String(value === current()), 'data-value': value, onclick: () => pick(value) }, text)));
  const modeSeg = seg('What to show', [...(chapterItems.length ? [['chapters', 'Chapters']] : []), ['events', d.read_once ? 'Moments' : 'Events'], ['people', 'People']], () => state.mode, (value) => { state.mode = value; arrange(true); });
  const showSeg = anyStandout ? seg('How much to show', [['best', 'High points'], ['all', 'Everything']], () => state.show, (value) => { state.show = value; arrange(true); }) : null;
  const spanSeg = seg('Period', [['all', 'All time'], ['year', 'Last 12 months'], ...years.slice(0, 4).map((y) => [y, y])], () => state.span, (value) => { state.span = value; arrange(true); });
  const stage = h('section', { class: `story${work ? '' : ' is-life'}`, tabindex: '0', 'aria-label': `${d.title || d.id}: the story, oldest event on the left` },
    scene, thread, lanesBox, world,
    h('header', { class: 'story-hud' },
      h('div', { class: 'story-crumbs' }, h('a', { href: kit.href('cases') }, 'Storylines'), ' / ', h('a', { href: kit.href('case', d.id) }, 'the full account')),
      h('h1', null, d.title || d.id), countLine,
      h('div', { class: 'story-controls' }, modeSeg, showSeg, spanSeg)),
    sceneLine, rail,
    h('p', { class: 'story-hint' }, 'Scroll or drag to travel. Take hold of the thread and pull. Open any card.'),
    detail);
  ctx.root.append(stage);

  const sky = scenery(scene), string = filament(thread);
  let W = 0, H = 0, base = 0, raf = 0, last = 0, focus = -1, drag = null, sceneAt = -1;
  const max = () => Math.max(0, (shown.length - 1) * GAP);

  function fit() {
    const shell = document.querySelector('.shell'), bar = document.querySelector('.topbar');
    const left = shell ? shell.getBoundingClientRect().left : 0, top = bar ? bar.getBoundingClientRect().bottom : 0;
    Object.assign(stage.style, { left: `${left}px`, top: `${top}px` });
    W = Math.max(320, window.innerWidth - left); H = Math.max(420, window.innerHeight - top);
    const ratio = Math.min(2, window.devicePixelRatio || 1);
    base = Math.round(H * (state.mode === 'people' ? 0.5 : 0.56));
    sky.build(W, H, ratio); string.build(W, H, ratio, base);
  }

  // ---- cards
  function cover(j, box) {
    if (j.photos) return;
    j.photos = [];
    kit.api('photos', { since: j.from, until: j.to, limit: 6 }).then((out) => {
      j.photos = (out.items || []).filter((x) => x.kind === 'image' && x.path).slice(0, 6);
      if (!j.photos.length || !ctx.alive()) return;
      const img = h('img', { alt: '', loading: 'lazy', decoding: 'async', src: kit.thumb(j.photos[0].path, 480) });
      img.addEventListener('load', () => { box.classList.add('has-cover'); j.height = 0; });
      put(box, img, j.photos.length > 1 ? h('span', { class: 'scard-more' }, icon('photo'), fmtNum(j.photos.length)) : null);
    }, () => {});
  }
  const CHAPTER = { trip: 'A stay away', told: 'News you shared', thread: 'One conversation, carried on', subject: 'One subject' };
  const span = (a, b) => (a === b ? fmtDate(a) : `${fmtDate(a)} to ${fmtDate(b)}`);
  function chapterCard(j) {
    const c = j.chapter, box = h('div', { class: 'scard-cover' });
    const node = h('article', { class: `scard is-chapter lik-b${j.band}`, tabindex: '0', 'aria-label': `Chapter, ${span(c.start, c.end)}: ${c.title}` },
      h('div', { class: 'scard-slices', 'aria-hidden': 'true' }, [1, 2, 3, 4, 5].map((k) => { const slice = h('i'); slice.style.setProperty('--i', String(k)); return slice; })),
      h('div', { class: 'scard-face' }, box,
        h('div', { class: 'scard-body' },
          h('div', { class: 'scard-date' }, span(c.start, c.end), h('span', null, ` · ${fmtNum(j.members.length)} ${noun}s`)),
          h('h3', null, c.title || 'Untitled chapter'),
          c.words.length ? h('p', { class: 'scard-words' }, c.words.slice(0, 5).map((w) => h('span', null, w))) : null,
          h('div', { class: 'scard-foot' }, h('i', { class: 'scard-dot' }), c.place ? `near ${c.place}` : c.people.slice(0, 3).join(', ') + (c.n_people > 3 ? ` +${c.n_people - 3}` : '')))));
    node.addEventListener('keydown', (event) => { if (event.key === 'Enter') open(j); });
    cover(j, box);
    return node;
  }
  function openChapter(j) {
    const c = j.chapter;
    state.open = j;
    if (shown.includes(j)) state.target = clamp(shown.indexOf(j) * GAP, 0, max());
    put(detail, h('div', { class: `sdetail lik-b${j.band}`, role: 'dialog', 'aria-modal': 'true', 'aria-label': c.title },
      h('button', { type: 'button', class: 'sdetail-close', 'aria-label': 'Close', onclick: close }, '×'),
      (j.photos || []).length ? h('div', { class: 'sdetail-photos' }, j.photos.map((x) => h('a', { href: kit.href('day', String(x.at).slice(0, 10)), title: 'Everything on this day' },
        h('img', { alt: '', loading: 'lazy', src: kit.thumb(x.path, 640) })))) : null,
      h('div', { class: 'sdetail-date' }, span(c.start, c.end)),
      h('h2', null, c.title || 'Untitled chapter'),
      h('div', { class: 'sdetail-chips' }, h('span', { class: 'chip' }, CHAPTER[c.kind] || 'A chapter'), h('span', { class: 'chip' }, `${fmtNum(j.members.length)} ${noun}s`),
        c.place ? h('span', { class: 'chip' }, `near ${c.place}`) : null, c.people.slice(0, 4).map((name) => h('span', { class: 'chip' }, name))),
      c.words.length ? h('p', { class: 'scard-words is-open' }, c.words.map((w) => h('span', null, w))) : null,
      h('p', { class: 'sdetail-rests' }, 'Put together from the records, not by a model. These belong together because of ', c.why.join('; '), '.'),
      h('ol', { class: 'sdetail-members' }, j.members.map((m) => h('li', null,
        h('button', { type: 'button', onclick: () => open(m) }, h('time', null, fmtDate(m.when)), h('strong', null, m.ep.title || `Untitled ${noun}`),
          h('span', null, h('i', { class: `scard-dot lik-b${m.band}` }), m.word)))))));
    detail.hidden = false;
    requestAnimationFrame(() => detail.classList.add('on'));
    detail.querySelector('.sdetail-close').focus({ preventScroll: true });
  }
  function card(j) {
    if (j.chapter) return chapterCard(j);
    const ep = j.ep, box = h('div', { class: 'scard-cover' });
    const tile = j.mode === 'people';
    const node = h('article', { class: `scard lik-b${j.band}${j.verdict ? ` own-${j.verdict}` : ''}${tile ? ' is-tile' : ''}`, tabindex: '0', 'aria-label': `${fmtDate(j.when)}: ${ep.title}` },
      h('div', { class: 'scard-slices', 'aria-hidden': 'true' }, [1, 2, 3, 4, 5].map((k) => { const slice = h('i'); slice.style.setProperty('--i', String(k)); return slice; })),
      h('div', { class: 'scard-face' }, box,
        h('div', { class: 'scard-body' },
          h('div', { class: 'scard-date' }, fmtDate(j.when), tile ? null : h('span', null, ` · ${d.read_once ? (ep.category || 'moment') : (MODES[ep.mode] || MODES.unknown)}`)),
          h('h3', null, ep.title || 'Untitled event'),
          tile ? null : h('p', { class: 'scard-sum' }, firstSentences(ep.story || ep.summary, 150)),
          tile ? null : h('div', { class: 'scard-foot' }, h('i', { class: 'scard-dot' }), j.word,
            j.verdict ? h('span', { class: 'scard-own' }, j.verdict === 'yes' ? 'confirmed by you' : j.verdict === 'no' ? 'rejected by you' : 'partly right') : null))));
    node.addEventListener('keydown', (event) => { if (event.key === 'Enter') open(j); });
    cover(j, box);
    return node;
  }

  function arrange(reset) {
    shown = (state.mode === 'chapters' ? chapterView : state.show === 'best' ? all.filter(standout) : all).filter(inSpan);
    world.replaceChildren();
    for (const j of [...all, ...chapterItems]) { j.node = null; j.height = 0; j.mode = state.mode; }
    for (const part of [modeSeg, showSeg, spanSeg]) if (part) for (const b of part.children) b.setAttribute('aria-pressed', String(b.dataset.value === (part === modeSeg ? state.mode : part === showSeg ? state.show : state.span)));
    if (showSeg) showSeg.hidden = state.mode === 'chapters';
    stage.classList.toggle('is-people', state.mode === 'people');
    const chaptersShown = shown.filter((j) => j.chapter).length;
    put(countLine, !shown.length ? `No ${noun} falls in this period.`
      : state.mode === 'chapters' ? `${fmtNum(chaptersShown)} chapter${chaptersShown === 1 ? '' : 's'} and ${fmtNum(shown.length - chaptersShown)} ${noun}${shown.length - chaptersShown === 1 ? '' : 's'} on their own, ${fmtDate(shown[0].when)} to ${fmtDate(shown[shown.length - 1].to || shown[shown.length - 1].when)}`
        : `${fmtNum(shown.length)} ${state.show === 'best' && anyStandout ? 'high point' : noun}${shown.length === 1 ? '' : 's'}${state.show === 'best' && anyStandout ? ` of ${fmtNum(all.filter(inSpan).length)} ${noun}s` : ''}, ${fmtDate(shown[0].when)} to ${fmtDate(shown[shown.length - 1].when)}`,
      d.live ? ' · still being read' : '');
    rail.setAttribute('aria-valuemax', String(Math.max(1, shown.length)));
    if (reset) { state.target = state.scroll = 0; fit(); string.settle(base, 0); }
    placeLanes();
    history.replaceState(null, '', kit.href('story', d.id, { view: state.mode, show: state.show === 'all' && anyStandout ? 'all' : '', span: state.span === 'all' ? '' : state.span }));
  }

  const laneGap = () => clamp((H - 300) / Math.max(1, names.length), 70, 150);
  const laneY = (k) => (k - (names.length - 1) / 2) * laneGap();
  function placeLanes() {
    put(lanesBox, state.mode === 'people' ? names.map((name, k) => { const tag = h('span', null, name); tag.style.top = `${base + laneY(k)}px`; return tag; }) : null);
  }

  function frame(now) {
    raf = requestAnimationFrame(frame);
    const dt = Math.min(50, now - (last || now)); last = now;
    const before = state.scroll;
    state.scroll += (state.target - state.scroll) * (still.matches ? 1 : 1 - Math.exp(-dt / 130));
    if (Math.abs(state.target - state.scroll) < 0.05) state.scroll = state.target;
    if (!still.matches) string.step(base, state.scroll, clamp(state.scroll - before, -40, 40));
    const p = max() ? state.scroll / max() : 0;
    const at = sky.draw(p, still.matches ? 0 : now);
    if (at !== sceneAt) { sceneAt = at; [...sceneLine.children].forEach((li, i) => li.classList.toggle('on', i === at)); }

    const lanes = state.mode === 'people', nodes = [];
    let nearest = -1, best = 1e9;
    shown.forEach((j, i) => {
      const sx = W / 2 + i * GAP * (lanes ? 0.5 : 1) - state.scroll * (lanes ? 0.5 : 1);
      const off = Math.abs(sx - W / 2);
      if (off < best) { best = off; nearest = i; }
      if (sx < -GAP || sx > W + GAP) { if (j.node && j.node.isConnected) j.node.remove(); return; }
      if (!j.node) j.node = card(j);
      if (!j.node.isConnected) world.append(j.node);
      if (!j.height) j.height = j.node.offsetHeight;
      const fy = string.at(sx), up = lanes ? true : i % 2 === 0, width = lanes ? 150 : 268;
      // How far from the middle of the stage: beyond a certain reach a card folds away into its slices.
      const k = (sx - W / 2) / (W * 0.5), fold = still.matches ? 0 : ease(clamp((Math.abs(k) - 0.5) / 0.62, 0, 1)), dir = Math.sign(k) || 1;
      const lane = lanes ? laneY(j.lanes[0]) : 0;
      const top = lanes ? fy + lane - j.height / 2 : up ? fy - STEM - j.height : fy + STEM;
      j.node.style.transform = `translate3d(${(sx - width / 2).toFixed(1)}px, ${top.toFixed(1)}px, ${(-fold * 520).toFixed(0)}px) rotateY(${(dir * fold * -74).toFixed(1)}deg) scale(${(1 - fold * 0.2).toFixed(3)})`;
      j.node.style.opacity = (1 - fold ** 3.2).toFixed(3);
      j.node.style.setProperty('--face', (1 - fold ** 1.4).toFixed(3));
      j.node.style.setProperty('--fold', fold.toFixed(3));
      j.node.style.setProperty('--dir', String(dir));
      j.node.style.zIndex = String(1000 - Math.round(off));
      j.node.classList.toggle('is-focus', i === focus);
      if (!lanes) nodes.push({ x: sx, y: fy, to: up ? fy - STEM : fy + STEM, a: 1 - fold, focus: i === focus });
      else for (const lk of j.lanes) nodes.push({ x: sx, y: fy + laneY(lk), to: fy + laneY(lk), a: (1 - fold) * 0.8, focus: i === focus });
    });
    if (nearest !== focus) {
      focus = nearest;
      const j = shown[focus];
      railLabel.textContent = j ? fmtDate(j.when) : '';
      rail.setAttribute('aria-valuenow', String(focus + 1));
      rail.setAttribute('aria-valuetext', j ? `${fmtDate(j.when)}: ${j.ep.title}` : '');
    }
    railDot.style.left = railLabel.style.left = `${(p * 100).toFixed(2)}%`;
    string.draw(now, nodes, lanes ? names.map((_, k) => laneY(k)) : [], !lanes);
  }

  // ---- an opened card
  function open(j) {
    if (j.chapter) { openChapter(j); return; }
    const ep = j.ep, conf = ep.confidence || {};
    const story = String(ep.story || ep.summary || '').replace(/\s*\[[^\]]*\]/g, '').trim();
    const kinds = {};
    for (const line of ep.evidence || []) kinds[line.kind] = (kinds[line.kind] || 0) + 1;
    const said = { message: ['message', 'messages'], call: ['call', 'calls'], voicemail: ['voicemail', 'voicemails'], location: ['line of location history', 'lines of location history'], photos: ['photo', 'photos'], owner: ['note of yours', 'notes of yours'] };
    const hours = ep.hours && (ep.hours.low || ep.hours.high) ? `${ep.hours.low === ep.hours.high ? ep.hours.low : `${ep.hours.low}–${ep.hours.high}`} h` : '';
    state.open = j;
    if (shown.includes(j)) state.target = clamp(shown.indexOf(j) * GAP, 0, max());
    put(detail, h('div', { class: `sdetail lik-b${j.band}`, role: 'dialog', 'aria-modal': 'true', 'aria-label': ep.title },
      h('button', { type: 'button', class: 'sdetail-close', 'aria-label': 'Close', onclick: close }, '×'),
      (j.photos || []).length ? h('div', { class: 'sdetail-photos' }, j.photos.map((x) => h('a', { href: kit.href('day', String(x.at).slice(0, 10)), title: 'Everything on this day' },
        h('img', { alt: '', loading: 'lazy', src: kit.thumb(x.path, 640) })))) : null,
      h('div', { class: 'sdetail-date' }, (ep.work_dates || []).length ? ep.work_dates.map((x, i) => [i ? ', ' : '', fmtDate(x)]) : [fmtDate(ep.start), ep.end !== ep.start ? [' to ', fmtDate(ep.end)] : null]),
      h('h2', null, ep.title || 'Untitled event'),
      h('div', { class: 'sdetail-chips' },
        h('span', { class: 'chip lik' }, h('i', { class: 'scard-dot' }), conf.likelihood || 'Not graded'),
        d.read_once ? null : h('span', { class: 'chip' }, MODES[ep.mode] || MODES.unknown), ep.category ? h('span', { class: 'chip' }, ep.category) : null,
        ep.strength && ep.strength !== 'nice' ? h('span', { class: 'chip is-strong' }, ep.strength === 'milestone' ? 'A milestone' : 'A high point') : null,
        j.inChapter ? h('span', { class: 'chip' }, `Part of: ${j.inChapter.title}`) : null,
        hours ? h('span', { class: 'chip' }, hours) : null,
        j.verdict ? h('span', { class: `chip own-${j.verdict}` }, j.verdict === 'yes' ? 'Confirmed by you' : j.verdict === 'no' ? 'Rejected by you' : 'Partly right, you said') : null),
      story.split(/\n\s*\n/).map((para) => h('p', null, para)),
      h('p', { class: 'sdetail-rests' }, 'Rests on ', Object.entries(kinds).filter(([kind]) => said[kind]).map(([kind, n], i) => [i ? ', ' : '', `${fmtNum(n)} ${said[kind][n === 1 ? 0 : 1]}`]), '.'),
      h('div', { class: 'sdetail-actions' }, h('a', { class: 'sdetail-go', href: kit.href('case', d.id, { job: ep.id }) }, 'Read the full account and its evidence'))));
    detail.hidden = false;
    requestAnimationFrame(() => detail.classList.add('on'));
    detail.querySelector('.sdetail-close').focus({ preventScroll: true });
  }
  function close() {
    if (!state.open) return;
    const j = state.open;
    state.open = null;
    detail.classList.remove('on');
    setTimeout(() => { if (!state.open) { detail.hidden = true; detail.replaceChildren(); } }, 320);
    if (j.node) j.node.focus({ preventScroll: true });
  }
  detail.addEventListener('click', (event) => { if (event.target === detail) close(); });

  // ---- travelling
  let moved = false;
  const go = (index) => { state.target = clamp(index * GAP, 0, max()); };
  stage.addEventListener('wheel', (event) => {
    if (state.open) return;
    event.preventDefault();
    const delta = Math.abs(event.deltaX) > Math.abs(event.deltaY) ? event.deltaX : event.deltaY;
    state.target = clamp(state.target + delta * (event.deltaMode === 1 ? 32 : 1) * 1.15, 0, max());
  }, { passive: false });
  stage.addEventListener('pointerdown', (event) => {
    if (state.open || event.button !== 0 || event.target.closest('.story-hud, .story-rail, .story-detail')) return;
    const box = stage.getBoundingClientRect(), x = event.clientX - box.left, y = event.clientY - box.top;
    moved = false;
    if (state.mode === 'events' && Math.abs(y - string.at(x)) < 18 && !event.target.closest('.scard')) {
      string.grab(x, y); drag = { kind: 'string' };
    } else drag = { kind: 'pan', x: event.clientX, from: state.target, card: event.target.closest('.scard') };
    try { stage.setPointerCapture(event.pointerId); } catch { /* a pointer that cannot be captured still drags */ }
  });
  stage.addEventListener('pointermove', (event) => {
    const box = stage.getBoundingClientRect(), x = event.clientX - box.left, y = event.clientY - box.top;
    if (!drag) { stage.classList.toggle('near-thread', state.mode === 'events' && !event.target.closest('.scard, .story-hud, .story-rail') && Math.abs(y - string.at(x)) < 18); return; }
    if (drag.kind === 'string') { string.pull(y, base); moved = true; return; }
    const dx = event.clientX - drag.x;
    if (Math.abs(dx) > 4) moved = true;
    if (moved) state.target = state.scroll = clamp(drag.from - dx * (state.mode === 'people' ? 2 : 1), 0, max());
  });
  const drop = (event) => {
    if (!drag) return;
    if (drag.kind === 'string') string.release();
    else if (moved) state.target = clamp(Math.round(state.target / GAP) * GAP, 0, max());     // come to rest on a card
    else if (drag.card) { const j = shown.find((x) => x.node === drag.card); if (j) open(j); }   // a press that went nowhere is a click
    drag = null;
    try { stage.releasePointerCapture(event.pointerId); } catch { /* already released */ }
    setTimeout(() => { moved = false; }, 0);
  };
  stage.addEventListener('pointerup', drop);
  stage.addEventListener('pointercancel', drop);
  stage.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && state.open) { close(); return; }
    if (state.open || event.target.closest('button, a, input')) return;
    const at = Math.round(state.target / GAP);
    if (event.key === 'ArrowRight') go(at + 1);
    else if (event.key === 'ArrowLeft') go(at - 1);
    else if (event.key === 'Home') go(0);
    else if (event.key === 'End') go(shown.length - 1);
    else if (event.key === 'Enter' && shown[focus] && event.target === stage) open(shown[focus]);
    else return;
    event.preventDefault();
  });
  rail.addEventListener('pointerdown', (event) => {
    const box = rail.getBoundingClientRect();
    const seek = (e) => { state.target = clamp(Math.round(clamp((e.clientX - box.left) / box.width, 0, 1) * (shown.length - 1)) * GAP, 0, max()); };
    seek(event);
    const move = (e) => seek(e), up = () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); };
    window.addEventListener('pointermove', move); window.addEventListener('pointerup', up);
  });

  const onResize = () => { fit(); string.settle(base, state.scroll); placeLanes(); for (const j of all) j.height = 0; };
  window.addEventListener('resize', onResize);
  document.body.classList.add('in-story');
  ctx.onDispose(() => { cancelAnimationFrame(raf); window.removeEventListener('resize', onResize); document.body.classList.remove('in-story'); });

  arrange(true);
  // A story is told from its beginning; `at=end` arrives at the latest event instead.
  if (ctx.params.at === 'end') state.target = state.scroll = max();
  string.settle(base, state.scroll);
  raf = requestAnimationFrame(frame);
  stage.focus({ preventScroll: true });
}
