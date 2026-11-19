// Cases: the factory's dated, evidence-backed account of the work done for a set of people.
//
// Two separate statements are made about every job, and this page never merges them:
//   likelihood      how likely it is that the work happened as described (seven fixed words;
//                   the score behind the word is a rubric, not a measured probability)
//   evidence grade  how strong and independent the records behind it are (A, B or C)
// The owner's own verdict outranks both. It is recorded with the buttons at the foot of
// each event (or `factory story confirm` in a terminal) and is the only thing this page writes.
//
// Record text is untrusted and only ever reaches the page as text nodes (see ui.js).

import { h, s, put, icon, fmtNum, fmtDate, fmtDay, fmtMon, fmtMonth, debounce, emptyState } from './ui.js';

// --------------------------------------------------------------- vocabulary --

/** ICD 203 estimative words, weakest first: the index is the "band" (0-6) used for colour and order. */
const WORDS = ['Almost no chance', 'Very unlikely', 'Unlikely', 'Roughly even chance', 'Likely', 'Very likely', 'Almost certain'];
const FLOORS = [0, 5, 20, 45, 55, 80, 95];
const SLUGS = WORDS.map((word) => word.toLowerCase().replace(/\s+/g, '-'));

const MODES = {
  onsite: { label: 'On site', glyph: 'site', shape: 'circle', key: 'on site' },
  at_home: { label: 'At your place', glyph: 'home', shape: 'square', key: 'at your place or remote' },
  remote: { label: 'Remote', glyph: 'remote', shape: 'square', key: 'at your place or remote' },
  mixed: { label: 'On site and remote', glyph: 'mixed', shape: 'diamond', key: 'on site and remote' },
  unknown: { label: 'Place not on record', glyph: 'unknown', shape: 'ring', key: 'place not on record' },
};
const GRADES = {
  A: { bars: 3, text: 'Several independent kinds of record agree' },
  B: { bars: 2, text: 'At least two kinds of record agree' },
  C: { bars: 1, text: 'One kind of record, or very little' },
};
// A moment is a reading of how a conversation felt, so its grade counts the lines that carry the feeling.
const MOMENT_GRADES = {
  A: { bars: 3, text: 'Four or more lines carry it, and both of you speak' },
  B: { bars: 2, text: 'At least two lines of the conversation carry it' },
  C: { bars: 1, text: 'It rests on a single line' },
};
const KINDS = {
  location: ['pin', 'Location'], message: ['chat', 'Message'], call: ['phone', 'Call'],
  voicemail: ['voicemail', 'Voicemail'], photos: ['photo', 'Photos'], context: ['chat', 'Context'],
  owner: ['user', 'Your own word'],
};
const KIND_WORDS = { location: 'location history', message: 'messages', call: 'calls', voicemail: 'voicemail', photos: 'photos', owner: 'your own word' };
const FITS = {
  strong: { label: 'Found', glyph: 'check' },
  partial: { label: 'Partly', glyph: 'half' },
  none: { label: 'Not found', glyph: 'cross' },
};
const OWNER = {
  yes: { label: 'You confirmed this', glyph: 'check', short: 'confirmed by you' },
  no: { label: 'You rejected this', glyph: 'cross', short: 'rejected by you' },
  partly: { label: 'You said this is partly right', glyph: 'half', short: 'partly right, you said' },
};
const CLAIMS = {
  supported: { label: 'Supported', glyph: 'check' },
  partly: { label: 'Partly', glyph: 'half' },
  unsupported: { label: 'Not supported', glyph: 'cross' },
};
const HAPPENED = {
  yes: 'yes, a record shows it done, handed back or acknowledged',
  probably: 'probably: arranged, and nothing contradicts it',
  unclear: 'unclear: the records only show it being asked about',
  no: 'no, the records point the other way',
};
const SORTS = {
  date: { label: 'Date', desc: 'newest first', asc: 'oldest first' },
  likelihood: { label: 'Likelihood', desc: 'most likely first', asc: 'least likely first' },
  hours: { label: 'Hours', desc: 'longest first', asc: 'shortest first' },
};

const GLYPHS = {
  case: [['rect', { x: 3, y: 7, width: 18, height: 13, rx: 2 }], ['path', { d: 'M9 7V5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2M3 13h18' }]],
  site: [['path', { d: 'M4 21V6l8-3v18M12 9l8 3v9M2 21h20M8 9v.4M8 13v.4M8 17v.4M16 15v.4M16 18v.4' }]],
  home: [['path', { d: 'M3 11.5L12 4l9 7.5M5.5 10v10h13V10M10 20v-5.5h4V20' }]],
  remote: [['rect', { x: 3, y: 4, width: 18, height: 12, rx: 2 }], ['path', { d: 'M8 20h8M12 16v4' }]],
  mixed: [['path', { d: 'M4 8h14l-3-3M20 16H6l3 3' }]],
  unknown: [['circle', { cx: 12, cy: 12, r: 8.5 }], ['path', { d: 'M9.6 9.6a2.5 2.5 0 1 1 3.5 2.3c-.7.3-1.1.8-1.1 1.6M12 16.7v.3' }]],
  check: [['path', { d: 'M5 12.5l4.5 4.5L19 7.5' }]],
  cross: [['path', { d: 'M6.5 6.5l11 11M17.5 6.5l-11 11' }]],
  half: [['circle', { cx: 12, cy: 12, r: 8 }], ['path', { d: 'M12 4a8 8 0 0 0 0 16z', class: 'fill' }]],
};

function glyph(name, cls) {
  return s('svg', { class: `ic${cls ? ` ${cls}` : ''}`, viewBox: '0 0 24 24', 'aria-hidden': 'true' },
    (GLYPHS[name] || []).map(([tag, attrs]) => s(tag, attrs)));
}

// ------------------------------------------------------------------ helpers --

const ISO = /^\d{4}-\d{2}-\d{2}$/;
const DAY_MS = 864e5;
const isDate = (text) => typeof text === 'string' && ISO.test(text);
const dayNum = (iso) => { const [y, m, d] = iso.split('-').map(Number); return Math.round(Date.UTC(y, m - 1, d) / DAY_MS); };
const isoOf = (n) => new Date(n * DAY_MS).toISOString().slice(0, 10);
const r1 = (v) => Math.round(v * 10) / 10;
const plural = (n, word, many) => `${fmtNum(n)} ${Number(n) === 1 ? word : (many || `${word}s`)}`;
const trimNum = (n, places) => String(Math.round(Number(n) * 10 ** places) / 10 ** places);
const clip = (text, most) => { const t = String(text || ''); return t.length > most ? `${t.slice(0, most)}…` : t; };
const unique = (list) => [...new Set((list || []).map((x) => String(x || '').trim()).filter(Boolean))];
const calm = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;
const code = (text) => h('code', { class: 'cmd' }, text);
const dateTime = (iso, long) => h('time', { datetime: iso }, long ? fmtDay(iso) : fmtDate(iso));

function bandOf(confidence) {
  const c = confidence || {};
  const at = WORDS.indexOf(c.likelihood);
  if (at >= 0) return at;
  const score = Number(c.score) || 0;
  let band = 0;
  FLOORS.forEach((floor, i) => { if (score >= floor) band = i; });
  return band;
}

function hoursRange(low, high) {
  const lo = Number(low) || 0, hi = Number(high) || 0;
  if (!lo && !hi) return '';
  return lo === hi ? `${trimNum(lo, 2)} h` : `${trimNum(Math.min(lo, hi), 2)}–${trimNum(Math.max(lo, hi), 2)} h`;
}

function periodText(since, until) {
  if (isDate(since) && isDate(until)) return `${fmtDate(since)} to ${fmtDate(until)}`;
  if (isDate(since)) return `since ${fmtDate(since)}`;
  if (isDate(until)) return `up to ${fmtDate(until)}`;
  return 'all records';
}

/** "2026-11-10T21:40:05+00:00" as "10 Nov 2026, 21:40 UTC": the zone is stated, never guessed. */
function stamp(iso) {
  const text = String(iso || '');
  if (!fmtDate(text)) return '';
  const clock = /[T ](\d\d:\d\d)/.exec(text);
  const utc = /(?:Z|[+-]00:?00)$/.test(text);
  return `${fmtDate(text)}${clock ? `, ${clock[1]}${utc ? ' UTC' : ''}` : ''}`;
}

function likSwatch(band) { return h('span', { class: `swatch lik lik-b${band}`, 'aria-hidden': 'true' }); }

/** Seven pips, filled up to the band: the word's rank on the scale, readable without colour. */
function ladder(band) {
  return h('span', { class: 'ladder', 'aria-hidden': 'true' }, WORDS.map((_, i) => h('i', { class: i <= band ? 'on' : null })));
}

// ------------------------------------------------------------ list of cases --

function setupSteps() {
  const step = (text, command) => h('li', null, h('span', null, text), code(command));
  return h('ol', { class: 'case-steps' },
    step('Name the people and the period. Add --about to say who they are to you, and --kind for what the story is about.',
      'factory story add office-it --kind work --title "IT work for the office" --who dana --who kai --since 2026-01-01'),
    step('Add each event you remember, in your own words. Optional; repeat as often as you like.',
      'factory story remember office-it Set up the new office computer on site'),
    step('Let the model on this machine read the records and write the account.',
      'factory story run office-it'));
}

