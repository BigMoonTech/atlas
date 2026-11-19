// A calendar heatmap: one cell per day, one row of weeks per year, newest year
// first. Colour is a single-hue ramp by that day's total activity (messages,
// calls and voicemails). Drawn on canvas; hover shows the counts, click picks
// the day.

import { h, put, fmtNum, fmtDay, onTheme, cssVar } from './ui.js';

const GAP = 3, LEFT = 28, TOP = 16;
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const pad = (n) => String(n).padStart(2, '0');
const iso = (y, m, d) => `${y}-${pad(m + 1)}-${pad(d)}`;

function levelsFor(totals) {
  const sorted = totals.filter((v) => v > 0).sort((a, b) => a - b);
  if (!sorted.length) return [1, 2, 3, 4];
  const q = (p) => sorted[Math.min(sorted.length - 1, Math.floor(p * sorted.length))];
  const cuts = [q(0.4), q(0.7), q(0.9), q(0.98)];
  for (let i = 1; i < cuts.length; i += 1) if (cuts[i] <= cuts[i - 1]) cuts[i] = cuts[i - 1] + 1;
  return cuts;  // level 1 below cuts[0], ... level 5 at or above cuts[3]
}

function roundRect(ctx, x, y, w, hgt, r) {
  ctx.beginPath();
  if (ctx.roundRect) ctx.roundRect(x, y, w, hgt, r); else ctx.rect(x, y, w, hgt);
}

/**
 * calendarHeatmap(host, days, opts)
 *   days   [[ 'YYYY-MM-DD', received, sent, calls, voicemails ], ...]
 *   opts   { onPick(date), selected: [from, to], showYears: 3 }
 * Returns a dispose function.
 */
