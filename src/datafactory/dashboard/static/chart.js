// Monthly activity as stacked columns, drawn as inline SVG.
//
// Two panels share one month axis because the measures differ by an order of
// magnitude (messages vs calls): small multiples, never a second y-axis.
// Each panel has a legend, a hover tooltip and a table view of the same data.

import { h, s, put, fmtNum, fmtCompact, fmtMonthLong, fmtMon } from './ui.js';

export const PANELS = [
  { title: 'Messages per month', series: [
    { key: 'msg_in', label: 'Received', cls: 's1' },
    { key: 'msg_out', label: 'Sent', cls: 's2' },
  ] },
  { title: 'Calls and voicemails per month', series: [
    { key: 'calls', label: 'Calls', cls: 's3' },
    { key: 'voicemails', label: 'Voicemails', cls: 's4' },
  ] },
];

const MAX_MONTHS = 1200;
const MARGIN = { left: 44, right: 10, top: 8, bottom: 24 };

function nextMonth(month) {
  let [y, m] = month.split('-').map(Number);
  m += 1;
  if (m > 12) { m = 1; y += 1; }
  return `${y}-${String(m).padStart(2, '0')}`;
}

/** Every month from the first to the last with data, gaps filled with zeros. */
export function fillMonths(rows) {
  if (!rows.length) return [];
  const byMonth = new Map(rows.map((r) => [r.month, r]));
  const sorted = [...byMonth.keys()].sort();
  const out = [];
  for (let m = sorted[0]; m <= sorted[sorted.length - 1] && out.length < MAX_MONTHS; m = nextMonth(m)) {
    out.push(byMonth.get(m) || { month: m, msg_in: 0, msg_out: 0, calls: 0, voicemails: 0 });
  }
  return out;
}

function niceTicks(max) {
  if (max <= 0) return [0, 1];
  const rough = max / 3;
  const pow = 10 ** Math.floor(Math.log10(rough));
  const step = Math.max(1, [1, 2, 5, 10].map((k) => k * pow).find((v) => v >= rough));
  const ticks = [];
  for (let v = 0; v < max + step; v += step) ticks.push(v);
  return ticks;
}

function topRounded(x, y, w, height, r) {
  const k = Math.max(0, Math.min(r, w / 2, height));
  return `M${x},${y + height}V${y + k}Q${x},${y} ${x + k},${y}H${x + w - k}Q${x + w},${y} ${x + w},${y + k}V${y + height}Z`;
}

function drawPanel(panel, months, width, opts) {
  const height = opts.height || 150;
  const band = (width - MARGIN.left - MARGIN.right) / months.length;
  const plotH = height - MARGIN.top - MARGIN.bottom;
  const baseY = MARGIN.top + plotH;
  const totals = months.map((m) => panel.series.reduce((sum, sr) => sum + (m[sr.key] || 0), 0));
  const ticks = niceTicks(Math.max(...totals, 0));
  const top = ticks[ticks.length - 1];
  const yOf = (v) => baseY - (v / top) * plotH;
  const svg = s('svg', { width, height, viewBox: `0 0 ${width} ${height}`, role: 'img', 'aria-label': panel.title });

  const selected = opts.selected || null;
  months.forEach((m, i) => {
    if (selected && m.month >= selected[0] && m.month <= selected[1]) {
      svg.append(s('rect', { class: 'band-on', x: MARGIN.left + i * band, y: MARGIN.top, width: band, height: plotH }));
    }
  });
  const hover = s('rect', { class: 'band-hover', x: 0, y: MARGIN.top, width: band, height: plotH, visibility: 'hidden' });
  svg.append(hover);

  for (const tick of ticks) {
    const y = Math.round(yOf(tick)) + 0.5;
    svg.append(s('line', { class: tick === 0 ? 'base' : 'grid', x1: MARGIN.left, x2: width - MARGIN.right, y1: y, y2: y }));
    svg.append(s('text', { x: MARGIN.left - 6, y: y + 4, 'text-anchor': 'end' }, top >= 10000 ? fmtCompact(tick) : fmtNum(tick)));
  }

  // Month axis: years at each January, month names too when there is room.
  const yearEvery = [1, 2, 5, 10].find((k) => band * 12 * k >= 40) || 20;
  months.forEach((m, i) => {
    const [year, mon] = m.month.split('-');
    const x = MARGIN.left + i * band;
    const january = mon === '01';
    if (january) svg.append(s('line', { class: 'base', x1: x + 0.5, x2: x + 0.5, y1: baseY, y2: baseY + 4 }));
    const roomBeforeNextYear = band * (13 - Number(mon));
    if ((january && Number(year) % yearEvery === 0) || (i === 0 && !january && roomBeforeNextYear >= 34)) {
      svg.append(s('text', { x: x + 3, y: height - 2 }, year));
    }
    if (band >= 30) svg.append(s('text', { x: x + band / 2, y: baseY + 11, 'text-anchor': 'middle' }, fmtMon(m.month)));
  });

  const gap = band >= 8 ? 2 : band >= 4 ? 1 : 0;
  const barW = Math.min(24, Math.max(1, band - gap));
  months.forEach((m, i) => {
    const x = MARGIN.left + i * band + (band - barW) / 2;
    let y = baseY;
    const live = panel.series.filter((sr) => (m[sr.key] || 0) > 0);
    live.forEach((sr, n) => {
      const full = Math.max(1.5, (m[sr.key] / top) * plotH);
      const isTop = n === live.length - 1;
      const seam = n > 0 && full > 4 ? Math.min(2, gap || 1) : 0;  // surface gap between stacked segments
      const segH = full - seam;
      y -= full;
      svg.append(isTop
        ? s('path', { class: `fill-${sr.cls}`, d: topRounded(x, y, barW, segH, barW >= 8 ? 4 : 1) })
        : s('rect', { class: `fill-${sr.cls}`, x, y, width: barW, height: segH }));
    });
  });

  return { svg, hover, band };
}