function caseCard(c, kit) {
  const people = c.people || [];
  const head = h('div', { class: 'card-head' },
    h('h3', { class: 'case-title' }, glyph('case'), c.ready ? h('a', { href: kit.href('case', c.id) }, c.title) : h('span', null, c.title)),
    h('span', { class: 'muted small right mono' }, c.id));
  const who = h('ul', { class: 'chips', 'aria-label': 'People in this storyline' },
    c.everyone ? h('li', { class: 'chip' }, 'Everyone you talk to') : null,
    people.slice(0, 8).map((name) => h('li', { class: 'chip' }, name)),
    people.length > 8 ? h('li', { class: 'chip' }, `+${people.length - 8} more`) : null);
  const period = h('div', { class: 'case-period mono' }, periodText(c.since, c.until));
  if (!c.ready) {
    return h('article', { class: 'card case-card pending' }, head, period,
      c.reading ? h('p', { class: 'case-pending case-reading' }, 'Being read right now.')
        : h('p', { class: 'case-pending' }, h('strong', null, 'Not read yet. '), 'The model on this machine reads it day by day.'),
      c.remembered ? h('p', { class: 'muted small' }, `${plural(c.remembered, 'remembered job')} waiting to be matched.`) : null,
      h('div', { class: 'case-foot' },
        h('span', { class: 'muted small' }, 'Or in a terminal: ', code(`factory story run ${c.id}`)),
        h('a', { class: 'button', href: kit.href('reading', c.id) }, c.reading ? 'Watch it being read' : 'Begin reading')));
  }
  const tally = (c.likelihoods || []).filter((x) => x.n > 0);
  const bar = h('div', { class: 'lik-bar', role: 'img', 'aria-label': `Events by likelihood: ${tally.map((x) => `${x.n} ${x.word}`).join(', ') || 'none'}` },
    tally.map((x) => { const seg = h('i', { class: `lik-b${bandOf({ likelihood: x.word })}` }); seg.style.flexGrow = String(x.n); return seg; }));
  const fact = (value, label) => h('div', null, h('b', { class: 'num' }, value), h('span', null, label));
  return h('article', { class: 'card case-card' }, head, period, people.length ? who : null,
    h('div', { class: 'case-facts' },
      fact(fmtNum(c.episodes), c.episodes === 1 ? 'event found' : 'events found'),
      c.remembered ? fact(`${fmtNum(c.remembered_found)} of ${fmtNum(c.remembered)}`, 'events you remember, found') : null,
      fact(fmtNum(c.days_read), c.days_read === 1 ? 'day read' : 'days read')),
    tally.length ? [bar, h('ul', { class: 'legend case-tally' }, tally.map((x) => h('li', null, likSwatch(bandOf({ likelihood: x.word })),
      h('span', { class: 'num' }, fmtNum(x.n)), x.word)))] : h('p', { class: 'muted small' }, 'No work was found in the records read.'),
    h('div', { class: 'case-foot' },
      h('span', { class: 'muted small' }, 'Last read ', h('time', { datetime: c.generated_at || null }, stamp(c.generated_at) || 'at an unknown time')),
      h('a', { class: 'button', href: kit.href('case', c.id) }, 'Open the account')));
}

/** Route #/cases: every case as a card. */
export async function casesView(ctx, kit) {
  kit.setTitle('Storylines');
  const box = h('div', { class: 'cases-page' });
  ctx.root.append(
    h('div', { class: 'head' }, h('h1', null, 'Storylines'),
      h('div', { class: 'sub' }, 'A storyline is a dated account of what happened with a set of people, or of where you went: work, life, travel and more. The model on this machine reads the records day by day, every statement is tied to numbered evidence lines, and a fixed rubric says how far to trust each event.')),
    h('div', { class: 'story-new' },
      h('a', { class: 'story-enter', href: kit.href('build') }, glyph('case'), 'Start a new story'),
      h('span', { class: 'muted small' }, 'A few questions, then the reading begins. Nothing leaves this machine.')),
    box);
  await kit.load(ctx, box, async () => {
    const list = (await kit.api('cases')).cases || [];
    if (!list.length) {
      return [emptyState('No storylines yet', 'Start one above: a few questions, then the reading begins.', 'inbox'),
        h('details', { class: 'more' }, h('summary', null, 'Or set one up from a terminal'), h('section', { class: 'card' }, setupSteps()))];
    }
    return [h('div', { class: 'case-grid' }, list.map((c) => caseCard(c, kit))),
      h('details', { class: 'more' }, h('summary', null, 'Set one up from a terminal instead'), h('section', { class: 'card' }, setupSteps()))];
  }, 'list');
}

// ----------------------------------------------------------------- timeline --

function shapeNode(shape, x, y) {
  if (shape === 'square') return s('rect', { class: 'tl-shape', x: r1(x - 5.5), y: r1(y - 5.5), width: 11, height: 11, rx: 2 });
  if (shape === 'diamond') return s('path', { class: 'tl-shape', d: `M${r1(x)},${r1(y - 7)}L${r1(x + 7)},${r1(y)}L${r1(x)},${r1(y + 7)}L${r1(x - 7)},${r1(y)}Z` });
  if (shape === 'ring') return s('circle', { class: 'tl-shape hollow', cx: r1(x), cy: r1(y), r: 5 });
  return s('circle', { class: 'tl-shape', cx: r1(x), cy: r1(y), r: 6 });
}

/**
 * Where location history exists, from location_coverage:
 *   runs  [[first day, last day], …] of consecutive covered days, when the account lists them (dates[])
 *   span  [first, last] covered day, which says nothing about the days in between
 *   days  how many days are covered
 */
function coverageOf(d) {
  const cov = d.location_coverage || {};
  const span = isDate(cov.first) && isDate(cov.last) ? [dayNum(cov.first), dayNum(cov.last)] : null;
  const listed = Array.isArray(cov.dates) ? [...new Set(cov.dates.filter(isDate).map(dayNum))].sort((a, b) => a - b) : [];
  const runs = [];
  for (const n of listed) {
    const run = runs[runs.length - 1];
    if (run && n === run[1] + 1) run[1] = n; else runs.push([n, n]);
  }
  const days = runs.length ? listed.length : Number(cov.days) || 0;
  // No list, but as many covered days as the span is long: then every day in it is covered.
  if (!runs.length && span && days >= span[1] - span[0] + 1) runs.push(span);
  return { runs: runs.length ? runs : null, span, days };
}

const keyIcon = (node) => s('svg', { class: 'tl-key', viewBox: '0 0 18 18', width: 18, height: 18, 'aria-hidden': 'true' }, node);

/**
 * A strip across the case period: one mark per job at its work date(s), or a
 * dashed outline over the days it was discussed when no work date is on record.
 * Colour is the likelihood band, shape is how the work was done. Each day the
 * model read that has location history is shaded (location_coverage.dates); an
 * account written before that list existed only knows the first and last such
 * day, and gets a dashed bracket that claims no more than that. One tab stop;
 * arrow keys move between jobs; Enter opens one.
 *   jobs      [{ n, id, band, worked[], start, end, verdict, ep }]
 *   onPick    (job) => void
 * Returns { dispose, draw, setShown(Set of ids | null), select(id) }.
 */