export function calendarHeatmap(host, days, opts = {}) {
  if (!days.length) {
    host.replaceChildren(h('p', { class: 'muted' }, 'No dated activity yet.'));
    return () => {};
  }
  const byDay = new Map(days.map((d) => [d[0], d]));
  const total = (d) => d[1] + d[2] + d[3] + d[4];
  const cuts = levelsFor(days.map(total));
  const level = (v) => (v <= 0 ? 0 : v < cuts[0] ? 1 : v < cuts[1] ? 2 : v < cuts[2] ? 3 : v < cuts[3] ? 4 : 5);
  const firstYear = Number(days[0][0].slice(0, 4)), lastYear = Number(days[days.length - 1][0].slice(0, 4));
  const years = [];
  const yearTotals = new Map();
  for (const d of days) { const y = Number(d[0].slice(0, 4)); yearTotals.set(y, (yearTotals.get(y) || 0) + total(d)); }
  for (let y = lastYear; y >= firstYear; y -= 1) if (yearTotals.get(y)) years.push(y);  // years with nothing are skipped
  let shown = Math.min(years.length, opts.showYears || 3);
  if (opts.selected) shown = Math.max(shown, years.findIndex((y) => y <= Number(opts.selected[0].slice(0, 4))) + 1);
  shown = Math.max(1, Math.min(years.length, shown));

  const tip = h('div', { class: 'tip hidden', role: 'status' });
  const scroll = h('div', { class: 'heat-scroll' });
  const more = h('button', { type: 'button' });
  const jump = h('input', { type: 'date', 'aria-label': 'Open a day', min: days[0][0], max: days[days.length - 1][0] });
  const foot = h('div', { class: 'heat-foot' },
    h('ul', { class: 'legend', 'aria-label': 'Colour scale: activity per day' }, h('li', null, 'Less'),
      [0, 1, 2, 3, 4, 5].map((n) => h('li', null, h('span', { class: `swatch h${n}` }))), h('li', null, 'More')),
    more,
    opts.onPick ? h('form', { onsubmit: (event) => { event.preventDefault(); if (jump.value) opts.onPick(jump.value); } }, jump, h('button', { type: 'submit' }, 'Open day')) : null);
  const root = h('div', { class: 'heat' }, scroll, tip, foot);
  host.replaceChildren(root);

  let cell = 12, colors = [], ink = '', accent = '';
  const drawn = [];  // {canvas, year, startDow, daysInYear}

  function readColors() {
    colors = [0, 1, 2, 3, 4, 5].map((n) => cssVar(root, `--h${n}`));
    ink = cssVar(root, '--ink-3'); accent = cssVar(root, '--warm');
  }

  function drawYear(entry, hover) {
    const { canvas, year, startDow, daysInYear } = entry;
    const ratio = window.devicePixelRatio || 1;
    const step = cell + GAP;
    const width = LEFT + 53 * step + 2, height = TOP + 7 * step;
    if (canvas.width !== Math.round(width * ratio)) {
      canvas.width = Math.round(width * ratio); canvas.height = Math.round(height * ratio);
      canvas.style.width = `${width}px`; canvas.style.height = `${height}px`;
    }
    const ctx = canvas.getContext('2d');
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    ctx.font = `10px ${cssVar(root, '--mono') || 'monospace'}`; ctx.fillStyle = ink; ctx.textBaseline = 'middle';
    ['Mon', 'Wed', 'Fri'].forEach((name, i) => ctx.fillText(name, 0, TOP + (1 + i * 2) * step + cell / 2));
    ctx.textBaseline = 'alphabetic';
    for (let m = 0; m < 12; m += 1) {
      const dayIndex = Math.round((Date.UTC(year, m, 1) - Date.UTC(year, 0, 1)) / 86400000);
      ctx.fillText(MONTHS[m], LEFT + Math.floor((dayIndex + startDow) / 7) * step, 10);
    }
    const sel = opts.selected;
    for (let i = 0; i < daysInYear; i += 1) {
      const date = new Date(Date.UTC(year, 0, 1 + i));
      const key = iso(year, date.getUTCMonth(), date.getUTCDate());
      const record = byDay.get(key);
      const x = LEFT + Math.floor((i + startDow) / 7) * step, y = TOP + ((i + startDow) % 7) * step;
      ctx.fillStyle = colors[record ? level(total(record)) : 0];
      roundRect(ctx, x, y, cell, cell, Math.min(3, cell / 4)); ctx.fill();
      if ((sel && key >= sel[0] && key <= sel[1]) || key === hover) {
        ctx.strokeStyle = accent; ctx.lineWidth = 1.5;
        roundRect(ctx, x - 1, y - 1, cell + 2, cell + 2, Math.min(4, cell / 3)); ctx.stroke();
      }
    }
  }

  function dateAt(entry, event) {
    const box = entry.canvas.getBoundingClientRect();
    const step = cell + GAP;
    const col = Math.floor((event.clientX - box.left - LEFT) / step), row = Math.floor((event.clientY - box.top - TOP) / step);
    if (col < 0 || row < 0 || row > 6) return null;
    const i = col * 7 + row - entry.startDow;
    if (i < 0 || i >= entry.daysInYear) return null;
    const date = new Date(Date.UTC(entry.year, 0, 1 + i));
    return iso(entry.year, date.getUTCMonth(), date.getUTCDate());
  }

  function build() {
    const available = Math.max(200, host.clientWidth - 76 - LEFT - 4);
    cell = Math.max(7, Math.min(14, Math.floor(available / 53) - GAP));
    readColors();
    drawn.length = 0;
    scroll.replaceChildren(...years.slice(0, shown).map((year) => {
      const canvas = h('canvas', { role: 'img', 'aria-label': `Activity by day in ${year}: ${fmtNum(yearTotals.get(year) || 0)} messages, calls and voicemails` });
      const entry = { canvas, year, startDow: new Date(Date.UTC(year, 0, 1)).getUTCDay(),
        daysInYear: Math.round((Date.UTC(year + 1, 0, 1) - Date.UTC(year, 0, 1)) / 86400000) };
      drawn.push(entry);
      let last = null;
      canvas.addEventListener('pointermove', (event) => {
        const key = dateAt(entry, event);
        if (key !== last) { last = key; drawYear(entry, key); }
        if (!key) { tip.classList.add('hidden'); return; }
        const r = byDay.get(key) || [key, 0, 0, 0, 0];
        put(tip, h('strong', null, fmtDay(key)),
          total(r) ? [
            h('div', { class: 'row' }, 'Received', h('span', { class: 'v' }, fmtNum(r[1]))),
            h('div', { class: 'row' }, 'Sent', h('span', { class: 'v' }, fmtNum(r[2]))),
            h('div', { class: 'row' }, 'Calls', h('span', { class: 'v' }, fmtNum(r[3]))),
            h('div', { class: 'row' }, 'Voicemails', h('span', { class: 'v' }, fmtNum(r[4]))),
          ] : h('div', { class: 'row' }, 'Nothing recorded'));
        tip.classList.remove('hidden');
        const rootBox = root.getBoundingClientRect();
        const x = event.clientX - rootBox.left, y = event.clientY - rootBox.top;
        tip.style.left = `${Math.max(0, Math.min(rootBox.width - tip.offsetWidth, x + 14))}px`;
        tip.style.top = `${Math.max(0, y - tip.offsetHeight - 12)}px`;
      });
      canvas.addEventListener('pointerleave', () => { last = null; drawYear(entry, null); tip.classList.add('hidden'); });
      if (opts.onPick) canvas.addEventListener('click', (event) => { const key = dateAt(entry, event); if (key) opts.onPick(key); });
      drawYear(entry, null);
      return h('div', { class: 'heat-year' },
        h('div', { class: 'yr' }, h('b', null, String(year)), h('span', null, fmtNum(yearTotals.get(year) || 0))), canvas);
    }));
    more.classList.toggle('hidden', years.length <= (opts.showYears || 3));
    more.textContent = shown < years.length ? `Show all ${years.length} years` : 'Show fewer years';
  }

  more.addEventListener('click', () => { shown = shown < years.length ? years.length : Math.min(years.length, opts.showYears || 3); build(); });
  build();
  let width = host.clientWidth;
  const observer = new ResizeObserver(() => { if (Math.abs(host.clientWidth - width) > 8) { width = host.clientWidth; build(); } });
  observer.observe(host);
  const offTheme = onTheme(() => { readColors(); drawn.forEach((entry) => drawYear(entry, null)); });
  return () => { observer.disconnect(); offTheme(); };
}
