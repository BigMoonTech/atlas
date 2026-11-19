// The day replay: one day of the owner's life as a time-animated map, a
// timeline and a contact log, laid out like a small command console.
//
// There is no basemap and this file must never gain one. Positions are
// projected (Web Mercator) onto a canvas and oriented by a latitude/longitude
// grid, a scale bar, a north mark, home, and the place names the server worked
// out offline. Nothing is fetched: no tiles, no geocoder, no fonts.
//
// The input is the engine-neutral "day document" built by dashboard/track.py.
// Times in it are `t`: seconds of the wall clock since local midnight.

import { h, icon, onTheme, fmtDay, fmtDuration } from './ui.js';

const DAY = 86400;
const GAP_S = 20 * 60;      // two fixes further apart than this are not joined by a solid line
const SAME_SITE_KM = 0.15;  // stops this close together are drawn as one ring
const MIN_SPAN_M = 400;     // a day spent within ~200 m still gets a readable extent
const MAX_SCALE = 256 * 2 ** 21;
const EARTH = 40075016.686; // metres round the equator
const STEPS = [90, 45, 30, 15, 10, 5, 2, 1, 0.5, 0.25, 0.1, 0.05, 0.02, 0.01, 0.005, 0.002, 0.001, 0.0005];
const AXIS_STEPS = [300, 900, 1800, 3600, 7200, 10800, 21600, 43200];
const SPEEDS = [[60, '1 min/s'], [300, '5 min/s'], [1200, '20 min/s'], [3600, '1 h/s']];
const LOOKS = [['standard', 'Standard'], ['nv', 'Night vision'], ['amber', 'Amber']];
const LOOK_KEY = 'factory-replay-look';
const MAX_LOG = 200;
const UNKNOWN_H = 5 / 60;   // more of the day than this without a stop or a move, and "away" is only a lower bound
const SOLID = 0, GUESS = 1, NONE = 2; // how two consecutive points are joined
const LANES = [['Movement', 'Move'], ['Messages in', 'In'], ['Messages out', 'Out'], ['Calls', 'Calls'], ['Photos', 'Photo']];
const CALL_WORDS = { in: 'Incoming call', out: 'Outgoing call', missed: 'Missed call', rejected: 'Rejected call',
  blocked: 'Blocked call', voicemail: 'Call sent to voicemail' };
const NOTE = 'Drawn on this machine from your own records. No map service is contacted.';

// ------------------------------------------------------------- pure helpers --

const lonToX = (lon) => (lon + 180) / 360;
const latToY = (lat) => {
  const clamped = Math.max(-85.05, Math.min(85.05, lat));
  return 0.5 - Math.log(Math.tan(Math.PI / 4 + (clamped * Math.PI) / 360)) / (2 * Math.PI);
};
const xToLon = (x) => x * 360 - 180;
const yToLat = (y) => (Math.atan(Math.sinh(Math.PI * (1 - 2 * y))) * 180) / Math.PI;
const rad = (deg) => (deg * Math.PI) / 180;
const pad2 = (n) => String(n).padStart(2, '0');
const clamp = (v, low, high) => Math.max(low, Math.min(high, v));

function kmBetween(lat1, lon1, lat2, lon2) {
  const a = Math.sin(rad(lat2 - lat1) / 2) ** 2 + Math.cos(rad(lat1)) * Math.cos(rad(lat2)) * Math.sin(rad(lon2 - lon1) / 2) ** 2;
  return 6371 * 2 * Math.asin(Math.sqrt(Math.min(1, a)));
}

/** "09:05:00" (or "09:05") for a `t`; midnight at the end of the day reads 24:00. */
function clock(t, seconds = true) {
  const total = clamp(Math.floor(Number(t) || 0), 0, DAY);
  const base = `${pad2(Math.floor(total / 3600))}:${pad2(Math.floor((total % 3600) / 60))}`;
  return seconds ? `${base}:${pad2(total % 60)}` : base;
}

function span(seconds) {
  const minutes = Math.round(Math.max(0, seconds) / 60);
  if (minutes < 1) return 'under a minute';
  const hrs = Math.floor(minutes / 60), min = minutes % 60;
  if (!hrs) return `${min} min`;
  return min ? `${hrs} h ${pad2(min)} min` : `${hrs} h`;
}

function distanceText(km) {
  if (km == null || !Number.isFinite(km)) return '';
  if (km < 1) return `${Math.round((km * 1000) / 10) * 10} m`;
  return km < 100 ? `${km.toFixed(1)} km` : `${Math.round(km).toLocaleString()} km`;
}

function dms(value, positive, negative) {
  const abs = Math.abs(value);
  let deg = Math.floor(abs), min = Math.floor((abs - deg) * 60);
  let sec = Math.round(((abs - deg) * 60 - min) * 600) / 10;
  if (sec >= 60) { sec = 0; min += 1; }
  if (min >= 60) { min = 0; deg += 1; }
  return `${deg}°${pad2(min)}′${sec.toFixed(1).padStart(4, '0')}″${value < 0 ? negative : positive}`;
}

function degreeLabel(value, positive, negative, step) {
  const digits = step >= 1 ? 0 : Math.min(4, Math.ceil(-Math.log10(step)));
  return `${Math.abs(value).toFixed(digits)}°${value === 0 ? '' : value > 0 ? positive : negative}`;
}

function niceDistance(metres) {
  const pow = 10 ** Math.floor(Math.log10(metres));
  const nice = [5, 2, 1].map((k) => k * pow).find((v) => v <= metres) || pow;
  return { metres: nice, label: nice >= 1000 ? `${nice / 1000} km` : `${nice} m` };
}

/** Index of the first entry greater than `value` in a sorted array. */
function upper(sorted, value) {
  let low = 0, high = sorted.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if (sorted[mid] <= value) low = mid + 1; else high = mid;
  }
  return low;
}

// The document is turned into typed arrays once and remembered, so the exported
// functions stay pure in their arguments and cheap to call every frame.
const prepared = new WeakMap();

function prepare(doc) {
  let p = prepared.get(doc);
  if (p) return p;
  const num = Number.isFinite;
  const stops = (doc.stops || []).filter((s) => s && num(s.from) && num(s.to) && num(s.lat) && num(s.lon))
    .slice().sort((a, b) => a.from - b.from);
  const moves = (doc.moves || []).filter((m) => m && num(m.from) && num(m.to)).slice().sort((a, b) => a.from - b.from);
  let raw = (doc.points || []).filter((q) => Array.isArray(q) && num(q[0]) && num(q[1]) && num(q[2]))
    .slice().sort((a, b) => a[0] - b[0]);
  // Stops but no recorded points: the stops themselves are the only positions known.
  if (!raw.length) {
    // Sorted, because stops can overlap (two devices each keeping a timeline) and everything below searches by time.
    raw = stops.flatMap((s) => (s.to > s.from ? [[s.from, s.lat, s.lon, 'visit'], [s.to, s.lat, s.lon, 'visit']]
      : [[s.from, s.lat, s.lon, 'visit']])).sort((a, b) => a[0] - b[0]);
  }
  const n = raw.length;
  const t = new Float64Array(n), lat = new Float64Array(n), lon = new Float64Array(n);
  const x = new Float64Array(n), y = new Float64Array(n), fix = new Uint8Array(n), seg = new Uint8Array(Math.max(0, n - 1));
  const photos = [];
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  const grow = (px, py) => { if (px < minX) minX = px; if (px > maxX) maxX = px; if (py < minY) minY = py; if (py > maxY) maxY = py; };
  raw.forEach((q, i) => {
    t[i] = q[0]; lat[i] = q[1]; lon[i] = q[2]; x[i] = lonToX(q[2]); y[i] = latToY(q[1]);
    fix[i] = q[3] === 'visit' || q[3] === 'move' ? 0 : 1; // a recorded fix, as against the corner of a stop or a move
    if (q[3] === 'photo') photos.push(i);
    grow(x[i], y[i]);
  });
  for (let i = 0; i < n - 1; i += 1) {
    const same = Math.abs(lat[i + 1] - lat[i]) < 1e-6 && Math.abs(lon[i + 1] - lon[i]) < 1e-6;
    // Solid only where the route was recorded: close in time, and at least one end a real fix.
    seg[i] = same ? NONE : (t[i + 1] - t[i] > GAP_S || (!fix[i] && !fix[i + 1]) ? GUESS : SOLID);
  }
  // Stops at one spot (leaving home and coming back) share a ring on the map.
  const sites = [];
  for (const s of stops) {
    grow(lonToX(s.lon), latToY(s.lat));
    let site = sites.find((o) => (o.home && s.home) || kmBetween(o.lat, o.lon, s.lat, s.lon) < SAME_SITE_KM);
    if (!site) {
      site = { lat: s.lat, lon: s.lon, x: lonToX(s.lon), y: latToY(s.lat), home: Boolean(s.home), place: s.place || null, stops: [], dwell: 0 };
      sites.push(site);
    }
    site.place = site.place || s.place || null;
    site.stops.push(s);
    site.dwell += Math.max(0, s.to - s.from);
  }
  p = { n, t, lat, lon, x, y, seg, photos, stops, moves, sites, box: n || stops.length ? { minX, maxX, minY, maxY } : null };
  prepared.set(doc, p);
  return p;
}