function jobTimeline(host, d, jobs, onPick) {
  const items = jobs.filter((j) => j.worked.length || isDate(j.start)).map((j) => {
    const dates = j.worked.length ? j.worked.map(dayNum) : null;
    const d0 = dates ? dates[0] : dayNum(j.start);
    const d1 = dates ? dates[dates.length - 1] : Math.max(d0, isDate(j.end) ? dayNum(j.end) : d0);
    return { j, dates, d0, d1 };
  }).sort((a, b) => a.d0 - b.d0 || a.j.n - b.j.n);
  const idle = { dispose() {}, draw() {}, setShown() {}, select() {} };
  if (!items.length) { host.replaceChildren(); return idle; }

  let lo = items[0].d0;
  let hi = items.reduce((max, it) => Math.max(max, it.d1), lo);
  const cov = coverageOf(d);
  const cover = cov.runs ? [cov.runs[0][0], cov.runs[cov.runs.length - 1][1]] : cov.span;
  if (cover) { lo = Math.min(lo, cover[0]); hi = Math.max(hi, cover[1]); }
  // The stated case period is shown too, unless it would squeeze the jobs into a corner of the strip.
  const span = hi - lo + 1;
  if (isDate(d.since)) { const v = dayNum(d.since); if (v < lo && hi - v + 1 <= span * 2.5) lo = v; }
  if (isDate(d.until)) { const v = dayNum(d.until); if (v > hi && v - lo + 1 <= span * 2.5) hi = v; }
  const pad = Math.max(2, Math.round((hi - lo + 1) * 0.03));
  lo -= pad; hi += pad;
  const days = hi - lo + 1;

  const M = { left: 14, right: 14, top: 22, bottom: 36 }, LANE = 22, MAX_LANES = 9;
  const scroll = h('div', { class: 'chart-scroll' });
  const tip = h('div', { class: 'tip hidden', 'aria-hidden': 'true' });
  const wrap = h('div', { class: 'chart tl' }, scroll, tip);

  const shapes = [...new Set(items.filter((it) => it.dates).map((it) => MODES[it.j.mode].shape))];
  const keyFor = (shape) => Object.values(MODES).find((m) => m.shape === shape).key;
  const bands = [...new Set(items.map((it) => it.j.band))].sort((a, b) => b - a);
  const legend = h('div', { class: 'tl-legends' },
    h('ul', { class: 'legend', 'aria-label': 'Colour: likelihood' }, bands.map((band) => h('li', null, likSwatch(band), WORDS[band]))),
    h('ul', { class: 'legend', 'aria-label': 'Shape: how the work was done' },
      ['circle', 'square', 'diamond', 'ring'].filter((shape) => shapes.includes(shape)).map((shape) => h('li', null, keyIcon(shapeNode(shape, 9, 9)), keyFor(shape))),
      items.some((it) => !it.dates) ? h('li', null, keyIcon(s('rect', { class: 'tl-span', x: 2, y: 4.5, width: 14, height: 9, rx: 4.5 })), 'discussed only, no work date') : null,
      items.some((it) => it.j.verdict === 'yes') ? h('li', null, keyIcon([shapeNode('circle', 9, 9), s('circle', { class: 'tl-ring', cx: 9, cy: 9, r: 8 })]), 'confirmed by you') : null,
      items.some((it) => it.j.verdict === 'no') ? h('li', null, keyIcon([shapeNode('circle', 9, 9), s('line', { class: 'tl-strike', x1: 1, y1: 15, x2: 17, y2: 3 })]), 'rejected by you') : null,
      cov.runs ? h('li', null, h('span', { class: 'swatch tl-cover-key', 'aria-hidden': 'true' }), 'day with location history') : null,
      !cov.runs && cov.span ? h('li', null, h('span', { class: 'swatch tl-cover-key open', 'aria-hidden': 'true' }),
        `first to last day with location history; ${fmtNum(cov.days)} of these ${plural(cov.span[1] - cov.span[0] + 1, 'day')} ${cov.days === 1 ? 'has' : 'have'} it`) : null));
  host.replaceChildren(wrap, legend);

  let lastWidth = 0, shown = null, selected = '', active = 0, marks = [];

  function describe(it) {
    const j = it.j;
    const when = it.dates ? `Worked ${j.worked.map((x) => fmtDate(x)).join(', ')}`
      : `Discussed ${fmtDate(j.start)}${j.end !== j.start ? ` to ${fmtDate(j.end)}` : ''}, no work date on record`;
    return { when, hidden: Boolean(shown && !shown.has(j.id)) };
  }

  function showTip(i) {
    const it = items[i], mark = marks[i];
    if (!it || !mark) return;
    const j = it.j, about = describe(it);
    put(tip, h('strong', null, `Event ${j.n} · ${clip(j.ep.title, 90)}`),
      h('div', { class: 'row' }, about.when),
      h('div', { class: 'row' }, likSwatch(j.band), `${WORDS[j.band]} · ${MODES[j.mode].label.toLowerCase()}`),
      j.verdict ? h('div', { class: 'row' }, OWNER[j.verdict].short) : null,
      h('div', { class: 'muted small' }, about.hidden ? 'Hidden by the filters. Open it to clear them.' : 'Click or press Enter to open the event'));
    tip.classList.remove('hidden');
    const wrapBox = wrap.getBoundingClientRect(), box = mark.getBoundingClientRect();
    const x = box.left + box.width / 2 - wrapBox.left;
    tip.style.left = `${Math.max(0, Math.min(wrapBox.width - tip.offsetWidth, x - tip.offsetWidth / 2))}px`;
    tip.style.top = `${box.bottom - wrapBox.top + 8}px`;
  }
  const hideTip = () => tip.classList.add('hidden');

  function paint() {
    marks.forEach((mark, i) => {
      const j = items[i].j;
      mark.classList.toggle('off', Boolean(shown && !shown.has(j.id)));
      mark.classList.toggle('on', j.id === selected);
      mark.setAttribute('tabindex', i === active ? '0' : '-1');
    });
  }

  function move(to) {
    active = Math.max(0, Math.min(items.length - 1, to));
    paint();
    const mark = marks[active];
    if (mark) { mark.focus(); showTip(active); }
  }

  function draw() {
    const available = Math.floor(host.clientWidth);
    if (!available || available === lastWidth) return;
    lastWidth = available;
    const width = Math.max(available, 520);
    const perDay = (width - M.left - M.right) / days;
    const xOf = (n) => M.left + (n - lo + 0.5) * perDay;

    const ends = [];
    for (const it of items) {
      it.x0 = xOf(it.d0); it.x1 = xOf(it.d1);
      let lane = ends.findIndex((end) => end <= it.x0 - 10);
      if (lane < 0) {
        if (ends.length < MAX_LANES) { lane = ends.length; ends.push(0); } else lane = ends.indexOf(Math.min(...ends));
      }
      ends[lane] = Math.max(ends[lane], it.x1 + 10);
      it.lane = lane;
    }
    const baseY = M.top + ends.length * LANE + 6;
    const height = baseY + M.bottom;
    const svg = s('svg', { width, height, viewBox: `0 0 ${width} ${height}`, role: 'group',
      'aria-label': `Timeline of ${plural(items.length, 'event')} from ${fmtDate(isoOf(lo + pad))} to ${fmtDate(isoOf(hi - pad))}. Arrow keys move between events; Enter opens one.` });

    // Only days known to have location history are filled. Without the list of days, the outline of
    // first..last is all that can be said, so nothing inside it is filled.
    const fills = [];
    for (const [from, to] of cov.runs || []) {
      const w = Math.max(2, (to - from + 1) * perDay), x = (xOf(from) + xOf(to)) / 2 - w / 2;
      const before = fills[fills.length - 1];
      if (before && x <= before[1]) before[1] = Math.max(before[1], x + w); else fills.push([x, x + w]);  // never two layers of tint
    }
    for (const [x0, x1] of fills) {
      svg.append(s('rect', { class: 'tl-cover', x: r1(x0), y: 3, width: r1(x1 - x0), height: baseY - 3 }));
      svg.append(s('rect', { class: 'tl-cover-foot', x: r1(x0), y: baseY - 1, width: r1(x1 - x0), height: 3 }));
    }
    if (!cov.runs && cov.span) {
      const x = xOf(cov.span[0]) - perDay / 2, w = Math.max(3, xOf(cov.span[1]) + perDay / 2 - x);
      svg.append(s('rect', { class: 'tl-cover-span', x: r1(x), y: 3.5, width: r1(w), height: baseY - 3.5, rx: 3 }));
    }
    svg.append(s('line', { class: 'base', x1: M.left, x2: width - M.right, y1: baseY + 0.5, y2: baseY + 0.5 }));

    // Axis: months (or quarters, or years) as room allows; Mondays too when the strip is only a few weeks long.
    const monthPx = perDay * 30.44;
    const every = monthPx >= 46 ? 1 : monthPx * 3 >= 46 ? 3 : 12 * ([1, 2, 5, 10].find((k) => monthPx * 12 * k >= 40) || 20);
    const weeks = perDay * 7 >= 30 && days <= 130;
    const labelY = baseY + (weeks ? 28 : 16);
    const start = new Date(lo * DAY_MS);
    let year = start.getUTCFullYear(), month = start.getUTCMonth(), firstLabelX = null;
    for (let guard = 0; guard < 2400; guard += 1) {
      const n = Math.round(Date.UTC(year, month, 1) / DAY_MS);
      if (n > hi) break;
      if (n >= lo) {
        const x = Math.round(xOf(n) - perDay / 2) + 0.5;
        svg.append(s('line', { class: 'base', x1: x, x2: x, y1: baseY, y2: baseY + (month === 0 ? 7 : 4) }));
        if ((year * 12 + month) % every === 0 && x + 30 < width) {
          const ym = `${year}-${String(month + 1).padStart(2, '0')}`;
          const text = every >= 12 ? String(year) : (month === 0 || firstLabelX == null ? fmtMonth(ym) : fmtMon(ym));
          svg.append(s('text', { x: x + 3, y: labelY }, text));
          if (firstLabelX == null) firstLabelX = x;
        }
      }
      month += 1;
      if (month > 11) { month = 0; year += 1; }
    }
    if (firstLabelX == null || firstLabelX - M.left >= 76) {
      svg.append(s('text', { x: M.left, y: labelY }, every >= 12 ? String(start.getUTCFullYear()) : fmtMonth(isoOf(lo))));
    }
    if (weeks) {
      for (let n = lo; n <= hi; n += 1) {
        const date = new Date(n * DAY_MS);
        if (date.getUTCDay() !== 1) continue;
        const x = r1(xOf(n));
        svg.append(s('line', { class: 'grid', x1: x, x2: x, y1: baseY, y2: baseY + 3 }));
        svg.append(s('text', { class: 'tl-day', x, y: baseY + 14, 'text-anchor': 'middle' }, String(date.getUTCDate())));
      }
    }

    const hadFocus = scroll.contains(document.activeElement);
    marks = items.map((it, i) => {
      const j = it.j, about = describe(it);
      const cy = baseY - 6 - LANE / 2 - it.lane * LANE;
      const g = s('g', { class: `tl-mark lik-b${j.band}`, role: 'button', tabindex: '-1', 'data-i': i,
        'aria-label': `Event ${j.n}: ${j.ep.title}. ${about.when}. ${WORDS[j.band]}. ${MODES[j.mode].label}.${j.verdict ? ` ${OWNER[j.verdict].label}.` : ''}` });
      g.append(s('rect', { class: 'tl-hit', x: r1(it.x0 - 10), y: r1(cy - LANE / 2 + 1), width: r1(it.x1 - it.x0 + 20), height: LANE - 2, rx: 5 }));
      if (!it.dates) {
        g.append(s('rect', { class: 'tl-span', x: r1(it.x0 - 6), y: r1(cy - 5), width: r1(it.x1 - it.x0 + 12), height: 10, rx: 5 }));
      } else {
        if (it.dates.length > 1) g.append(s('line', { class: 'tl-link', x1: r1(it.x0), x2: r1(it.x1), y1: r1(cy), y2: r1(cy) }));
        for (const n of it.dates) g.append(shapeNode(MODES[j.mode].shape, xOf(n), cy));
      }
      if (j.verdict === 'yes') g.append(s('circle', { class: 'tl-ring', cx: r1(it.x1), cy: r1(cy), r: 9 }));
      if (j.verdict === 'no') g.append(s('line', { class: 'tl-strike', x1: r1(it.x0 - 8), y1: r1(cy + 7), x2: r1(it.x1 + 8), y2: r1(cy - 7) }));
      svg.append(g);
      return g;
    });

    const indexOf = (event) => {
      const g = event.target instanceof Element ? event.target.closest('.tl-mark') : null;
      return g ? Number(g.getAttribute('data-i')) : -1;
    };
    svg.addEventListener('click', (event) => { const i = indexOf(event); if (i >= 0) { active = i; paint(); hideTip(); onPick(items[i].j); } });
    svg.addEventListener('pointerover', (event) => { const i = indexOf(event); if (i >= 0) showTip(i); else hideTip(); });
    svg.addEventListener('pointerleave', hideTip);
    svg.addEventListener('focusin', (event) => { const i = indexOf(event); if (i >= 0) { active = i; paint(); showTip(i); } });
    svg.addEventListener('focusout', hideTip);
    svg.addEventListener('keydown', (event) => {
      const i = indexOf(event);
      if (i < 0) return;
      const step = { ArrowRight: i + 1, ArrowDown: i + 1, ArrowLeft: i - 1, ArrowUp: i - 1, Home: 0, End: items.length - 1 }[event.key];
      if (step != null) { event.preventDefault(); move(step); }
      else if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); hideTip(); onPick(items[i].j); }
      else if (event.key === 'Escape') hideTip();
    });

    hideTip();
    scroll.replaceChildren(svg);
    paint();
    if (hadFocus && marks[active]) marks[active].focus();
  }

  draw();
  const observer = new ResizeObserver(() => draw());
  observer.observe(host);
  return {
    dispose: () => observer.disconnect(),
    draw,
    setShown(ids) { shown = ids; paint(); },
    select(id) {
      selected = id;
      const at = items.findIndex((it) => it.j.id === id);
      if (at >= 0) active = at;
      paint();
    },
  };
}

// ---------------------------------------------------------------- job cards --

const CITE = /\[\s*(S\d+(?:(?:\s*[,;&–-]\s*|\s+and\s+|\s+)S\d+)*)\s*\]/gi;

/** A sentence with its [S3] / [S3, S7] citations turned into chips; everything else stays text. */
function withCites(text, cite) {
  const source = String(text || '');
  const out = [];
  let last = 0;
  for (const m of source.matchAll(CITE)) {
    if (m.index > last) out.push(source.slice(last, m.index));
    out.push(h('span', { class: 'cites' }, [...m[1].matchAll(/S(\d+)/gi)].map((x) => cite(`S${x[1]}`))));
    last = m.index + m[0].length;
  }
  if (last < source.length) out.push(source.slice(last));
  return out;
}