/**
 * Render the activity panels into `host`.
 *   rows      [{month: 'YYYY-MM', msg_in, msg_out, calls, voicemails}]
 *   opts      {height, selected: ['YYYY-MM', 'YYYY-MM'], onPick(month), minBand}
 * Returns a function that removes the resize observer.
 */
export function activityCharts(host, rows, opts = {}) {
  const months = fillMonths(rows);
  if (!months.length) {
    host.replaceChildren(h('p', { class: 'state' }, 'No dated activity to chart.'));
    return () => {};
  }
  const minBand = opts.minBand || 5;
  const wraps = PANELS.map((panel) => {
    const scroll = h('div', { class: 'chart-scroll' });
    const tip = h('div', { class: 'tip hidden', role: 'status' });
    const wrap = h('div', { class: 'chart' + (opts.onPick ? ' pickable' : '') },
      h('div', { class: 'chart-head' },
        h('h3', null, panel.title),
        h('ul', { class: 'legend' }, panel.series.map((sr) => h('li', null, h('span', { class: `swatch ${sr.cls}` }), sr.label)))),
      scroll, tip);
    return { panel, wrap, scroll, tip };
  });

  const table = h('details', { class: 'as-table' },
    h('summary', null, 'Show these numbers as a table'),
    h('div', { class: 'table-wrap' },
      h('table', null,
        h('thead', null, h('tr', null, h('th', null, 'Month'),
          PANELS.flatMap((p) => p.series).map((sr) => h('th', { class: 'num' }, sr.label)))),
        h('tbody', null, [...months].reverse().map((m) => h('tr', null, h('td', null, fmtMonthLong(m.month)),
          PANELS.flatMap((p) => p.series).map((sr) => h('td', { class: 'num' }, fmtNum(m[sr.key] || 0)))))))));

  host.replaceChildren(...wraps.map((w) => w.wrap), table);

  let lastWidth = 0;
  function draw() {
    const available = Math.floor(host.clientWidth);
    if (!available || available === lastWidth) return;
    lastWidth = available;
    const width = Math.max(available, MARGIN.left + MARGIN.right + months.length * minBand);
    for (const w of wraps) {
      const { svg, hover, band } = drawPanel(w.panel, months, width, opts);
      const indexAt = (event) => {
        const box = svg.getBoundingClientRect();
        const i = Math.floor((event.clientX - box.left - MARGIN.left) / band);
        return i >= 0 && i < months.length ? i : -1;
      };
      svg.addEventListener('pointermove', (event) => {
        const i = indexAt(event);
        if (i < 0) { hover.setAttribute('visibility', 'hidden'); w.tip.classList.add('hidden'); return; }
        const m = months[i];
        hover.setAttribute('x', MARGIN.left + i * band);
        hover.setAttribute('visibility', 'visible');
        const total = w.panel.series.reduce((sum, sr) => sum + (m[sr.key] || 0), 0);
        put(w.tip,
          h('strong', null, fmtMonthLong(m.month)),
          w.panel.series.map((sr) => h('div', { class: 'row' }, h('span', { class: `swatch ${sr.cls}` }), sr.label,
            h('span', { class: 'v' }, fmtNum(m[sr.key] || 0)))),
          h('div', { class: 'row muted' }, 'Total', h('span', { class: 'v' }, fmtNum(total))),
          opts.onPick ? h('div', { class: 'muted small' }, 'Click to show this month') : null);
        w.tip.classList.remove('hidden');
        const wrapBox = w.wrap.getBoundingClientRect();
        const x = event.clientX - wrapBox.left;
        const tipW = w.tip.offsetWidth;
        w.tip.style.left = `${Math.max(0, Math.min(wrapBox.width - tipW, x + (x + tipW + 24 > wrapBox.width ? -tipW - 14 : 14)))}px`;
        w.tip.style.top = `${w.scroll.offsetTop + 4}px`;
      });
      svg.addEventListener('pointerleave', () => { hover.setAttribute('visibility', 'hidden'); w.tip.classList.add('hidden'); });
      if (opts.onPick) {
        svg.addEventListener('click', (event) => { const i = indexAt(event); if (i >= 0) opts.onPick(months[i].month); });
      }
      w.scroll.replaceChildren(svg);
      if (width > available) w.scroll.scrollLeft = width;  // start at the most recent months
    }
  }

  draw();
  const observer = new ResizeObserver(() => draw());
  observer.observe(host);
  return () => observer.disconnect();
}