// A stay that midnight cuts has no arrival or no departure on this day, so it is not
// given a length or a clock time it did not have. Documents without the flags fall back
// to the edge of the day.
const cutBefore = (s) => (s.began_before != null ? Boolean(s.began_before) : s.from <= 0);
const cutAfter = (s) => (s.ends_after != null ? Boolean(s.ends_after) : s.to >= DAY);

/** "for 3 h 30 min", or what can honestly be said of a stay that runs over midnight. */
function stayText(s) {
  const before = cutBefore(s), after = cutAfter(s);
  if (before && after) return 'all day';
  if (before) return 'since before midnight';
  return after ? 'until after midnight' : `for ${span(s.to - s.from)}`;
}

/** "09:00–12:30", with the end that is only midnight left out. */
function stayClock(s) {
  const before = cutBefore(s), after = cutAfter(s);
  if (before && after) return 'all day';
  if (before) return `until ${clock(s.to, false)}`;
  return after ? `from ${clock(s.from, false)}` : `${clock(s.from, false)}–${clock(s.to, false)}`;
}

function stopLine(s) {
  const where = s.home ? 'At home' : `At ${s.place || 'an unnamed place'}`;
  if (!cutBefore(s) && !cutAfter(s)) return `${stayClock(s)} · ${where} · ${span(s.to - s.from)}`;
  return [...new Set([stayClock(s), where, stayText(s)])].join(' · ');
}

/** A move in words. A distance nobody measured is called what it is: a straight line. */
function moveLine(m) {
  let text = `${clock(m.from, false)}–${clock(m.to, false)} · Moving${m.how && m.how !== 'moving' ? ` · ${m.how}` : ''}`;
  if (m.km != null) {
    text += m.km_measured ? ` · ${distanceText(m.km)}` : ` · about ${distanceText(m.km)} straight line`;
    if (m.began_before || m.ends_after) text += ', for the whole move across midnight';
  }
  return text;
}

function stopAt(stops, t) {
  return stops.find((s) => t >= s.from && t < s.to) || null;
}

function stopEndingAt(stops, t) {
  return stops.find((s) => t >= s.from && t <= s.to) || null;
}

/**
 * positionAt(doc, t) -> { lat, lon, estimated, along, index } | null
 *
 * Where the owner was at second `t` of the day. Between two recorded fixes
 * the position is interpolated along the straight line the map draws.
 * `estimated` is true when that line is only a guess (a gap of more than 20
 * minutes, or two stop corners with nothing recorded between them). `along`
 * says the position lies on the segment after point `index`. Null when the
 * records say nothing about that time.
 */
function positionAt(doc, t) {
  const p = prepare(doc);
  const stop = stopAt(p.stops, t) || stopEndingAt(p.stops, t);
  const atStop = () => (stop ? { lat: stop.lat, lon: stop.lon, estimated: false, along: false, index: -1 } : null);
  if (!p.n) return atStop();
  const i = upper(p.t, t) - 1;
  if (i < 0) return atStop();
  if (i >= p.n - 1) {
    if (p.t[i] === t) return { lat: p.lat[i], lon: p.lon[i], estimated: false, along: false, index: i };
    return atStop();
  }
  const kind = p.seg[i], gap = p.t[i + 1] - p.t[i];
  if (kind === NONE) return { lat: p.lat[i], lon: p.lon[i], estimated: gap > GAP_S && !stop, along: false, index: i };
  if (kind === GUESS && stop) return { lat: stop.lat, lon: stop.lon, estimated: false, along: false, index: i };
  const f = gap > 0 ? (t - p.t[i]) / gap : 0;
  return { lat: yToLat(p.y[i] + (p.y[i + 1] - p.y[i]) * f), lon: xToLon(p.x[i] + (p.x[i + 1] - p.x[i]) * f),
    estimated: kind === GUESS, along: true, index: i };
}

/**
 * stateAt(doc, t) -> { kind, text, stop?, move? }
 * kind is 'home' | 'stop' | 'move' | 'track' | 'unknown'; text is the line the HUD shows.
 */
function stateAt(doc, t) {
  const p = prepare(doc);
  const inMove = (m) => t >= m.from && t < m.to;
  const stop = stopAt(p.stops, t);
  const move = stop ? null : (p.moves.find(inMove) || null);
  const resting = stop || (move ? null : stopEndingAt(p.stops, t));
  if (resting) {
    if (resting.home) return { kind: 'home', text: 'At home', stop: resting };
    return { kind: 'stop', text: `At ${resting.place || 'an unnamed place'} ${stayText(resting)}`, stop: resting };
  }
  const moving = move || p.moves.find((m) => t >= m.from && t <= m.to);
  if (moving) {
    const how = moving.how && moving.how !== 'moving' ? ` · ${moving.how}` : '';
    return { kind: 'move', text: `Moving${how}`, move: moving };
  }
  const pos = positionAt(doc, t);
  if (pos && !pos.estimated) {
    const i = pos.index;
    const going = pos.along && kmBetween(p.lat[i], p.lon[i], p.lat[i + 1], p.lon[i + 1]) > 0.03;
    return { kind: 'track', text: going ? 'Moving' : 'Position recorded' };
  }
  return { kind: 'unknown', text: 'No position recorded' };
}

function laneOf(e) {
  if (e.type === 'message') return e.direction === 'out' ? 2 : 1;
  return e.type === 'photo' ? 4 : 3;
}

function describe(e) {
  const many = e.n > 1 ? ` (${e.n})` : '';
  if (e.type === 'message') {
    if (e.direction === 'out') return `Message${e.n > 1 ? 's' : ''} to ${e.thread || e.who || 'someone'}${many}`;
    return `Message${e.n > 1 ? 's' : ''} from ${e.who || 'someone'}${e.group && e.thread ? ` in ${e.thread}` : ''}${many}`;
  }
  if (e.type === 'photo') return `${e.n} photo${e.n === 1 ? '' : 's'} taken${e.located ? `, ${e.located} with a location` : ''}`;
  const who = e.who || 'an unknown number';
  const length = e.duration_s ? ` · ${fmtDuration(e.duration_s)}` : '';
  if (e.type === 'voicemail') return `Voicemail from ${who}${length}`;
  return `${CALL_WORDS[e.direction] || 'Call'} ${e.direction === 'out' ? 'to' : 'from'} ${who}${length}`;
}

function readColors(el) {
  const css = getComputedStyle(el);
  const get = (name) => css.getPropertyValue(name).trim();
  return { bg: get('--rp-bg'), grid: get('--rp-grid'), ink: get('--rp-ink'), dim: get('--rp-dim'), track: get('--rp-track'),
    faint: get('--rp-faint'), guess: get('--rp-guess'), glow: get('--rp-glow'), now: get('--rp-now'), home: get('--rp-home'),
    stop: get('--rp-stop'), label: get('--rp-label'), band: get('--rp-band'), msgIn: get('--rp-in'), msgOut: get('--rp-out'),
    call: get('--rp-call'), miss: get('--rp-miss'), vm: get('--rp-vm'), photo: get('--rp-photo'),
    font: get('--mono') || 'monospace' };
}

// -------------------------------------------------------------------- replay --

/**
 * createReplay(doc, kit) -> { node, destroy() } | null
 *
 * `doc` is a day document; `kit` is { href(name, arg, params), personLink(id, name) } from app.js.
 * Null when the day has no positions and no contacts, so there is nothing to replay.
 */