function movementLine(m, kit) {
  const day = h('a', { href: kit.href('day', m.date), title: 'Everything on this day' }, h('time', { datetime: m.date }, m.date));
  const stops = m.stops || [];
  let facts, cls = '';
  if (m.coverage === 'none') { facts = ['no location history for this date']; cls = ' gap'; }
  else if (m.coverage === 'sparse') { facts = ['only scattered location points for this date']; cls = ' gap'; }
  else if (!stops.length) facts = ['location history shows no stop away from home'];
  else {
    const stop = m.main || stops[0];
    const place = stop.city || `place #${stop.tag}`;
    facts = [
      stop.km != null ? `${trimNum(stop.km, 0)} km from home` : null,
      `${trimNum(stop.hours, 1)} h at ${place}`,
      stop.from && stop.to ? `${stop.from}–${stop.to}` : null,
      stop.workplace ? 'labelled as your regular workplace' : null,
      stops.length > 1 ? `${plural(stops.length - 1, 'other stop')}, ${trimNum(m.away_h, 1)} h away from home in all` : null,
    ].filter(Boolean);
  }
  return h('li', { class: `job-move${cls}` }, day, h('span', null, facts.join(' · ')));
}

function listBlock(title, items, cls, note) {
  const lines = unique(items);
  if (!lines.length) return null;
  return h('section', { class: `job-list ${cls || ''}` }, h('h4', null, title), note ? h('p', { class: 'muted small' }, note) : null,
    h('ul', null, lines.map((line) => h('li', null, line))));
}

/** One job. Built once; filtering and sorting only move the finished card. */
function buildCard(j, d, kit, onVerdict) {
  const { ep, n } = j;
  const conf = ep.confidence || {};
  const evidence = ep.evidence || [];
  const bySid = new Map(evidence.map((line) => [String(line.sid), line]));
  const lineEls = new Map();
  const said = h('div', { class: 'sr-only', 'aria-live': 'polite' });
  let lit = '', evBuilt = false, revBuilt = false;

  const cite = (sid) => {
    const line = bySid.get(sid);
    return h('button', { type: 'button', class: `cite${line ? '' : ' bad'}`, 'data-sid': sid, 'aria-pressed': 'false',
      'aria-label': line ? `Evidence line ${sid}: show it` : `${sid}: cited, but there is no such evidence line`,
      title: line ? `${line.date} · ${(KINDS[line.kind] || KINDS.context)[1]} · ${clip(line.text, 200)}` : 'The model cited a line that is not in the evidence. The rubric counts this against the event.' }, sid);
  };

  // Evidence, grouped by date. Built the first time it is opened or cited: a case can hold thousands of lines.
  const evBody = h('div', { class: 'ev-body' });
  const evDays = new Set(evidence.map((line) => line.date)).size;
  const evDetails = h('details', { class: 'job-more ev', ontoggle: () => { if (evDetails.open) buildEvidence(); } },
    h('summary', null, 'Evidence', h('span', { class: 'muted' }, ` · ${plural(evidence.length, 'line')}${evDays ? ` across ${plural(evDays, 'day')}` : ''}`)), evBody);
  function buildEvidence() {
    if (evBuilt) return;
    evBuilt = true;
    if (!evidence.length) { put(evBody, h('p', { class: 'muted' }, 'No evidence lines are attached to this event.')); return; }
    const groups = new Map();
    for (const line of evidence) {
      if (!groups.has(line.date)) groups.set(line.date, []);
      groups.get(line.date).push(line);
    }
    put(evBody, [...groups].map(([date, lines]) => h('section', { class: 'ev-day' },
      h('h4', null, isDate(date) ? h('a', { href: kit.href('day', date), title: 'Everything on this day' }, dateTime(date, true)) : String(date),
        h('span', { class: 'muted' }, plural(lines.length, 'line'))),
      h('ul', { class: 'ev-lines' }, lines.map((line) => {
        const [ic, label] = KINDS[line.kind] || ['inbox', String(line.kind || 'Record')];
        const el = h('li', { class: `ev-line k-${KINDS[line.kind] ? line.kind : 'other'}`, id: /^S\d+$/.test(line.sid) ? `job-${n}-${line.sid}` : null },
          h('span', { class: 'ev-kind' }, icon(ic), label),
          h('span', { class: 'ev-sid mono' }, line.sid),
          h('span', { class: 'ev-text' }, line.text),
          line.conversation ? h('a', { class: 'ev-open', href: kit.href('conversation', line.conversation, { date: line.date }),
            title: line.with ? `The conversation with ${line.with}, at this date` : 'The conversation, at this date' }, 'Open conversation') : null);
        lineEls.set(String(line.sid), el);
        return el;
      })))));
  }
  function showLine(sid) {
    const again = lit === sid && evDetails.open;
    for (const el of lineEls.values()) el.classList.remove('hit');
    for (const b of card.querySelectorAll('button.cite')) b.setAttribute('aria-pressed', String(!again && b.dataset.sid === sid && bySid.has(sid)));
    lit = '';
    if (again) { said.textContent = ''; return; }
    const line = bySid.get(sid);
    if (!line) { said.textContent = `${sid} was cited, but there is no such evidence line.`; return; }
    buildEvidence();
    evDetails.open = true;
    lit = sid;
    const el = lineEls.get(sid);
    el.classList.add('hit');
    el.scrollIntoView({ block: 'nearest', behavior: calm() ? 'auto' : 'smooth' });
    said.textContent = `${sid}, ${fmtDate(line.date)}, ${(KINDS[line.kind] || KINDS.context)[1]}: ${line.text}`;
  }

  // The reviewer's claim-by-claim check.
  const reviews = ep.reviews || [];
  const claims = reviews.flatMap((r) => r.claims || []);
  const held = claims.filter((c) => c.verdict === 'supported').length;
  const revBody = h('div');
  const revDetails = h('details', { class: 'job-more rev', ontoggle: () => {
    if (!revDetails.open || revBuilt) return;
    revBuilt = true;
    put(revBody, reviews.map((r) => {
      const name = !r.model || r.model === 'main' ? d.model : r.model;
      return h('div', { class: 'rev-one' },
        h('p', { class: 'small' }, h('span', { class: 'muted' }, 'Reviewer '), h('span', { class: 'mono' }, name || 'local model'),
          h('span', { class: 'muted' }, ' · did the work happen? '), HAPPENED[r.did_work_happen] || 'no answer',
          r.made_up_ids ? h('span', { class: 'rev-warn' }, ` · cited ${plural(r.made_up_ids, 'evidence line')} that do not exist`) : null),
        (r.claims || []).length ? h('div', { class: 'table-wrap' }, h('table', null,
          h('thead', null, h('tr', null, h('th', null, 'Claim'), h('th', null, 'Verdict'), h('th', null, 'Cited lines'))),
          h('tbody', null, r.claims.map((c) => {
            const v = CLAIMS[c.verdict] || { label: String(c.verdict || 'no verdict'), glyph: 'unknown' };
            return h('tr', null, h('td', null, c.claim),
              h('td', { class: `rev-verdict v-${CLAIMS[c.verdict] ? c.verdict : 'none'}` }, glyph(v.glyph), v.label),
              h('td', null, (c.evidence || []).length ? h('span', { class: 'cites' }, c.evidence.map((sid) => cite(String(sid)))) : h('span', { class: 'muted' }, 'none')));
          })))) : h('p', { class: 'muted' }, 'The reviewer listed no separate claims.'));
    }));
  } }, h('summary', null, 'Reviewer’s check', h('span', { class: 'muted' },
    reviews.length ? ` · ${plural(claims.length, 'claim')}, ${fmtNum(held)} supported` : ' · no review was completed')), revBody);

  // Header: number, dates, title, badges.
  const dates = j.worked.length
    ? h('div', { class: 'job-dates' }, j.worked.map((date) => h('a', { href: kit.href('day', date), title: 'Everything on this day' }, dateTime(date, true))))
    : h('div', { class: 'job-dates none' }, 'discussed ', dateTime(j.start), j.end && j.end !== j.start ? [' to ', dateTime(j.end)] : null, ', no work date on record');
  const discussed = j.worked.length && isDate(j.start) && (j.start !== j.worked[0] || j.end !== j.worked[j.worked.length - 1] || j.worked.length > 1)
    ? h('div', { class: 'job-span muted small' }, 'discussed ', dateTime(j.start), j.end !== j.start ? [' to ', dateTime(j.end)] : null) : null;
  const recalled = Number.isInteger(ep.remembered) ? (d.remembered || [])[ep.remembered - 1] : null;
  const sure = Boolean(recalled) && recalled.fit === 'strong';
  const owner = j.verdict ? OWNER[j.verdict] : null;

  const moment = Boolean(d.read_once) && !(ep.reviews || []).length;
  const grade = (moment ? MOMENT_GRADES : GRADES)[conf.evidence_grade];
  const kinds = (conf.kinds || []).map((k) => KIND_WORDS[k] || k);
  // The letter's meaning must not contradict the kinds listed under it: a C with several kinds is a C for how little there is.
  const gradeText = !grade ? 'Not graded'
    : !moment && conf.evidence_grade === 'C' && kinds.length > 1 ? `${kinds.length} kinds of record, but too few lines to rank higher` : grade.text;
  const hours = hoursRange(j.lo, j.hi);
  const basis = String((ep.hours && ep.hours.basis) || '').trim();
  const story = String(ep.story || '').trim();
  const moves = ep.movements || [];
  const work = (d.lens || 'work') === 'work';
  // Your verdict: saved on this machine the moment a button is pressed.
  const note = h('input', { type: 'text', class: 'job-note-box', maxlength: '500', placeholder: 'a note, if you like (the real date, why not)',
    'aria-label': `A note with your verdict on event ${n}`, value: (ep.owner && ep.owner.note) || '' });
  const saved = h('span', { class: 'job-saved', role: 'status' });
  const say = async (verdict) => {
    for (const b of choices) b.disabled = true;
    saved.textContent = 'saving…';
    try {
      const out = await kit.post('case/verdict', { id: d.id, episode: j.id, verdict, note: note.value });
      onVerdict(j, out.owner || null);
    } catch (error) {
      saved.textContent = error.message;
      for (const b of choices) b.disabled = false;
    }
  };
  const choice = (verdict, label, title) => h('button', { type: 'button', class: `job-say say-${verdict}`, title,
    'aria-pressed': String(j.verdict === verdict), onclick: () => say(verdict) }, label);
  const choices = [
    choice('yes', work ? 'Yes, I did this' : moment ? 'Yes, it did' : 'Yes, this happened', moment ? 'It felt the way this says' : 'It happened as described'),
    choice('partly', 'Partly', 'Something like this happened, but the account is off: say how in the note'),
    choice('no', work ? 'No, not a job' : 'No', work ? 'This was not work to bill for' : moment ? 'It did not feel like this' : 'This did not happen'),
    j.verdict ? choice('clear', 'Take it back', 'Remove your verdict from this event') : null,
  ].filter(Boolean);

  const card = h('article', { class: `event lik-b${j.band}${j.verdict ? ` own-${j.verdict}` : ''}`, id: `job-${n}`, tabindex: '-1', 'aria-labelledby': `job-${n}-title` },
    owner ? h('div', { class: 'job-owner' }, glyph(owner.glyph), h('strong', null, owner.label),
      ep.owner.note ? h('span', { class: 'job-note' }, `“${ep.owner.note}”`) : null,
      stamp(ep.owner.at) ? h('time', { class: 'muted small', datetime: ep.owner.at }, stamp(ep.owner.at)) : null,
      h('span', { class: 'muted small job-owner-rank' }, 'Your word outranks the reading below.')) : null,
    h('header', { class: 'job-head' },
      h('div', { class: 'job-when' }, h('span', { class: 'job-n mono' }, `Event ${n}`), dates, discussed),
      h('h3', { id: `job-${n}-title` }, ep.title || 'Untitled event'),
      h('div', { class: 'job-tags' },
        moment ? null : h('span', { class: 'badge job-mode' }, glyph(MODES[j.mode].glyph), MODES[j.mode].label),
        ep.category ? h('span', { class: 'badge' }, ep.category) : null,
        ep.strength && ep.strength !== 'nice' ? h('span', { class: 'badge badge-strong' }, ep.strength === 'milestone' ? 'a milestone' : 'a high point') : null,
        ep.second ? h('span', { class: 'badge', title: ep.second.why || '' }, ep.second.holds === 'yes' ? 'read twice: held' : ep.second.holds === 'partly' ? 'read twice: partly' : 'read twice: not found') : null,
        recalled ? h('span', { class: `job-recalled small${sure ? '' : ' partial'}`, title: recalled.text }, glyph(sure ? 'check' : 'half'),
          `${sure ? 'A job you remember' : 'May be a job you remember (partial match)'}: “${clip(recalled.text, 70)}”`) : null)),
    h('div', { class: 'conf-row' },
      h('div', { class: 'conf lik', title: `Rubric score ${fmtNum(conf.score)} of 99. A fixed rubric, not a measured probability.` },
        h('span', { class: 'conf-label' }, work ? 'Likelihood the work happened' : moment ? 'Likelihood it felt this way' : 'Likelihood this happened'),
        h('div', { class: 'conf-main' }, h('strong', { class: 'lik-word' }, conf.likelihood || WORDS[j.band]), ladder(j.band)),
        h('span', { class: 'conf-note' }, owner ? 'the rubric’s reading, before your verdict' : 'the rubric’s word; hover for its score')),
      h('div', { class: 'conf grade' },
        h('span', { class: 'conf-label' }, 'Evidence grade'),
        h('div', { class: 'conf-main' }, h('strong', { class: 'grade-letter' }, conf.evidence_grade || '?'),
          h('span', { class: 'grade-bars', 'aria-hidden': 'true' }, [1, 2, 3].map((k) => h('i', { class: grade && k <= grade.bars ? 'on' : null }))),
          h('span', { class: 'grade-text' }, gradeText)),
        h('span', { class: 'conf-note' }, kinds.length ? `from ${kinds.join(' · ')}` : 'no direct record behind it')),
      moment ? null : h('div', { class: 'conf hours' },
        h('span', { class: 'conf-label' }, work ? 'Time on the work' : 'How long it lasted'),
        h('div', { class: 'conf-main' }, hours ? h('strong', { class: 'mono' }, hours) : h('span', { class: 'muted' }, 'no basis for an estimate')),
        hours ? h('span', { class: 'conf-note' }, basis ? `estimate, based on ${basis}` : 'estimate; no basis was stated') : null)),
    h('div', { class: 'job-story' }, story
      ? story.split(/\n\s*\n/).map((para) => h('p', null, withCites(para, cite)))
      : h('p', { class: 'muted' }, ep.summary ? `No reviewed account was written for this event. The first reading said: ${ep.summary}` : 'No account was written for this event.')),
    moves.length ? h('section', { class: 'job-moves' }, h('h4', null, work ? 'Where your phone was on the work date' : 'Where your phone was on the date', moves.length > 1 ? 's' : ''),
      h('ul', null, moves.map((m) => movementLine(m, kit)))) : null,
    h('div', { class: 'job-lists' },
      listBlock('Why this likelihood', conf.reasons, 'why', `Rubric score ${fmtNum(conf.score)} of 99: a fixed rubric, not a measured probability.`),
      listBlock('What the records do not show', conf.gaps, 'gaps'),
      listBlock('What would settle it', ep.missing, 'missing'),
      listBlock('Other readings', ep.alternatives, 'alts')),
    evDetails, moment ? null : revDetails, said,
    h('footer', { class: 'job-foot' },
      h('span', { class: 'job-ask' }, j.verdict ? 'Change your verdict:' : work ? 'Did this happen, and is it a job?' : moment ? 'Did it feel this way?' : 'Did this happen?'),
      h('span', { class: 'job-says' }, choices), note, saved));

  card.addEventListener('click', (event) => {
    const chip = event.target instanceof Element ? event.target.closest('button.cite') : null;
    if (chip) showLine(chip.dataset.sid);
  });
  return card;
}

// ------------------------------------------------------------- the case page --

function readState(p) {
  return {
    lik: SLUGS.includes(p.lik) ? p.lik : '', exactly: p.cmp === 'exactly',
    cat: p.cat || '', mode: MODES[p.mode] ? p.mode : '', open: p.open === '1', q: p.q || '',
    sort: SORTS[p.sort] ? p.sort : 'date', asc: p.dir === 'asc', job: p.job || '',
    theme: /^(th|ch)-[0-9a-f]{10}$/.test(p.theme || '') ? p.theme : '',      // only the events of one theme or chapter
  };
}

const stateParams = (st) => ({
  lik: st.lik, cmp: st.lik && st.exactly ? 'exactly' : '', cat: st.cat, mode: st.mode, open: st.open ? 1 : '', q: st.q, theme: st.theme,
  sort: st.sort === 'date' ? '' : st.sort, dir: st.asc ? 'asc' : '', job: st.job,
});

function selectBox(name, value, options, label) {
  return h('select', { name, 'aria-label': label || null }, options.map(([v, text]) => h('option', { value: v, selected: v === value }, text)));
}

function statsCard(d) {
  const rows = d.stats || [];
  if (!rows.length) return null;
  const num = (n) => h('td', { class: 'num' }, fmtNum(n));
  return h('section', { class: 'card' },
    h('div', { class: 'card-head' }, h('h2', null, 'How much contact, and how much of it was about work?'),
      h('span', { class: 'muted small right' }, `One-to-one contact, ${periodText(d.since, d.until)}`)),
    h('div', { class: 'table-wrap' }, h('table', { class: 'case-stats' },
      h('thead', null, h('tr', null, h('th', null, 'Person'), ['Conversations', 'Active days', 'Messages', 'Calls and voicemail', 'Days about work'].map((x) => h('th', { class: 'num' }, x)))),
      h('tbody', null, rows.map((r) => h('tr', null,
        h('td', { class: 'name' }, r.who, r.people !== 1 ? h('div', { class: 'sub' }, `${plural(r.people, 'contact')} matched this name`) : null),
        num(r.conversations), num(r.active_days), num(r.messages), num(r.calls),
        h('td', { class: 'num' }, fmtNum(r.work_days), r.active_days ? h('span', { class: 'muted' }, ` of ${fmtNum(r.active_days)}`) : null)))))),
    h('p', { class: 'muted small' }, 'A conversation is a run of messages or calls with no gap longer than six hours. A day is about work when the model cited a record from that person as showing work for the client.'));
}

// How the second readings of a Moments story came out: the measure of how far its first reading can be trusted.
function secondLine(t) {
  if (!t || !t.checked) return 'No moment has been read a second time yet.';
  const pick = t.sample || {};
  return [`${fmtNum(t.checked)} of ${plural(t.moments, 'moment')} were then read a second time, each by itself: ${fmtNum(t.yes)} held, ${fmtNum(t.partly)} only partly, ${fmtNum(t.no)} did not.`,
    pick.checked ? ` Of the ${fmtNum(pick.checked)} picked at random among those the first reading called plain, ${fmtNum(pick.yes)} held.` : ''];
}

// Chapters and months: what ties the events together, worked out from the records without a model.
const CHAPTER_KIND = { trip: 'a stay away', told: 'news you shared', thread: 'one conversation, carried on', subject: 'one subject' };
function chaptersCard(d, kit, pick) {
  const chapters = d.chapters || [], themes = d.themes || [], months = (d.months || []).filter((m) => m.words.length || m.events > 1);
  if (!chapters.length && !themes.length && !months.length) return null;
  const noun = d.read_once ? 'moment' : 'event';
  const chips = (list) => h('span', { class: 'ch-words' }, list.map((w) => h('span', null, w)));
  const tied = d.linked || {};
  return h('section', { class: 'card chapters' },
    h('div', { class: 'card-head' }, h('h2', null, 'What belongs together'),
      h('span', { class: 'muted small right' }, `Worked out from the titles and the records. No model is asked.`)),
    themes.length ? h('div', { class: 'th-block' },
      h('h3', null, 'Themes'), h('p', { class: 'muted small' }, `Subjects that keep coming back: every ${noun} whose title holds the word or phrase. ${fmtNum(tied.in_themes || 0)} of ${plural(tied.events || 0, noun)} are in at least one. Press one to see only its ${noun}s.`),
      h('div', { class: 'th-list' }, themes.map((t) => h('button', { type: 'button', class: 'th-chip', title: `${fmtDate(t.start)} to ${fmtDate(t.end)}`, onclick: () => pick(t.id) },
        t.name, h('b', null, fmtNum(t.events.length)))))) : null,
    chapters.length ? h('h3', null, 'Chapters') : null,
    h('p', { class: 'muted small' }, chapters.length ? `${fmtNum(tied.in_chapters || 0)} ${noun}s happened together, within days of each other. They are tied when you sent nearly the same words to several people, when their titles share a word that is rare in this story or bunched into those days, or when they fall in one stay away from home.`
      : `No ${noun}s were close enough in time and subject to form a chapter.`),
    chapters.length ? h('ol', { class: 'ch-list' }, chapters.map((c) => h('li', null,
      h('div', { class: 'ch-when mono' }, c.start === c.end ? fmtDate(c.start) : `${fmtDate(c.start)} to ${fmtDate(c.end)}`),
      h('div', { class: 'ch-main' },
        h('button', { type: 'button', class: 'ch-title', onclick: () => pick(c.id) }, c.title),
        h('div', { class: 'muted small' }, `${plural(c.events.length, noun)} · ${CHAPTER_KIND[c.kind] || 'a chapter'}${c.place ? ` near ${c.place}` : ''}${c.people.length ? ` · ${c.people.slice(0, 3).join(', ')}${c.n_people > 3 ? ` +${c.n_people - 3}` : ''}` : ''}`),
        c.words.length ? chips(c.words) : null,
        h('div', { class: 'muted small ch-why' }, 'Tied by ', c.why.join('; '), '.'))))) : null,
    months.length ? h('details', { class: 'more ch-months' },
      h('summary', null, `Month by month (${fmtNum(months.length)})`),
      h('ul', { class: 'ch-list' }, months.map((m) => h('li', null,
        h('div', { class: 'ch-when mono' }, fmtMonth(m.month)),
        h('div', { class: 'ch-main' },
          h('div', { class: 'muted small' }, `${plural(m.events, noun)}${d.read_once && m.standouts ? `, ${plural(m.standouts, 'high point')}` : ''}${m.people.length ? ` · ${m.people.join(', ')}` : ''}`),
          m.words.length ? chips(m.words) : null))))) : null);
}