function createReplay(doc, kit = {}) {
  if (!doc || typeof doc !== 'object') return null;
  const p = prepare(doc);
  const events = (doc.events || []).filter((e) => e && Number.isFinite(e.t)).slice().sort((a, b) => a.t - b.t);
  const eventTimes = Float64Array.from(events, (e) => e.t);
  const hasTrack = p.n > 0;
  if (!hasTrack && !events.length) return null;

  const summary = doc.summary || {};
  const home = doc.home && Number.isFinite(doc.home.lat) && Number.isFinite(doc.home.lon) ? doc.home : null;
  const ac = new AbortController();
  const on = (target, type, fn, options) => target.addEventListener(type, fn, { ...options, signal: ac.signal });
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)');

  // Every moment worth stepping to: contacts, departures and arrivals.
  const marks = [...new Set([...events.map((e) => e.t), ...p.stops.flatMap((s) => [s.from, s.to]),
    ...p.moves.flatMap((m) => [m.from, m.to])].filter((t) => t > 0 && t < DAY))].sort((a, b) => a - b);
  const firstMark = summary.first_t != null ? summary.first_t : (marks.length ? marks[0] : null);
  const lastMark = summary.last_t != null ? summary.last_t : (marks.length ? marks[marks.length - 1] : null);
  const firstMove = (() => {
    if (p.moves.length) return p.moves[0].from;
    for (let i = 1; i < p.n; i += 1) if (kmBetween(p.lat[0], p.lon[0], p.lat[i], p.lon[i]) > 0.05) return p.t[i - 1];
    return null;
  })();
  const activeWindow = (() => {
    if (firstMark == null || lastMark == null) return null;
    const margin = Math.max(900, (lastMark - firstMark) * 0.05);
    let from = Math.max(0, firstMark - margin), to = Math.min(DAY, lastMark + margin);
    if (to - from < 3600) { from = Math.max(0, Math.min(DAY - 3600, (from + to) / 2 - 1800)); to = from + 3600; }
    from = Math.floor(from / 900) * 900; to = Math.ceil(to / 900) * 900;
    return to - from < DAY ? { from, to } : null;
  })();

  let now = clamp((firstMark == null ? 0 : firstMark) - 300, 0, DAY);
  let win = { from: 0, to: DAY };
  let playing = false, speed = 300;
  let raf = 0, lastTick = 0, tween = null, destroyed = false;
  let colors = null;

  // ------------------------------------------------------------------ nodes --

  const shown = new Map();
  const say = (el, text) => { if (shown.get(el) !== text) { shown.set(el, text); el.textContent = text; } };
  const button = (attrs, ...kids) => h('button', { type: 'button', ...attrs }, kids);
  const fact = (label, value, note) => (value ? h('span', null, h('i', null, label), value, note ? h('small', null, note) : null) : null);
  const facts = () => {
    // "Distance" is only what was recorded: the legs the map draws solid, or what the timeline
    // measured for the day's moves. Straight lines across the gaps are named as such beside it.
    const recorded = Math.max(Number(doc.distance_recorded_km) || 0, Number(summary.moved_km) || 0);
    const guessed = (Number(doc.distance_km) || 0) - recorded;
    const across = guessed > 0.1 ? `${recorded > 0 ? '+ ' : ''}${distanceText(guessed)} straight-line across gaps` : '';
    // Hours that no stop or move covers could have been spent anywhere, so the figure is then a floor.
    const unknown = Number(summary.unaccounted_h) || 0, floor = unknown > UNKNOWN_H;
    return [
      hasTrack ? fact('Distance', recorded > 0 || !across ? distanceText(recorded) || '0 m' : 'none recorded', across) : null,
      summary.away_h != null ? fact(floor ? 'Away, at least' : 'Away', span(summary.away_h * 3600).replace('under a minute', '0 min'),
        floor ? `${span(unknown * 3600)} unaccounted for` : '') : null,
      hasTrack ? fact('Stops', String(summary.stops != null ? summary.stops : p.stops.filter((s) => !s.home).length)) : null,
      fact('Contacts', String(summary.contacts != null ? summary.contacts
        : new Set(events.filter((e) => e.type !== 'photo').map((e) => e.thread || e.who || e.conversation_key || e.person)).size)),
    ];
  };

  const mapCanvas = h('canvas', { class: 'replay-map', tabindex: '0', role: 'img',
    'aria-label': 'Map of where you were on this day, with no background map. The same facts are in the readout over the map, the timeline and the contact log.' });
  const pulse = h('i', { class: 'replay-pulse hidden', 'aria-hidden': 'true' });
  const hudClock = h('b', { class: 'replay-clock' });
  const hudPosTag = h('span', { class: 'replay-tag' }, 'Position');
  const hudDms = h('span', { class: 'replay-coords' }), hudDec = h('span', { class: 'replay-dim replay-extra' });
  const hudState = h('b'), hudHome = h('span', { class: 'replay-dim' });
  const hudPanels = [
    h('div', { class: 'replay-hud tl' }, h('span', { class: 'replay-tag' }, fmtDay(doc.date) || doc.date), hudClock),
    h('div', { class: 'replay-hud tr' }, hudPosTag, hudDms, hudDec),
    h('div', { class: 'replay-hud bl' }, hudState, hudHome),
    h('div', { class: 'replay-hud br' }, facts()),
  ];
  const stage = hasTrack ? h('div', { class: 'replay-stage' },
    mapCanvas, h('div', { class: 'replay-scan', 'aria-hidden': 'true' }),
    ['tl', 'tr', 'bl', 'br'].map((corner) => h('i', { class: `replay-bracket ${corner}`, 'aria-hidden': 'true' })),
    pulse,
    hudPanels,
    h('div', { class: 'replay-tools' },
      button({ title: 'Zoom in (+)', 'aria-label': 'Zoom in', dataset: { zoom: 'in' } }, '+'),
      button({ title: 'Zoom out (-)', 'aria-label': 'Zoom out', dataset: { zoom: 'out' } }, '−'),
      button({ title: 'Fit the whole day (0)', 'aria-label': 'Fit the whole day', dataset: { zoom: 'fit' } }, '⤢'))) : null;

  const playButton = button({ class: 'primary replay-play', 'aria-label': 'Play' }, icon('play', 'solid'), h('span', null, 'Play'));
  // role=timer: a clock that changes every frame must not be announced the way an <output> (a live region) is.
  const readout = h('span', { class: 'replay-readout num', role: 'timer', 'aria-label': 'Time shown' });
  const speedSelect = h('select', { 'aria-label': 'Playback speed' },
    SPEEDS.map(([value, text]) => h('option', { value: String(value), selected: value === speed }, text)));
  const firstButton = button({ disabled: firstMove == null, title: 'Jump to the first movement of the day' }, 'First movement');
  const windowButton = button({ 'aria-pressed': 'false', disabled: !activeWindow, title: 'Show only the hours in which something happened' }, 'Active hours');
  const lookButtons = LOOKS.map(([key, text]) => button({ 'aria-pressed': 'false', dataset: { look: key } }, text));
  const transport = h('div', { class: 'replay-transport' },
    playButton,
    button({ title: 'Previous event or stop ([)', 'aria-label': 'Previous event or stop', dataset: { step: '-1' } }, '‹'),
    button({ title: 'Next event or stop (])', 'aria-label': 'Next event or stop', dataset: { step: '1' } }, '›'),
    readout, speedSelect, firstButton, windowButton,
    hasTrack ? h('div', { class: 'replay-looks', role: 'group', 'aria-label': 'Sensor look' }, h('span', { class: 'replay-tag' }, 'Look'), lookButtons) : null);

  const lanesCanvas = h('canvas', { class: 'replay-lanes', tabindex: '0', role: 'slider', 'aria-label': 'Time of day',
    'aria-orientation': 'horizontal', 'aria-valuemin': '0', 'aria-valuemax': String(DAY), 'aria-valuenow': '0' });
  const IDLE = 'Drag the timeline to scrub. Space plays or pauses; [ and ] step between events and stops.';
  const status = h('div', { class: 'replay-status num', role: 'status' }, IDLE);
  const logCount = h('span', { class: 'muted small right num' });
  const logNote = h('li', { class: 'replay-none muted small' });
  const logList = h('ol', { class: 'replay-log', tabindex: '-1', 'aria-label': 'Contacts up to the time shown, newest first' }, logNote);
  const node = h('section', { class: 'card replay', 'aria-label': 'Replay of this day' },
    h('div', { class: 'card-head' }, h('h2', null, 'Day replay'), h('span', { class: 'muted small right' }, NOTE)),
    stage,
    hasTrack ? h('div', { class: 'replay-facts' }, facts()) : h('p', { class: 'muted small' }, 'No location is recorded for this day. The timeline shows who you were in contact with.'),
    transport,
    h('div', { class: 'replay-lower' },
      h('div', { class: 'replay-timeline' }, lanesCanvas, status),
      h('div', { class: 'replay-contacts' }, h('div', { class: 'card-head' }, h('h2', null, 'Contact log'), logCount), logList)),
    doc.timezone_note ? h('p', { class: 'muted small' }, doc.timezone_note) : null,
    doc.truncated ? h('p', { class: 'muted small' }, 'This day has more recorded positions than are drawn; the track was thinned evenly.') : null,
    doc.events_truncated ? h('p', { class: 'muted small' }, 'This day has more contacts than fit on the timeline; the latest are left out.') : null);

  // ------------------------------------------------------------------- look --

  let look = 'standard';
  try {
    const saved = sessionStorage.getItem(LOOK_KEY);
    if (LOOKS.some(([key]) => key === saved)) look = saved;
  } catch { /* storage blocked: the look lasts until the page changes */ }
  function setLook(next, remember) {
    look = next;
    for (const [key] of LOOKS) node.classList.toggle(`look-${key}`, key === look);
    for (const el of lookButtons) el.setAttribute('aria-pressed', el.dataset.look === look ? 'true' : 'false');
    if (remember) { try { sessionStorage.setItem(LOOK_KEY, look); } catch { /* as above */ } }
    colors = null;
    requestDraw();
  }

  // -------------------------------------------------------------------- map --

  const mctx = mapCanvas.getContext('2d');
  let size = { w: 0, h: 0 };
  let view = { cx: 0.5, cy: 0.5, scale: 512 };
  let framed = false;   // the view still shows the whole day, untouched by the owner

  const toScreen = (wx, wy) => [(wx - view.cx) * view.scale + size.w / 2, (wy - view.cy) * view.scale + size.h / 2];
  const toWorld = (sx, sy) => [(sx - size.w / 2) / view.scale + view.cx, (sy - size.h / 2) / view.scale + view.cy];

  function clampView() {
    view.scale = Math.max(Math.min(size.w, size.h) * 0.9, Math.min(MAX_SCALE, view.scale));
    view.cx = clamp(view.cx, 0, 1);
    view.cy = clamp(view.cy, 0, 1);
  }

  function fit() {
    if (!size.w || !p.box) return;
    const { minX, maxX, minY, maxY } = p.box;
    const cx = (minX + maxX) / 2, cy = (minY + maxY) / 2;
    const least = MIN_SPAN_M / (EARTH * Math.max(0.05, Math.cos(rad(yToLat(cy)))));
    // Room for the HUD panels, which are taller along the bottom edge, so the first view never hides a stop behind one.
    const padX = Math.min(96, size.w * 0.16), padTop = Math.min(84, size.h * 0.2), padBottom = Math.min(150, size.h * 0.34);
    const scale = Math.min((size.w - 2 * padX) / Math.max(maxX - minX, least), (size.h - padTop - padBottom) / Math.max(maxY - minY, least));
    view = { cx, cy: cy + (padBottom - padTop) / 2 / scale, scale };
    clampView();
    framed = true;
    tween = null;
    requestDraw();
  }

  function zoomAt(factor, sx, sy) {
    const [wx, wy] = toWorld(sx, sy);
    view.scale *= factor;
    clampView();
    view.cx = wx - (sx - size.w / 2) / view.scale;
    view.cy = wy - (sy - size.h / 2) / view.scale;
    clampView();
    framed = false;
    requestDraw();
  }

  /** Ease a zoom over ~180 ms so buttons, keys and double-click do not jump. */
  function zoomSmooth(factor, sx = size.w / 2, sy = size.h / 2) {
    if (reduce.matches) { zoomAt(factor, sx, sy); return; }
    const from = view.scale, to = Math.max(Math.min(size.w, size.h) * 0.9, Math.min(MAX_SCALE, from * factor));
    tween = { from, to, sx, sy, started: 0 };
    requestDraw();
  }

  // Where the four read-outs sit over the canvas, so that the scale bar and the stop labels can
  // keep clear of them. Read only from the resize observer, when layout is already settled, so a
  // frame never has to force one.
  let hudBoxes = [];
  function measureHud() {
    hudBoxes = hudPanels
      .map((el) => ({ left: el.offsetLeft, right: el.offsetLeft + el.offsetWidth, top: el.offsetTop, bottom: el.offsetTop + el.offsetHeight }))
      .filter((box) => box.right > box.left && box.bottom > box.top);   // one that is not displayed measures as nothing
    requestDraw();
  }

  function resizeMap() {
    const box = mapCanvas.getBoundingClientRect(), ratio = window.devicePixelRatio || 1;
    const first = !size.w;
    size = { w: Math.max(0, box.width), h: Math.max(0, box.height) };
    if (!size.w || !size.h) { size = { w: 0, h: 0 }; return; }
    mapCanvas.width = Math.round(size.w * ratio);
    mapCanvas.height = Math.round(size.h * ratio);
    mctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    colors = null;
    measureHud();   // the read-outs are anchored to the corners, so they moved with the stage
    if (first || framed) fit(); else { clampView(); requestDraw(); }
  }

  function drawGrid(ctx, c) {
    const [west, north] = toWorld(0, 0), [east, south] = toWorld(size.w, size.h);
    const perDegree = view.scale / 360;
    const step = [...STEPS].reverse().find((d) => d * perDegree >= 90) || 90;
    ctx.lineWidth = 1; ctx.strokeStyle = c.grid; ctx.fillStyle = c.dim; ctx.setLineDash([]);
    ctx.font = `11px ${c.font}`; ctx.textBaseline = 'alphabetic'; ctx.textAlign = 'left';
    const lon0 = Math.max(-180, Math.ceil(xToLon(west) / step) * step), lon1 = Math.min(180, xToLon(east));
    for (let lon = lon0; lon <= lon1 + 1e-9; lon += step) {
      const [sx] = toScreen(lonToX(lon), 0);
      ctx.beginPath(); ctx.moveTo(Math.round(sx) + 0.5, 0); ctx.lineTo(Math.round(sx) + 0.5, size.h); ctx.stroke();
      ctx.fillText(degreeLabel(Math.round(lon / step) * step, 'E', 'W', step), sx + 4, size.h - 6);
    }
    const lat1 = Math.min(85, yToLat(north)), lat0 = Math.max(-85, Math.ceil(yToLat(south) / step) * step);
    for (let lat = lat0; lat <= lat1 + 1e-9; lat += step) {
      const [, sy] = toScreen(0, latToY(lat));
      ctx.beginPath(); ctx.moveTo(0, Math.round(sy) + 0.5); ctx.lineTo(size.w, Math.round(sy) + 0.5); ctx.stroke();
      ctx.fillText(degreeLabel(Math.round(lat / step) * step, 'N', 'S', step), 6, sy - 4);
    }
  }

  /**
   * Where the scale bar goes: along the bottom, as near the centre as the two bottom read-outs
   * leave room for, and just above them when they leave none. `x`, `y` is the left end of the bar.
   */
  function placeScale() {
    const metresPerPx = (EARTH * Math.cos(rad(yToLat(view.cy)))) / view.scale;
    if (!(metresPerPx > 0)) return null;
    const bar = niceDistance(metresPerPx * 110), px = bar.metres / metresPerPx;
    const mark = 26, gap = 12;                       // room for the north mark, and air round the read-outs
    const below = hudBoxes.filter((box) => box.top > size.h / 2);
    let low = 6 + gap + mark, high = size.w - 6 - gap - px, ceiling = size.h;
    for (const box of below) {
      if (box.left + box.right < size.w) low = Math.max(low, box.right + gap + mark);
      else high = Math.min(high, box.left - gap - px);
      ceiling = Math.min(ceiling, box.top);
    }
    const centred = (size.w - px) / 2 + mark / 2, fits = high >= low || !below.length;
    return { label: bar.label, px,
      x: clamp(centred, fits ? low : mark + 6, Math.max(mark + 6, fits ? high : size.w - px - 6)),
      y: fits ? size.h - 24 : Math.max(40, ceiling - gap) };
  }

  /** Scale bar with a north mark to its left. */
  function drawScale(ctx, c, scale) {
    if (!scale) return;
    const { x, y, px } = scale;
    ctx.strokeStyle = c.dim; ctx.fillStyle = c.dim; ctx.lineWidth = 1.5; ctx.setLineDash([]);
    ctx.beginPath(); ctx.moveTo(x, y - 4); ctx.lineTo(x, y); ctx.lineTo(x + px, y); ctx.lineTo(x + px, y - 4); ctx.stroke();
    ctx.font = `11px ${c.font}`; ctx.textAlign = 'center'; ctx.textBaseline = 'alphabetic';
    ctx.fillText(scale.label, x + px / 2, y - 7);
    const nx = x - 20;
    ctx.beginPath(); ctx.moveTo(nx, y - 16); ctx.lineTo(nx + 4.5, y - 4); ctx.lineTo(nx, y - 7); ctx.lineTo(nx - 4.5, y - 4); ctx.closePath(); ctx.fill();
    ctx.font = `700 10px ${c.font}`;
    ctx.fillText('N', nx, y - 19);
  }

  /** Stroke every segment of one kind between points i0 and i1, then the part-segment that ends at `tail`. */
  function trace(ctx, i0, i1, kind, tail) {
    const { x, y, seg } = p, s = view.scale, ox = size.w / 2 - view.cx * s, oy = size.h / 2 - view.cy * s;
    const right = size.w + 40, bottom = size.h + 40;
    ctx.beginPath();
    let pen = -1, lx = 0, ly = 0;
    for (let k = i0; k < i1; k += 1) {
      if (seg[k] !== kind) continue;
      const ax = x[k] * s + ox, ay = y[k] * s + oy, bx = x[k + 1] * s + ox, by = y[k + 1] * s + oy;
      if ((ax < -40 && bx < -40) || (ax > right && bx > right) || (ay < -40 && by < -40) || (ay > bottom && by > bottom)) continue;
      if (pen !== k) { ctx.moveTo(ax, ay); lx = ax; ly = ay; }
      // Points closer than a pixel add nothing but work.
      if (Math.abs(bx - lx) + Math.abs(by - ly) >= 0.7) { ctx.lineTo(bx, by); lx = bx; ly = by; }
      pen = k + 1;
    }
    if (tail && i1 >= 0 && i1 < p.n - 1 && seg[i1] === kind) {
      if (pen !== i1) ctx.moveTo(x[i1] * s + ox, y[i1] * s + oy);
      ctx.lineTo(tail[0], tail[1]);
    }
    ctx.stroke();
  }

  /** The comet trail: the recorded route over the last stretch of time, brightest at the marker. */
  function drawTrail(ctx, c, pos, head) {
    if (reduce.matches || !pos || pos.estimated || pos.index < 0) return;
    const i = pos.index;
    if (i < p.n - 1 && p.seg[i] === GUESS) return;   // standing at a stop whose surroundings were never recorded
    const reach = Math.max(600, speed * 2.5), oldest = now - reach;
    const chain = [[head[0], head[1], now]];
    let k = i;
    while (k >= 0 && p.t[k] >= oldest) {
      const [sx, sy] = toScreen(p.x[k], p.y[k]);
      chain.push([sx, sy, p.t[k]]);
      if (k > 0 && p.seg[k - 1] === GUESS) { k = -1; break; }
      k -= 1;
    }
    if (k >= 0 && k < p.n - 1 && p.seg[k] !== GUESS) {
      const f = (oldest - p.t[k]) / (p.t[k + 1] - p.t[k] || 1);
      const [sx, sy] = toScreen(p.x[k] + (p.x[k + 1] - p.x[k]) * f, p.y[k] + (p.y[k + 1] - p.y[k]) * f);
      chain.push([sx, sy, oldest]);
    }
    ctx.save();
    ctx.strokeStyle = c.now; ctx.lineCap = 'round'; ctx.setLineDash([]);
    for (let j = 0; j < chain.length - 1; j += 1) {
      const [ax, ay, at] = chain[j], [bx, by, bt] = chain[j + 1];
      if (Math.abs(ax - bx) + Math.abs(ay - by) < 0.3) continue;
      const pieces = clamp(Math.ceil((at - bt) / (reach / 12)), 1, 12);
      for (let m = 0; m < pieces; m += 1) {
        const f0 = m / pieces, f1 = (m + 1) / pieces;
        const fresh = 1 - clamp((now - (at + (bt - at) * (f0 + f1) / 2)) / reach, 0, 1);
        ctx.globalAlpha = 0.85 * fresh * fresh;
        ctx.lineWidth = 1.5 + 4 * fresh;
        ctx.beginPath();
        ctx.moveTo(ax + (bx - ax) * f0, ay + (by - ay) * f0);
        ctx.lineTo(ax + (bx - ax) * f1, ay + (by - ay) * f1);
        ctx.stroke();
      }
    }
    ctx.restore();
  }

  function houseShape(ctx, x, y, r) {
    ctx.beginPath();
    ctx.moveTo(x - r, y); ctx.lineTo(x, y - r); ctx.lineTo(x + r, y); ctx.lineTo(x + r * 0.68, y);
    ctx.lineTo(x + r * 0.68, y + r * 0.8); ctx.lineTo(x - r * 0.68, y + r * 0.8); ctx.lineTo(x - r * 0.68, y);
    ctx.closePath();
  }

  function drawSites(ctx, c, state, scale) {
    const drawn = [];
    for (const site of p.sites) {
      const [sx, sy] = toScreen(site.x, site.y);
      if (sx < -30 || sy < -30 || sx > size.w + 30 || sy > size.h + 30) continue;
      const r = clamp(5 + 3.2 * Math.log2(1 + site.dwell / 3600), 6, 20);
      const here = Boolean(state.stop) && site.stops.includes(state.stop);
      ctx.setLineDash([]); ctx.lineWidth = here ? 2.5 : 1.5;
      ctx.strokeStyle = site.home ? c.home : c.stop;
      ctx.beginPath(); ctx.arc(sx, sy, r, 0, Math.PI * 2);
      if (here) { ctx.save(); ctx.globalAlpha = 0.16; ctx.fillStyle = ctx.strokeStyle; ctx.fill(); ctx.restore(); }
      ctx.stroke();
      if (site.home) { ctx.fillStyle = c.home; houseShape(ctx, sx, sy, Math.min(6, r - 1.5)); ctx.fill(); }
      drawn.push({ site, sx, sy, r, here });
    }
    let homeMark = null;
    if (home && !p.sites.some((site) => site.home)) {
      const [sx, sy] = toScreen(lonToX(home.lon), latToY(home.lat));
      if (sx > -10 && sy > -10 && sx < size.w + 10 && sy < size.h + 10) {
        ctx.fillStyle = c.home; houseShape(ctx, sx, sy, 6); ctx.fill();
        homeMark = { sx, sy, r: 7 };
      }
    }
    // Labels, longest stay first; one that would cover another label or a ring is left out.
    // So is one that would lie under a read-out or across the scale bar.
    ctx.font = `11px ${c.font}`; ctx.textBaseline = 'middle'; ctx.textAlign = 'left';
    const taken = drawn.map((d) => [d.sx - d.r, d.sy - d.r, d.r * 2, d.r * 2]);
    for (const box of hudBoxes) taken.push([box.left, box.top, box.right - box.left, box.bottom - box.top]);
    if (scale) taken.push([scale.x - 28, scale.y - 31, scale.px + 32, 35]);
    const free = (box) => box[0] >= 2 && box[1] >= 2 && box[0] + box[2] <= size.w - 2 && box[1] + box[3] <= size.h - 2
      && !taken.some((o) => box[0] < o[0] + o[2] && o[0] < box[0] + box[2] && box[1] < o[1] + o[3] && o[1] < box[1] + box[3]);
    const label = (text, sx, sy, r, ink) => {
      const w = ctx.measureText(text).width + 10, tall = 17, gap = r + 5;
      const box = [[sx + gap, sy - tall / 2], [sx - gap - w, sy - tall / 2], [sx - w / 2, sy - gap - tall], [sx - w / 2, sy + gap]]
        .map(([bx, by]) => [bx, by, w, tall]).find(free);
      if (!box) return false;
      taken.push(box);
      ctx.fillStyle = c.label; ctx.fillRect(box[0], box[1], box[2], box[3]);
      ctx.fillStyle = ink; ctx.fillText(text, box[0] + 5, box[1] + tall / 2 + 0.5);
      return true;
    };
    drawn.sort((a, b) => (b.here - a.here) || (b.site.dwell - a.site.dwell));
    for (const { site, sx, sy, r } of drawn) {
      const name = site.home ? 'Home' : (site.place ? site.place.split(',')[0] : 'Stop');
      const more = site.stops.length > 1 ? ` +${site.stops.length - 1}` : '';
      // Where the full label finds no room, the name alone often does.
      if (!label(`${name} ${stayClock(site.stops[0])}${more}`, sx, sy, r, c.ink)) label(name, sx, sy, r, c.ink);
    }
    if (homeMark) label('Home', homeMark.sx, homeMark.sy, homeMark.r, c.dim);
  }

  function drawMap(pos, state) {
    if (!hasTrack || !size.w) return;
    const ctx = mctx, c = colors.map;
    ctx.globalAlpha = 1;
    ctx.fillStyle = c.bg; ctx.fillRect(0, 0, size.w, size.h);
    drawGrid(ctx, c);
    ctx.lineJoin = 'round'; ctx.lineCap = 'round';
    const last = p.n - 1;
    // The whole day, faint. A dashed line is a guess: the route between those two points was never recorded.
    ctx.setLineDash([3, 6]); ctx.lineWidth = 1.25; ctx.strokeStyle = c.guess; ctx.globalAlpha = 0.55; trace(ctx, 0, last, GUESS, null);
    ctx.setLineDash([]); ctx.globalAlpha = 1; ctx.lineWidth = 2; ctx.strokeStyle = c.faint; trace(ctx, 0, last, SOLID, null);
    // The part already travelled, bright.
    const i = upper(p.t, now) - 1;
    const head = pos ? toScreen(lonToX(pos.lon), latToY(pos.lat)) : null;
    if (i >= 0) {
      const tail = pos && pos.along ? head : null, upto = Math.min(i, last);
      ctx.setLineDash([3, 6]); ctx.lineWidth = 1.5; ctx.strokeStyle = c.guess; trace(ctx, 0, upto, GUESS, tail);
      ctx.setLineDash([]); ctx.lineWidth = 6; ctx.strokeStyle = c.glow; trace(ctx, 0, upto, SOLID, tail);
      ctx.lineWidth = 2.25; ctx.strokeStyle = c.track; trace(ctx, 0, upto, SOLID, tail);
    }
    ctx.fillStyle = c.photo;
    for (const k of p.photos) {
      const [sx, sy] = toScreen(p.x[k], p.y[k]);
      if (sx > -4 && sy > -4 && sx < size.w + 4 && sy < size.h + 4) ctx.fillRect(sx - 2.5, sy - 2.5, 5, 5);
    }
    const scale = placeScale();
    drawSites(ctx, c, state, scale);
    drawTrail(ctx, c, pos, head);
    let pulsing = false;
    if (head) {
      const [mx, my] = head;
      ctx.lineWidth = 1.5; ctx.strokeStyle = c.now; ctx.setLineDash(pos.estimated ? [2, 3] : []);
      ctx.beginPath(); ctx.arc(mx, my, 9, 0, Math.PI * 2); ctx.stroke();
      ctx.setLineDash([]);
      ctx.beginPath();
      for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) { ctx.moveTo(mx + dx * 12, my + dy * 12); ctx.lineTo(mx + dx * 17, my + dy * 17); }
      ctx.stroke();
      ctx.beginPath(); ctx.arc(mx, my, 4, 0, Math.PI * 2);
      if (pos.estimated) { ctx.fillStyle = c.bg; ctx.fill(); ctx.stroke(); } else { ctx.fillStyle = c.now; ctx.fill(); }
      pulsing = !pos.estimated && mx >= 0 && my >= 0 && mx <= size.w && my <= size.h;
      if (pulsing) pulse.style.transform = `translate(${mx.toFixed(1)}px, ${my.toFixed(1)}px)`;
    }
    pulse.classList.toggle('hidden', !pulsing);
    drawScale(ctx, c, scale);
  }

  // --------------------------------------------------------------- timeline --

  const lctx = lanesCanvas.getContext('2d');
  let lsize = { w: 0, h: 0 };
  let hover = null;   // the event under the pointer

  function resizeLanes() {
    const box = lanesCanvas.getBoundingClientRect(), ratio = window.devicePixelRatio || 1;
    lsize = { w: Math.max(0, box.width), h: Math.max(0, box.height) };
    if (!lsize.w || !lsize.h) { lsize = { w: 0, h: 0 }; return; }
    lanesCanvas.width = Math.round(lsize.w * ratio);
    lanesCanvas.height = Math.round(lsize.h * ratio);
    lctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    colors = null;
    requestDraw();
  }

  function lanesBox() {
    const left = lsize.w < 520 ? 48 : 104, right = lsize.w - 10, top = 22;
    return { left, right, top, lane: Math.max(8, (lsize.h - top - 4) / LANES.length) };
  }
  const timeToX = (box, t) => box.left + ((t - win.from) / (win.to - win.from)) * (box.right - box.left);
  const xToTime = (box, x) => clamp(win.from + ((x - box.left) / Math.max(1, box.right - box.left)) * (win.to - win.from), win.from, win.to);

  function drawLanes() {
    if (!lsize.w) return;
    const ctx = lctx, c = colors.lanes, box = lanesBox();
    const { left, right, top, lane } = box, X = (t) => timeToX(box, t);
    ctx.globalAlpha = 1; ctx.setLineDash([]);
    ctx.clearRect(0, 0, lsize.w, lsize.h);
    ctx.font = `10.5px ${c.font}`; ctx.textBaseline = 'middle';
    LANES.forEach(([long, short], k) => {
      const y = top + k * lane;
      if (k % 2 === 0) { ctx.fillStyle = c.band; ctx.fillRect(left, y, right - left, lane); }
      ctx.fillStyle = c.dim; ctx.textAlign = 'right';
      ctx.fillText((lsize.w < 520 ? short : long).toUpperCase(), left - 8, y + lane / 2 + 0.5);
    });
    // Hours along the top, with a hairline down through the lanes.
    const perSecond = (right - left) / (win.to - win.from);
    const step = AXIS_STEPS.find((sec) => sec * perSecond >= 46) || DAY;
    ctx.strokeStyle = c.grid; ctx.lineWidth = 1; ctx.textAlign = 'center';
    for (let t = Math.ceil(win.from / step) * step; t <= win.to; t += step) {
      const x = Math.round(X(t)) + 0.5;
      ctx.beginPath(); ctx.moveTo(x, top - 4); ctx.lineTo(x, top + lane * LANES.length); ctx.stroke();
      ctx.fillStyle = c.dim;
      ctx.fillText(clock(t, false), clamp(x, left + 14, right - 14), 9);
    }
    ctx.save();
    ctx.beginPath(); ctx.rect(left, top, right - left, lane * LANES.length); ctx.clip();
    // Movement: a stop away is a full block, time at home a low band along the foot of the lane,
    // a move a thin hatched line. Shape tells them apart, not colour alone.
    const inner = Math.max(4, lane - 8);
    for (const s of p.stops) {
      const x0 = X(s.from), w = Math.max(2, X(s.to) - x0), tall = s.home ? Math.max(3, inner * 0.4) : inner;
      ctx.fillStyle = s.home ? c.home : c.stop;
      ctx.globalAlpha = s.from <= now ? 0.9 : 0.45;
      ctx.fillRect(x0, top + 4 + inner - tall, w, tall);
    }
    for (const m of p.moves) {
      const x0 = X(m.from), w = Math.max(2, X(m.to) - x0), y = top + lane / 2;
      ctx.globalAlpha = m.from <= now ? 1 : 0.5;
      ctx.fillStyle = c.track; ctx.fillRect(x0, y - 1.5, w, 3);
      ctx.save();
      ctx.beginPath(); ctx.rect(x0, top + 4, w, inner); ctx.clip();
      ctx.strokeStyle = c.track; ctx.lineWidth = 1; ctx.beginPath();
      for (let x = x0 - inner; x < x0 + w; x += 5) { ctx.moveTo(x, top + 4 + inner); ctx.lineTo(x + inner, top + 4); }
      ctx.stroke();
      ctx.restore();
    }
    // Contacts: one tick each, dimmer while still ahead of the playhead.
    const first = upper(eventTimes, win.from - 1), end = upper(eventTimes, win.to);
    for (let k = first; k < end; k += 1) {
      const e = events[k], row = laneOf(e), x = X(e.t), y = top + row * lane + 4;
      const colour = e.type === 'message' ? (row === 2 ? c.msgOut : c.msgIn) : e.type === 'photo' ? c.photo
        : e.type === 'voicemail' ? c.vm : (e.direction === 'in' || e.direction === 'out' ? c.call : c.miss);
      ctx.globalAlpha = e.t <= now ? 1 : 0.45;
      const w = e.type === 'call' && e.duration_s ? Math.max(2, e.duration_s * perSecond) : (e.n > 1 ? 3 : 2);
      if (e.type === 'call' && colour === c.miss) {
        ctx.strokeStyle = colour; ctx.lineWidth = 1.5; ctx.strokeRect(x - 1.5, y + 1, 4, inner - 2);
      } else if (e.type === 'voicemail') {
        // A short tick under a dot, so a voicemail is not told from a call by colour alone.
        ctx.fillStyle = colour; ctx.fillRect(x - 1, y + inner * 0.5, 2, inner * 0.5);
        ctx.beginPath(); ctx.arc(x, y + 2.5, 2.5, 0, Math.PI * 2); ctx.fill();
      } else {
        ctx.fillStyle = colour; ctx.fillRect(x - 1, y, w, inner);
      }
      if (e === hover) { ctx.globalAlpha = 1; ctx.strokeStyle = c.ink; ctx.lineWidth = 1; ctx.strokeRect(x - 3.5, y - 2.5, Math.max(7, w + 5), inner + 5); }
    }
    ctx.restore();
    ctx.globalAlpha = 1;
    // Playhead.
    if (now >= win.from && now <= win.to) {
      const x = Math.round(X(now)) + 0.5, text = clock(now, false);
      ctx.strokeStyle = c.now; ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.moveTo(x, 16); ctx.lineTo(x, lsize.h - 2); ctx.stroke();
      ctx.font = `700 10.5px ${c.font}`;
      const w = ctx.measureText(text).width + 10, bx = clamp(x - w / 2, 1, lsize.w - w - 1);
      ctx.fillStyle = c.now; ctx.fillRect(bx, 1, w, 16);
      ctx.fillStyle = c.bg; ctx.textAlign = 'center'; ctx.fillText(text, bx + w / 2, 9.5);
    }
  }

  function hoverAt(event) {
    const rect = lanesCanvas.getBoundingClientRect(), box = lanesBox();
    const x = event.clientX - rect.left, y = event.clientY - rect.top;
    const row = Math.floor((y - box.top) / box.lane);
    const t = xToTime(box, x);
    let found = null, text = '';
    if (x < box.left - 4 || x > box.right + 4) { /* over the lane names */ } else if (row === 0) {
      const stop = stopEndingAt(p.stops, t), move = stop ? null : p.moves.find((m) => t >= m.from && t <= m.to);
      if (stop) text = stopLine(stop);
      else if (move) text = moveLine(move);
    } else if (row >= 1 && row < LANES.length) {
      const reach = (7 / Math.max(1, box.right - box.left)) * (win.to - win.from);
      let best = Infinity;
      for (let k = upper(eventTimes, t - reach - 1); k < events.length && events[k].t <= t + reach; k += 1) {
        const e = events[k], far = Math.abs(e.t - t);
        if (laneOf(e) === row && far < best) { best = far; found = e; }
      }
      if (found) text = `${clock(found.t, false)} · ${describe(found)}`;
    }
    if (found !== hover) { hover = found; requestDraw(); }
    say(status, text || `${clock(t, false)} · ${stateAt(doc, t).text}`);
  }

  // -------------------------------------------------------------------- log --

  const rows = [];
  let logged = -1;
  let listFrom = 0, listTo = 0;   // events[listFrom..listTo) are in the list, newest first, above the note

  function logRow(e, index) {
    const time = button({ class: 'replay-jump num', dataset: { at: String(index) }, title: 'Move the playhead to this moment' }, clock(e.t, false));
    let glyph = 'chat', what, who, extra = e.n > 1 ? `×${e.n}` : '';
    if (e.type === 'message') {
      what = e.direction === 'out' ? 'Sent' : 'Received';
      const title = e.thread || e.who || 'conversation';
      const link = e.conversation_key && kit.href ? h('a', { href: kit.href('conversation', e.conversation_key, { date: doc.date }) }, title) : h('span', null, title);
      who = e.group && e.direction !== 'out' && e.who ? [h('span', null, `${e.who} in `), link] : link;
    } else if (e.type === 'photo') {
      glyph = 'photo'; what = e.n === 1 ? 'Photo' : 'Photos'; extra = '';
      who = h('span', { class: 'muted' }, `${e.n} taken${e.located ? `, ${e.located} with a location` : ''}`);
    } else {
      glyph = e.type === 'voicemail' ? 'voicemail' : 'phone';
      what = e.type === 'voicemail' ? 'Voicemail' : (CALL_WORDS[e.direction] || 'Call');
      who = kit.personLink ? kit.personLink(e.person, e.who || '(unknown)') : h('span', null, e.who || '(unknown)');
      extra = e.duration_s ? fmtDuration(e.duration_s) : (e.type === 'call' && (e.direction === 'in' || e.direction === 'out') ? 'not connected' : '');
    }
    return h('li', { class: `replay-row lane-${laneOf(e)}${e.direction === 'missed' || e.direction === 'rejected' || e.direction === 'blocked' ? ' miss' : ''}${e.type === 'voicemail' ? ' vm' : ''}` },
      time, icon(glyph), h('span', { class: 'replay-what' }, what), h('span', { class: 'replay-who' }, who),
      extra ? h('span', { class: 'replay-n num' }, extra) : null);
  }

  /**
   * Rows are added and taken away at the two ends of the list only. A row that stays is never
   * detached, so a focused time button or link in it keeps the focus, and with it Space, [ and ].
   */
  function drawLog() {
    const count = upper(eventTimes, now);
    if (count === logged) return;
    logged = count;
    const from = Math.max(0, count - MAX_LOG);
    const held = logList.contains(document.activeElement);
    const row = (k) => rows[k] || (rows[k] = logRow(events[k], k));
    if (from >= listTo || count <= listFrom) {   // nothing in common with what is listed: start again
      for (let k = listFrom; k < listTo; k += 1) rows[k].remove();
      listFrom = listTo = from;
    }
    while (listTo > count) { listTo -= 1; rows[listTo].remove(); }
    while (listFrom < from) { rows[listFrom].remove(); listFrom += 1; }
    while (listTo < count) { logList.prepend(row(listTo)); listTo += 1; }
    while (listFrom > from) { listFrom -= 1; logNote.before(row(listFrom)); }
    let note = from > 0 ? `${from} earlier not listed.` : '';
    if (!count) note = events.length ? 'Nothing yet at this time of day.' : 'No messages, calls or photos on this day.';
    say(logNote, note);
    logNote.classList.toggle('hidden', !note);
    // The focused row was one of those taken away: keep the focus in the log, so the keys go on working.
    if (held && !logList.contains(document.activeElement)) logList.focus({ preventScroll: true });
    say(logCount, events.length ? `${count} of ${events.length}` : '');
  }

  // ------------------------------------------------------------------ frame --

  function drawHud(pos, state) {
    say(readout, clock(now));
    say(hudClock, clock(now));
    // The qualifier goes on the tag, the one line of this panel that every screen width shows.
    say(hudPosTag, pos && pos.estimated ? 'Position (estimated)' : 'Position');
    if (pos) {
      say(hudDms, `${dms(pos.lat, 'N', 'S')} ${dms(pos.lon, 'E', 'W')}`);
      say(hudDec, `${pos.lat.toFixed(5)}, ${pos.lon.toFixed(5)}`);
    } else { say(hudDms, '—'); say(hudDec, ''); }
    say(hudState, state.text);
    let away = '';
    if (home && pos && state.kind !== 'home') {
      const km = kmBetween(home.lat, home.lon, pos.lat, pos.lon);
      away = `${pos.estimated ? 'about ' : ''}${distanceText(km)} from home`;
    } else if (!home && hasTrack) away = 'home is not known';
    say(hudHome, away);
    const second = String(Math.floor(now));
    if (lanesCanvas.getAttribute('aria-valuenow') !== second) {
      lanesCanvas.setAttribute('aria-valuenow', second);
      lanesCanvas.setAttribute('aria-valuetext', `${clock(now)}. ${state.text}`);
    }
  }

  function render() {
    if (!colors) colors = { map: hasTrack ? readColors(mapCanvas) : null, lanes: readColors(lanesCanvas) };
    const pos = hasTrack ? positionAt(doc, now) : null, state = stateAt(doc, now);
    drawMap(pos, state);
    drawLanes();
    drawHud(pos, state);
    drawLog();
  }

  function frame(stamp) {
    raf = 0;
    if (destroyed) return;
    if (tween) {
      if (!tween.started) tween.started = stamp;
      const k = Math.min(1, (stamp - tween.started) / 180), eased = 1 - (1 - k) ** 3;
      const { from, to, sx, sy } = tween;
      zoomAt((from * (to / from) ** eased) / view.scale, sx, sy);
      if (k >= 1) tween = null;
    }
    if (playing) {
      // With reduced motion the clock still runs, but in half-second steps and without trail or pulse.
      const waited = lastTick ? (stamp - lastTick) / 1000 : 0;
      if (!lastTick) lastTick = stamp;
      else if (!reduce.matches || waited >= 0.5) {
        lastTick = stamp;
        now = Math.min(win.to, now + speed * Math.min(waited, reduce.matches ? 1 : 0.1));
        if (now >= win.to) setPlaying(false);
      }
    }
    render();
    if ((playing || tween) && !raf) raf = requestAnimationFrame(frame);
  }

  function requestDraw() { if (!raf && !destroyed) raf = requestAnimationFrame(frame); }

  function setPlaying(next) {
    if (next && now >= win.to - 0.5) now = win.from;   // at the end: start the window again
    playing = next;
    lastTick = 0;
    playButton.replaceChildren(icon(playing ? 'pause' : 'play', 'solid'), h('span', null, playing ? 'Pause' : 'Play'));
    playButton.setAttribute('aria-label', playing ? 'Pause' : 'Play');
    node.classList.toggle('playing', playing);
    requestDraw();
  }

  function setWindow(active) {
    win = active && activeWindow ? activeWindow : { from: 0, to: DAY };
    windowButton.setAttribute('aria-pressed', win.to - win.from < DAY ? 'true' : 'false');
    requestDraw();
  }

  function seek(t) {
    now = clamp(t, 0, DAY);
    if (now < win.from || now > win.to) setWindow(false);   // never leave the playhead out of sight
    lastTick = 0;
    requestDraw();
  }

  function step(direction) {
    const target = direction > 0 ? marks.find((t) => t > now + 0.5) : [...marks].reverse().find((t) => t < now - 0.5);
    seek(target == null ? (direction > 0 ? win.to : win.from) : target);
  }

  // ----------------------------------------------------------- interaction --

  const pointers = new Map();
  let moved = 0, pinch = 0;
  const local = (el, event) => { const box = el.getBoundingClientRect(); return [event.clientX - box.left, event.clientY - box.top]; };

  if (hasTrack) {
    on(mapCanvas, 'pointerdown', (event) => {
      mapCanvas.setPointerCapture(event.pointerId);
      pointers.set(event.pointerId, local(mapCanvas, event));
      moved = 0;
      if (pointers.size === 2) { const [a, b] = [...pointers.values()]; pinch = Math.hypot(a[0] - b[0], a[1] - b[1]); }
    });
    on(mapCanvas, 'pointermove', (event) => {
      const here = local(mapCanvas, event), before = pointers.get(event.pointerId);
      if (!before) return;
      pointers.set(event.pointerId, here);
      if (pointers.size === 2) {
        const [a, b] = [...pointers.values()], dist = Math.hypot(a[0] - b[0], a[1] - b[1]);
        if (pinch > 0 && dist > 0) zoomAt(dist / pinch, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2);
        pinch = dist;
        return;
      }
      const dx = here[0] - before[0], dy = here[1] - before[1];
      moved += Math.abs(dx) + Math.abs(dy);
      if (moved > 4) mapCanvas.classList.add('dragging');
      view.cx -= dx / view.scale; view.cy -= dy / view.scale;
      clampView();
      framed = false; tween = null;
      requestDraw();
    });
    const release = (event) => { pointers.delete(event.pointerId); pinch = 0; if (!pointers.size) mapCanvas.classList.remove('dragging'); };
    // Touch: until the map has the focus a swipe up or down scrolls the page (touch-action: pan-y in
    // replay.css) and the browser cancels the pointer. A tap gives it the focus; after that every drag is the map's.
    on(mapCanvas, 'pointerup', (event) => {
      release(event);
      if (moved <= 4 && document.activeElement !== mapCanvas) mapCanvas.focus({ preventScroll: true });
    });
    on(mapCanvas, 'pointercancel', (event) => {
      release(event);
      if (event.pointerType === 'touch' && document.activeElement !== mapCanvas) say(status, 'Tap the map first to drag it in every direction with one finger.');
    });
    // The map sits at the top of a page that scrolls, so the wheel zooms only once the map
    // has been clicked (or with Ctrl held). Otherwise the page keeps scrolling.
    on(mapCanvas, 'wheel', (event) => {
      if (!event.ctrlKey && !event.metaKey && document.activeElement !== mapCanvas) {
        say(status, 'Click the map, or hold Ctrl, to zoom it with the wheel.');
        return;
      }
      event.preventDefault();
      const [sx, sy] = local(mapCanvas, event);
      zoomAt(Math.exp(-event.deltaY * (event.deltaMode ? 0.05 : 0.0018)), sx, sy);
    }, { passive: false });
    on(mapCanvas, 'dblclick', (event) => { const [sx, sy] = local(mapCanvas, event); zoomSmooth(2, sx, sy); });
    on(mapCanvas, 'keydown', (event) => {
      const far = 60 / view.scale;
      const act = { ArrowLeft: () => { view.cx -= far; }, ArrowRight: () => { view.cx += far; },
        ArrowUp: () => { view.cy -= far; }, ArrowDown: () => { view.cy += far; },
        '+': () => zoomSmooth(1.6), '=': () => zoomSmooth(1.6), '-': () => zoomSmooth(1 / 1.6), 0: () => fit() }[event.key];
      if (!act || event.ctrlKey || event.metaKey || event.altKey) return;
      event.preventDefault();
      if (event.key.startsWith('Arrow')) { framed = false; tween = null; }
      act(); clampView(); requestDraw();
    });
    on(stage, 'click', (event) => {
      const el = event.target instanceof Element ? event.target.closest('button[data-zoom]') : null;
      if (!el) return;
      if (el.dataset.zoom === 'fit') fit(); else zoomSmooth(el.dataset.zoom === 'in' ? 1.8 : 1 / 1.8);
    });
  }

  let scrubbing = false;
  const scrubTo = (event) => seek(xToTime(lanesBox(), local(lanesCanvas, event)[0]));
  on(lanesCanvas, 'pointerdown', (event) => {
    if (event.button) return;
    lanesCanvas.setPointerCapture(event.pointerId);
    scrubbing = true;
    if (playing) setPlaying(false);
    scrubTo(event);
  });
  on(lanesCanvas, 'pointermove', (event) => { if (scrubbing) scrubTo(event); hoverAt(event); });
  const endScrub = () => { scrubbing = false; };
  on(lanesCanvas, 'pointerup', endScrub);
  on(lanesCanvas, 'pointercancel', endScrub);
  on(lanesCanvas, 'pointerleave', () => { if (hover) { hover = null; requestDraw(); } say(status, IDLE); });
  on(lanesCanvas, 'keydown', (event) => {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const act = { ArrowLeft: () => (event.shiftKey ? seek(now - 60) : step(-1)), ArrowRight: () => (event.shiftKey ? seek(now + 60) : step(1)),
      PageUp: () => seek(now - 900), PageDown: () => seek(now + 900), Home: () => seek(win.from), End: () => seek(win.to) }[event.key];
    if (!act) return;
    event.preventDefault();
    act();
  });

  on(node, 'keydown', (event) => {
    if (event.ctrlKey || event.metaKey || event.altKey || event.defaultPrevented) return;
    const target = event.target instanceof Element ? event.target : null;
    const control = target && target.closest('button, select, input, textarea, a');
    if (event.key === ' ' && !control) { event.preventDefault(); setPlaying(!playing); }
    if ((event.key === '[' || event.key === ']') && !(target && target.closest('select, input, textarea'))) {
      event.preventDefault();
      step(event.key === ']' ? 1 : -1);
    }
  });
  on(transport, 'click', (event) => {
    const el = event.target instanceof Element ? event.target.closest('button') : null;
    if (!el || el.disabled) return;
    if (el === playButton) setPlaying(!playing);
    else if (el.dataset.step) step(Number(el.dataset.step));
    else if (el === firstButton) seek(firstMove);
    else if (el === windowButton) { setWindow(win.to - win.from >= DAY); now = clamp(now, win.from, win.to); }
    else if (el.dataset.look) setLook(el.dataset.look, true);
  });
  on(speedSelect, 'change', () => { speed = Number(speedSelect.value) || 300; lastTick = 0; requestDraw(); });
  on(logList, 'click', (event) => {
    const el = event.target instanceof Element ? event.target.closest('button[data-at]') : null;
    if (el && events[Number(el.dataset.at)]) seek(events[Number(el.dataset.at)].t);
  });
  on(reduce, 'change', requestDraw);

  const observer = new ResizeObserver((entries) => {
    for (const entry of entries) {
      if (entry.target === mapCanvas) resizeMap(); else if (entry.target === lanesCanvas) resizeLanes(); else measureHud();
    }
  });
  if (hasTrack) { observer.observe(mapCanvas); for (const el of hudPanels) observer.observe(el); }
  observer.observe(lanesCanvas);
  const offTheme = onTheme(() => { colors = null; requestDraw(); });
  setLook(look, false);

  return {
    node,
    destroy() {
      destroyed = true;
      playing = false;
      tween = null;
      if (raf) cancelAnimationFrame(raf);
      raf = 0;
      observer.disconnect();
      offTheme();
      ac.abort();
    },
  };
}

export { createReplay, positionAt, stateAt };