function howToRead(d, kit) {
  const cov = d.location_coverage || {};
  const reviewers = unique(d.reviewers);
  const unread = (d.days_total || 0) - (d.days_read || 0);
  const item = (term, ...text) => h('div', { class: 'howto-item' }, h('dt', null, term), h('dd', null, text));
  return h('section', { class: 'card howto' },
    h('div', { class: 'card-head' }, h('h2', null, 'How to read this account')),
    h('dl', null,
      item('Likelihood', d.read_once ? 'How sure it is that the conversation felt this way, in one of seven fixed words. A rubric chooses the word from how plainly the reader found the feeling in the words and how much of the conversation carries it. A moment read once never ranks Almost certain: only your own yes does that. The score behind it (1 to 99) is a rubric score, '
        : 'How likely it is that the work happened as described, in one of seven fixed words. A rubric chooses the word, not the model. The score behind it (1 to 99) is a rubric score, ', h('strong', null, 'not a measured probability'), '.',
        h('ul', { class: 'legend howto-scale', 'aria-label': 'The seven words, strongest first' }, [...WORDS].reverse().map((word, i) => h('li', null, likSwatch(6 - i), word)))),
      d.read_once ? item('Evidence grade', 'A separate statement: how much of the conversation carries the feeling. ', h('strong', { class: 'mono' }, 'A'), ' four or more lines, with both of you speaking, ',
        h('strong', { class: 'mono' }, 'B'), ' at least two lines, ', h('strong', { class: 'mono' }, 'C'), ' a single line.')
        : item('Evidence grade', 'A separate statement: how strong and independent the records are. ', h('strong', { class: 'mono' }, 'A'), ' several kinds of record agree, ',
          h('strong', { class: 'mono' }, 'B'), ' at least two kinds, ', h('strong', { class: 'mono' }, 'C'), ' one kind or very little. A event can be very likely on thin evidence, and the reverse.'),
      item('Who read it', h('span', { class: 'mono' }, d.model || 'a local model'), ' on this machine, ', h('time', { datetime: d.generated_at || null }, stamp(d.generated_at) || 'at an unknown time'), '. ',
        `${fmtNum(d.days_read)} of ${plural(d.days_total, 'active day')} read, ${plural(d.findings, d.read_once ? 'moment' : 'work finding')}.`,
        d.read_once ? [' Each day was read once, and conversations that carried on were joined. ', secondLine(d.second_reading)] : reviewers.length && !(reviewers.length === 1 && reviewers[0] === d.model) ? ` Each event was then reviewed by ${reviewers.join(', ')}.` : ' Each event was then reviewed against its own evidence.',
        d.partial ? h('span', { class: 'howto-warn' }, ` The reading was stopped part-way: ${plural(unread, 'day')} are still to be read. `, h('a', { href: kit.href('reading', d.id) }, 'Carry on reading'), '.') : unread > 0 ? h('span', { class: 'howto-warn' }, ` ${plural(unread, 'day')} could not be read; run the storyline again to retry them.`) : null),
      d.read_once ? null : item('Location', cov.days
        ? [`Location history exists for ${plural(cov.days, 'day')} of the ${fmtNum(d.days_read)} read`,
          isDate(cov.first) && isDate(cov.last) ? (cov.first === cov.last ? [': ', dateTime(cov.first)]
            : [', the first on ', dateTime(cov.first), ' and the last on ', dateTime(cov.last), cov.days < dayNum(cov.last) - dayNum(cov.first) + 1 ? ', not every day in between' : '']) : null,
          '. On any other day a visit can be neither confirmed nor ruled out by where your phone was; each event says which of its dates could be checked.']
        : 'There is no location history for any day read in this storyline, so no visit could be checked against where your phone was.'),
      item('Your word', 'Your own verdict outranks all of the above. Each event below has buttons that record it; it is saved on this machine at once and the stories are never changed by it. If the storyline is read again and a event comes out grouped differently, check that your verdict is still on it.')));
}

/** The line under the timeline: what its shading does and does not say. */
function coverNote(d) {
  const cov = coverageOf(d);
  if (cov.runs) return 'Shaded: the days read that have location history. A visit can only be checked against your movements on those days.';
  if (cov.span && cov.days) {
    return `The dashed outline runs from the first to the last day with location history. Only ${plural(cov.days, 'day')} inside it ${cov.days === 1 ? 'has' : 'have'} any, so a visit can be checked on some dates and not on others: each event says which.`;
  }
  return 'There is no location history in this storyline, so no visit could be checked against your movements.';
}

function recallCard(d, jobs, kit, focusJob) {
  const list = d.remembered || [];
  if (!list.length) return null;
  const byId = new Map(jobs.map((j) => [j.id, j]));
  const found = list.filter((r) => (r.episodes || []).some((id) => byId.has(id))).length;
  return h('section', { class: 'card' },
    h('div', { class: 'card-head' }, h('h2', null, 'Events you remember'),
      h('span', { class: 'muted small right' }, `${fmtNum(found)} of ${fmtNum(list.length)} found in the records`)),
    h('ol', { class: 'recall' }, list.map((r, i) => {
      const matched = (r.episodes || []).map((id) => byId.get(id)).filter(Boolean);
      const key = !matched.length ? 'none' : r.fit === 'strong' ? 'strong' : 'partial';
      const fit = FITS[key];
      return h('li', { class: `recall-item fit-${key}` },
        h('span', { class: 'recall-fit' }, glyph(fit.glyph), fit.label),
        h('div', { class: 'recall-body' },
          h('div', { class: 'recall-text' }, h('span', { class: 'mono muted' }, `R${i + 1} `), r.text),
          h('div', { class: 'recall-why muted small' }, r.why || (matched.length ? '' : 'Nothing found in the records read matches this. That is not proof it did not happen: the records may simply not cover it.')),
          matched.length ? h('div', { class: 'recall-links' }, matched.map((j) => h('a', { class: `recall-link lik-b${j.band}`, href: kit.href('case', d.id, { job: j.id }),
            onclick: (event) => { event.preventDefault(); focusJob(j.id); } },
          h('span', { class: 'mono' }, `Event ${j.n}`), ` ${clip(j.ep.title, 60)}`, h('span', { class: 'recall-lik' }, likSwatch(j.band), WORDS[j.band])))) : null));
    })));
}

/**
 * Reshuffle: the owner's verdicts and notes, read by the local model, turned into a proposed
 * rearrangement of the events. Nothing changes until the owner picks changes and applies them;
 * the last reshuffle can always be undone. Re-grading applies the likelihood rules again.
 */
function tidyCard(ctx, kit, d) {
  const body = h('div', { class: 'tidy-body' });
  const card = h('section', { class: 'card tidy', 'aria-label': 'Reshuffle from your notes' },
    h('div', { class: 'card-head' }, h('h2', null, 'Reshuffle from your notes'),
      h('span', { class: 'muted small right' }, 'You answer and write notes; the model proposes; nothing changes until you say so.')),
    body);
  const KIND = {
    merge: (c) => `Merge events ${c.sources.map((x) => x.n).join(' and ')} into one`,
    move: (c) => `Move findings from events ${c.sources.map((x) => x.n).join(' and ')} into one event`,
    split: (c) => `Split event ${c.sources[0].n}: part of it becomes its own event`,
    rewrite: (c) => `Rewrite event ${c.sources[0].n}`,
  };
  let timer = 0;
  const send = async (action, more) => { clearTimeout(timer); try { draw(await kit.post('case/tidy', { id: d.id, action, ...more })); } catch (error) { fail(error.message); } };
  const button = (label, onclick, cls, title) => h('button', { type: 'button', class: `tidy-btn${cls ? ` ${cls}` : ''}`, title, onclick }, label);
  const fail = (message) => put(body, h('p', { class: 'tidy-error', role: 'alert' }, message), h('div', { class: 'tidy-actions' }, button('OK', () => send('discard'))));
  const poll = () => { timer = setTimeout(async () => { if (!ctx.alive()) return; try { draw(await kit.api('case/tidy', { id: d.id })); } catch (error) { fail(error.message); } }, 2000); };
  ctx.onDispose(() => clearTimeout(timer));

  function change(c, i) {
    const box = h('input', { type: 'checkbox', checked: true, 'data-change': String(i), 'aria-label': `Accept change ${i + 1}` });
    const e = c.event;
    return h('li', { class: `tidy-change k-${c.kind}` },
      h('label', { class: 'tidy-pick' }, box, h('strong', null, (KIND[c.kind] || (() => 'Change'))(c))),
      h('div', { class: 'tidy-new' }, h('span', { class: 'tidy-arrow', 'aria-hidden': 'true' }, '→'),
        h('div', null, h('div', { class: 'tidy-title' }, e.title || 'Untitled event'),
          h('div', { class: 'muted small' }, e.work_dates.length ? ['done ', e.work_dates.map((x, k) => [k ? ', ' : '', dateTime(x, true)])] : ['discussed ', dateTime(e.start), e.end !== e.start ? [' to ', dateTime(e.end)] : null],
            ` · ${MODES[e.mode] ? MODES[e.mode].label : e.mode} · ${e.category} · ${plural(e.findings.length, 'finding')}`),
          e.summary ? h('p', { class: 'tidy-sum' }, e.summary) : null)),
      c.why ? h('p', { class: 'tidy-why' }, h('span', { class: 'muted' }, 'Why: '), c.why) : null,
      h('ul', { class: 'tidy-from' }, c.sources.map((x) => h('li', null,
        h('a', { href: kit.href('case', d.id, { job: x.id }) }, `Event ${x.n}`), ` ${clip(x.title, 70)} `,
        h('span', { class: 'muted small' }, x.all ? '(all of it)' : `(${x.moved} of its findings; the rest stays as event ${x.n})`),
        x.verdict ? h('span', { class: `tidy-said own-${x.verdict}` }, ` you said ${x.verdict}`, x.note ? `: “${clip(x.note, 160)}”` : '') : null))),
      h('p', { class: 'muted small' }, c.keeps_yes ? `Your Yes on event ${c.keeps_yes} is kept${c.sources.length > 1 ? ', and it takes the rest in as further evidence' : ''}. `
        : 'The new event will wait for a fresh answer from you. ', 'Your notes become evidence lines the account can cite, marked as your own word.'),
      h('details', { class: 'tidy-lines' }, h('summary', null, `The ${plural(c.lines.length, 'finding')} it will hold`),
        h('ol', null, c.lines.map((line) => h('li', null, h('span', { class: 'mono muted' }, `${line.date} · from event ${line.from} · ${line.stage} `), line.what)))));
  }

  function draw(t) {
    clearTimeout(timer);
    const said = t.said || { verdicts: 0, notes: 0 };
    const where = `You have answered ${plural(said.verdicts, 'event')} and written ${plural(said.notes, 'note')}.`;
    if (t.state === 'working') {
      const steps = t.steps || [];
      put(body, h('p', { class: 'tidy-working', role: 'status' }, h('span', { class: 'tidy-spin', 'aria-hidden': 'true' }),
        t.doing === 'apply' ? 'Making the changes. Only the events they touch are written again. ' : 'The local model is reading your events and notes. This can take a few minutes. ',
        steps.length ? h('span', { class: 'muted' }, steps[steps.length - 1]) : null));
      card.dataset.was = 'working';
      return poll();
    }
    // The storyline changed underneath the page: load it again, once.
    if ((t.state === 'applied' && card.dataset.was === 'working') || ((t.state === 'undone' || t.state === 'regraded') && card.dataset.was === 'sent')) return location.reload();
    if (t.state === 'failed') return fail(t.error || 'It did not work.');
    if (t.state === 'proposed') {
      const p = t.proposal || { changes: [], unclear: [] };
      const picks = h('ol', { class: 'tidy-changes' }, p.changes.map(change));
      const chosen = () => [...picks.querySelectorAll('input[data-change]')].filter((x) => x.checked).map((x) => Number(x.dataset.change));
      put(body,
        p.nothing ? h('p', null, p.nothing) : !p.changes.length ? h('p', null, 'The model found nothing in your notes that calls for a change.')
          : h('p', null, `The model proposes ${plural(p.changes.length, 'change')}. Untick any you do not want. Every other event stays exactly as it is.`),
        p.changes.length ? picks : null,
        (p.unclear || []).length ? h('div', { class: 'tidy-unclear' }, h('h4', null, 'Notes it could not act on'),
          h('ul', null, p.unclear.map((u) => h('li', null, h('strong', null, `Event ${u.event}: `), u.question)))) : null,
        p.dropped ? h('p', { class: 'muted small' }, `${plural(p.dropped, 'proposal')} changed nothing or named a finding that does not exist, and ${p.dropped === 1 ? 'was' : 'were'} left out.`) : null,
        h('div', { class: 'tidy-actions' },
          p.changes.length ? button('Apply the ticked changes', () => { const accept = chosen(); if (accept.length) send('apply', { accept }); }, 'primary') : null,
          button(p.changes.length ? 'Discard the proposal' : 'OK', () => send('discard'))));
      return undefined;
    }
    const sync = (action) => () => { card.dataset.was = 'sent'; send(action); };
    const note = t.state === 'applied' && t.applied ? h('p', { class: 'tidy-done' }, glyph('check'),
      ` Reshuffled: ${plural(t.applied.changed, 'event')} written again`, t.applied.numbers && t.applied.numbers.length ? ` (now event${t.applied.numbers.length > 1 ? 's' : ''} ${t.applied.numbers.join(', ')})` : '',
      `. ${fmtNum(t.applied.was)} events before, ${fmtNum(t.applied.events)} now. Re-grade if you want the likelihood rules applied to everything again.`)
      : t.state === 'undone' ? h('p', { class: 'tidy-done' }, glyph('check'), ' The last reshuffle is undone. The events, your verdicts and notes are as they were.')
      : t.state === 'regraded' ? h('p', { class: 'tidy-done' }, glyph('check'), (t.moved || []).length
        ? [' Re-graded: ', t.moved.map((m, k) => [k ? '; ' : '', `${plural(m.n, 'event')} ${m.from} → ${m.to}`]), '.'] : ' Re-graded: every event keeps its likelihood.')
      : null;
    put(body, note, h('p', { class: 'muted' }, where, said.notes ? ''
      : ' Write a note on any event that is off, such as “this call was part of event 12” or “this was the second visit, for the other computer”, then ask for a reshuffle.'),
      h('div', { class: 'tidy-actions' },
        button('Suggest a reshuffle', () => send('suggest'), 'primary', 'The local model reads every event with your verdicts and notes and proposes changes'),
        button('Re-grade all events', sync('regrade'), '', 'Apply the likelihood rules again. No model is asked and no account is rewritten.'),
        t.can_undo ? button('Undo the last reshuffle', sync('undo'), '', 'Put the events, your verdicts and notes back as they were before it') : null));
    return undefined;
  }

  put(body, h('p', { class: 'muted' }, 'Loading…'));
  kit.api('case/tidy', { id: d.id }).then(draw, (error) => fail(error.message));
  return { node: card, refresh: () => { if (!card.dataset.was) kit.api('case/tidy', { id: d.id }).then((t) => { if (t.state !== 'proposed' && t.state !== 'working') draw(t); }, () => {}); } };
}

function buildCase(ctx, kit, d, state) {
  const jobs = (d.episodes || []).map((ep, i) => {
    const conf = ep.confidence || {};
    const worked = (ep.work_dates || []).filter(isDate).sort();
    const start = isDate(ep.start) ? ep.start : (worked[0] || '');
    const end = isDate(ep.end) ? ep.end : (worked[worked.length - 1] || start);
    const hours = ep.hours || {};
    const verdict = ep.owner && OWNER[ep.owner.verdict] ? ep.owner.verdict : '';
    return { ep, n: i + 1, id: String(ep.id), band: bandOf(conf), score: Number(conf.score) || 0, mode: MODES[ep.mode] ? ep.mode : 'unknown',
      worked, start, end, when: worked.length ? worked[worked.length - 1] : end, lo: Number(hours.low) || 0, hi: Number(hours.high) || 0,
      verdict, text: [ep.title, ep.story, ep.summary, ep.category].join('\n').toLowerCase(), card: null };
  });
  const byId = new Map(jobs.map((j) => [j.id, j]));
  const count = (key) => { const out = new Map(); for (const j of jobs) out.set(key(j), (out.get(key(j)) || 0) + 1); return out; };
  const cats = [...count((j) => j.ep.category || '')].filter(([name]) => name).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  const modes = count((j) => j.mode);
  if (!cats.some(([name]) => name === state.cat)) state.cat = '';
  if (!modes.has(state.mode)) state.mode = '';
  if (!byId.has(state.job)) state.job = '';

  const list = h('div', { class: 'job-cards' });
  const countLine = h('div', { class: 'job-count', role: 'status' });
  const tlHost = h('div');
  let shownIds = new Set(jobs.map((j) => j.id));
  let placed = null;
  let timeline = { dispose() {}, draw() {}, setShown() {}, select() {} };

  // A debounced Find can fire after the owner has moved on: the address must then be left alone.
  const syncUrl = () => { if (ctx.alive()) history.replaceState(null, '', kit.href('case', d.id, stateParams(state))); };
  const cardOf = (j) => { if (!j.card) j.card = buildCard(j, d, kit, onVerdict); return j.card; };
  /** A verdict was saved: redraw that one card, the count line and the timeline. */
  function onVerdict(j, owner) {
    j.ep.owner = owner;
    j.verdict = owner && OWNER[owner.verdict] ? owner.verdict : '';
    const old = j.card;
    j.card = null;
    if (old && old.parentNode) old.replaceWith(cardOf(j));
    placed = null;
    apply(false);
    timeline.draw();
    tidy.refresh();   // the count of answers and notes it shows
  }
  const tidy = tidyCard(ctx, kit, d);

  // Filters. They live in the hash, so a reload or the Back button brings the same list back.
  const cmpBox = selectBox('cmp', state.exactly ? 'exactly' : '', [['', 'at least'], ['exactly', 'exactly']], 'Likelihood: at least, or exactly');
  const likBox = selectBox('lik', state.lik, [['', 'Any'], ...[...WORDS].reverse().map((word, i) => [SLUGS[6 - i], word])], 'Likelihood');
  const catBox = selectBox('cat', state.cat, [['', 'All'], ...cats.map(([name, k]) => [name, `${name} (${k})`])]);
  const modeBox = selectBox('mode', state.mode, [['', 'All'], ...Object.keys(MODES).filter((m) => modes.has(m)).map((m) => [m, `${MODES[m].label} (${modes.get(m)})`])]);
  const openBox = h('input', { type: 'checkbox', name: 'open', checked: state.open });
  const qBox = h('input', { type: 'search', name: 'q', value: state.q, placeholder: 'Words in the title or the story', 'data-slash': true });
  const sortButtons = Object.keys(SORTS).map((key) => h('button', { type: 'button', 'data-sort': key, onclick: () => {
    if (state.sort === key) state.asc = !state.asc; else { state.sort = key; state.asc = false; }
    apply(true);
  } }));
  const filtersOn = () => Boolean(state.lik || state.cat || state.mode || state.open || state.theme || state.q.trim());
  const sets = new Map([...(d.themes || []), ...(d.chapters || [])].map((x) => [x.id, { name: x.name || x.title, ids: new Set(x.events) }]));
  const themeLine = h('p', { class: 'theme-on', hidden: true });
  const clearButton = h('button', { type: 'button', onclick: () => clearFilters() }, 'Clear');

  function readForm() {
    Object.assign(state, { lik: likBox.value, exactly: cmpBox.value === 'exactly', cat: catBox.value, mode: modeBox.value, open: openBox.checked, q: qBox.value });
  }
  function writeForm() {
    likBox.value = state.lik; cmpBox.value = state.exactly ? 'exactly' : ''; catBox.value = state.cat; modeBox.value = state.mode;
    openBox.checked = state.open; qBox.value = state.q;
  }
  function clearFilters() {
    Object.assign(state, { lik: '', exactly: false, cat: '', mode: '', open: false, q: '', theme: '' });
    writeForm();
    apply(true);
  }

  function matches(j, terms) {
    if (state.lik) {
      const want = SLUGS.indexOf(state.lik);
      if (state.exactly ? j.band !== want : j.band < want) return false;
    }
    if (state.cat && j.ep.category !== state.cat) return false;
    if (state.mode && j.mode !== state.mode) return false;
    if (state.open && j.verdict) return false;
    if (state.theme && sets.has(state.theme) && !sets.get(state.theme).ids.has(j.id)) return false;
    return terms.every((term) => j.text.includes(term));
  }

  /** Put exactly these jobs in the list, in this order, touching only the cards that are out of place. */
  function place(shown) {
    const order = shown.map((j) => j.n).join(' ');
    if (order === placed) return;
    placed = order;
    if (!shown.length) {
      put(list, emptyState('No events match these filters', `Loosen or clear them to see all ${plural(jobs.length, 'event')}.`, 'search'));
      return;
    }
    const cards = shown.map(cardOf), keep = new Set(cards);
    for (const el of [...list.childNodes]) if (!keep.has(el)) list.removeChild(el);
    let at = list.firstChild;
    for (const card of cards) { if (card === at) at = at.nextSibling; else list.insertBefore(card, at); }
  }

  function apply(sync) {
    const terms = state.q.toLowerCase().split(/\s+/).filter(Boolean);
    const flip = state.asc ? -1 : 1;
    const byDate = (a, b) => b.when.localeCompare(a.when) || a.n - b.n;
    const order = {
      date: (a, b) => flip * b.when.localeCompare(a.when) || a.n - b.n,
      likelihood: (a, b) => flip * (b.score - a.score) || byDate(a, b),
      hours: (a, b) => flip * (b.hi - a.hi || b.lo - a.lo) || byDate(a, b),
    }[state.sort];
    const shown = jobs.filter((j) => matches(j, terms)).sort(order);
    shownIds = new Set(shown.map((j) => j.id));
    if (state.job && !shownIds.has(state.job)) state.job = '';
    place(shown);

    const timed = shown.filter((j) => j.verdict !== 'no' && (j.lo || j.hi));
    const rejected = shown.filter((j) => j.verdict === 'no').length;
    put(countLine, h('strong', { class: 'num' }, `${fmtNum(shown.length)} of ${plural(jobs.length, 'event')}`),
      timed.length ? h('span', { class: 'muted' }, ' · time estimated for ', plural(timed.length, 'event'), ' shown: ',
        h('span', { class: 'mono' }, hoursRange(timed.reduce((sum, j) => sum + Math.min(j.lo, j.hi), 0), timed.reduce((sum, j) => sum + Math.max(j.lo, j.hi), 0))),
        rejected ? ' (events you rejected are left out)' : '') : null);
    for (const button of sortButtons) {
      const key = button.dataset.sort, on = key === state.sort, way = on && state.asc ? 'asc' : 'desc';
      button.setAttribute('aria-pressed', String(on));
      button.textContent = `${SORTS[key].label}${on ? (state.asc ? ' ↑' : ' ↓') : ''}`;
      button.title = on ? `Sorted by ${SORTS[key].label.toLowerCase()}, ${SORTS[key][way]}. Press again to reverse.` : `Sort by ${SORTS[key].label.toLowerCase()}, ${SORTS[key].desc}`;
    }
    cmpBox.disabled = !state.lik;
    const only = state.theme && sets.get(state.theme);
    themeLine.hidden = !only;
    if (only) put(themeLine, 'Showing only ', h('strong', null, only.name), '. ', h('button', { type: 'button', onclick: () => { state.theme = ''; apply(true); } }, 'Show everything'));
    clearButton.disabled = !filtersOn();
    timeline.setShown(filtersOn() ? shownIds : null);
    if (sync) syncUrl();
  }

  function focusJob(id, opts = {}) {
    const j = byId.get(id);
    if (!j) return;
    if (!shownIds.has(id)) clearFilters();
    const card = cardOf(j);
    for (const el of list.querySelectorAll('.job.is-focus')) el.classList.remove('is-focus');
    card.classList.add('is-focus');
    state.job = id;
    if (opts.sync !== false) syncUrl();
    timeline.select(id);
    card.scrollIntoView({ block: 'start', behavior: opts.smooth === false || calm() ? 'auto' : 'smooth' });
    card.focus({ preventScroll: true });
  }

  const onInput = debounce(() => { if (ctx.alive()) { readForm(); apply(true); } }, 140);
  const form = h('form', { class: 'filters job-filters', 'aria-label': 'Filter the events',
    onsubmit: (event) => { event.preventDefault(); readForm(); apply(true); },
    // `input` fires for the selects, the checkbox and the Find box alike. There is no `change` handler on purpose:
    // it fires when Find loses focus, in the middle of a click on a card, and a rebuild there would swallow the click.
    oninput: (event) => { if (event.target === qBox) onInput(); else { readForm(); apply(true); } } },
  h('div', { class: 'field', role: 'group', 'aria-label': 'Likelihood' }, h('span', { 'aria-hidden': 'true' }, 'Likelihood'), h('div', { class: 'job-pair' }, cmpBox, likBox)),
  h('label', { class: 'field' }, h('span', null, 'Category'), catBox),
  h('label', { class: 'field' }, h('span', null, 'How'), modeBox),
  h('label', { class: 'field grow' }, h('span', null, 'Find'), qBox),
  h('div', { class: 'checks' }, h('label', null, openBox, 'Only events without your verdict')),
  clearButton);

  // Following a link out of a card remembers the card, so Back returns to it.
  list.addEventListener('click', (event) => {
    const link = event.target instanceof Element ? event.target.closest('a[href]') : null;
    const card = link ? link.closest('.job') : null;
    const j = card ? jobs.find((x) => x.card === card) : null;
    if (j && state.job !== j.id) { state.job = j.id; syncUrl(); }
  });

  if (jobs.length) {
    timeline = jobTimeline(tlHost, d, jobs, (j) => focusJob(j.id));
    ctx.onDispose(() => timeline.dispose());
  }
  apply(false);

  const people = d.people || [];
  const introduced = d.introduced || [];
  const nodes = [
    h('div', { class: 'head' }, h('h1', null, d.title || d.id),
      d.about ? h('div', { class: 'sub' }, d.about) : null,
      h('div', { class: 'case-meta' }, h('span', { class: 'mono' }, periodText(d.since, d.until)),
        h('ul', { class: 'chips', 'aria-label': 'People in this storyline' }, d.everyone ? h('li', { class: 'chip' }, 'Everyone you talk to') : null, people.map((name) => h('li', { class: 'chip' }, h('a', { href: kit.href('people', '', { q: name }), title: 'Find this person' }, name))))),
      introduced.length ? h('p', { class: 'muted small' }, 'Passed along inside these conversations and then contacted directly: ',
        introduced.map((x, i) => [i ? '; ' : '', h('span', { class: 'mono' }, x.name), ` (from ${x.passed_along_by})`]), '.') : null,
      jobs.length ? h('a', { class: 'story-enter', href: kit.href('story', d.id) }, icon('play'), 'Travel through this story') : null,
      d.read_once ? null : h('p', { class: 'case-export small' }, h('span', { class: 'muted' }, 'Export every event for billing: '), code(`factory story export ${d.id} events.csv`))),
    statsCard(d),
    howToRead(d, kit),
    recallCard(d, jobs, kit, focusJob),
    chaptersCard(d, kit, (id) => { state.theme = id; apply(true); themeLine.scrollIntoView({ behavior: 'smooth', block: 'center' }); }),
  ];
  if (!jobs.length) {
    nodes.push(emptyState('No work was found in the records read',
      `${fmtNum(d.days_read)} of ${plural(d.days_total, 'active day')} were read and none showed work for these people. Check the names in the storyline, or widen its period.`, 'inbox'));
  } else {
    nodes.push(
      h('section', { class: 'card' },
        h('div', { class: 'card-head' }, h('h2', null, 'When the work was done'),
          h('span', { class: 'muted small right' }, 'One mark per event. Click a mark to open the event.')),
        tlHost,
        h('p', { class: 'muted small tl-note' }, coverNote(d))),
      h('h2', { class: 'job-heading' }, 'Events found in the records'),
      tidy.node,
      form,
      themeLine,
      h('div', { class: 'job-bar' }, countLine,
        h('div', { class: 'seg', role: 'group', 'aria-label': 'Sort the events' }, h('span', { class: 'seg-label', 'aria-hidden': 'true' }, 'Sort'), sortButtons)),
      list);
  }
  // ready() runs once the nodes are in the page. The strip is drawn first: drawn later, it would push the card down again.
  return { nodes, ready() { timeline.draw(); if (state.job) focusJob(state.job, { smooth: false, sync: false }); } };
}

/** Route #/case/<id>: the account itself. */
export async function caseView(ctx, kit) {
  const id = ctx.arg;
  const box = h('div', { class: 'case-page' });
  ctx.root.append(h('div', { class: 'crumb' }, h('a', { href: kit.href('cases') }, 'Storylines'), ' /'), box);
  kit.setTitle('Storyline');
  if (!id) {
    box.append(emptyState('Which storyline?', h('a', { href: kit.href('cases') }, 'See the list of storylines'), 'inbox'));
    return;
  }
  await kit.load(ctx, box, async () => {
    let d;
    try {
      d = await kit.api('case', { id });
    } catch (error) {
      // Tell "not read yet" and "no such case" apart from a real failure, without parsing the message.
      let known = null;
      try { known = ((await kit.api('cases')).cases || []).find((c) => c.id === id) || false; } catch { /* report the first error */ }
      if (known && !known.ready) {
        kit.setTitle(known.title || id);
        return emptyState(`“${known.title || id}” has not been read yet`,
          h('span', null, 'Run ', code(`factory story run ${known.id}`), ' in a terminal, then reload this page. The model on this machine reads the records; nothing leaves it.'), 'inbox');
      }
      if (known === false) return emptyState('There is no such storyline', h('a', { href: kit.href('cases') }, 'See the list of storylines'), 'inbox');
      throw error;
    }
    kit.setTitle(d.title || id);
    const page = buildCase(ctx, kit, d, readState(ctx.params));
    requestAnimationFrame(() => { if (ctx.alive()) page.ready(); });
    return page.nodes;
  }, 'tiles');
}
