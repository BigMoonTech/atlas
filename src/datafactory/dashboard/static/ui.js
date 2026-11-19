// Small DOM and formatting helpers shared by every view.
// Text always goes in through text nodes: nothing here ever parses a string as HTML.

const SVG_NS = document.getElementById('svg-ns').namespaceURI;
const PROPS = new Set(['value', 'checked', 'selected', 'disabled', 'open', 'hidden', 'htmlFor', 'colSpan']);

function fill(el, attrs, kids, isSvg) {
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value == null || value === false) continue;
    if (key === 'class') el.setAttribute('class', value);
    else if (key === 'dataset') Object.assign(el.dataset, value);
    else if (key.startsWith('on') && typeof value === 'function') el.addEventListener(key.slice(2), value);
    else if (!isSvg && PROPS.has(key)) el[key] = value;
    else el.setAttribute(key, value === true ? '' : String(value));
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false || kid === '') continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

export const h = (tag, attrs, ...kids) => fill(document.createElement(tag), attrs, kids, false);

/** Replace an element's children. Unlike replaceChildren(), accepts nested arrays and skips null/false. */
export function put(el, ...kids) {
  el.replaceChildren();
  return fill(el, null, kids, false);
}
export const s = (tag, attrs, ...kids) => fill(document.createElementNS(SVG_NS, tag), attrs, kids, true);

// ------------------------------------------------------------------ numbers --

export const fmtNum = (n) => (n == null ? '' : Number(n).toLocaleString());

export function fmtCompact(n) {
  const v = Number(n);
  if (Math.abs(v) >= 1e6) return (v / 1e6).toFixed(v % 1e6 ? 1 : 0) + 'M';
  if (Math.abs(v) >= 1e4) return (v / 1e3).toFixed(v % 1e3 ? 1 : 0) + 'K';
  return v.toLocaleString();
}

export function fmtDuration(seconds) {
  if (seconds == null) return '';
  const total = Math.round(Number(seconds));
  const hrs = Math.floor(total / 3600), min = Math.floor((total % 3600) / 60), sec = total % 60;
  if (hrs) return `${hrs} h ${String(min).padStart(2, '0')} min`;
  if (min) return `${min} min ${String(sec).padStart(2, '0')} s`;
  return `${sec} s`;
}

export function fmtClock(seconds) {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`;
}

export function fmtBytes(n) {
  if (n == null) return '';
  const units = ['B', 'KB', 'MB', 'GB'];
  let v = Number(n), i = 0;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i += 1; }
  return `${i && v < 10 ? v.toFixed(1) : Math.round(v)} ${units[i]}`;
}

// -------------------------------------------------------------------- dates --
// The server sends wall-clock strings ("2026-03-02 15:05:00") already in the
// factory's time zone. They are formatted as-is; the browser's own zone never
// gets a say.

function asUtc(text) {
  const m = /^(\d{4})-(\d\d)(?:-(\d\d))?(?:[ T](\d\d):(\d\d)(?::(\d\d))?)?/.exec(text || '');
  if (!m) return null;
  return new Date(Date.UTC(+m[1], +m[2] - 1, +(m[3] || 1), +(m[4] || 0), +(m[5] || 0), +(m[6] || 0)));
}

const formatter = (options) => new Intl.DateTimeFormat(undefined, { timeZone: 'UTC', ...options });
const F_DAY = formatter({ weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' });
const F_DATE = formatter({ day: 'numeric', month: 'short', year: 'numeric' });
const F_TIME = formatter({ hour: 'numeric', minute: '2-digit' });
const F_MONTH = formatter({ month: 'short', year: 'numeric' });
const F_MONTH_LONG = formatter({ month: 'long', year: 'numeric' });
const F_MON = formatter({ month: 'short' });

const use = (f) => (text) => { const d = asUtc(text); return d ? f.format(d) : ''; };
export const fmtDay = use(F_DAY);
export const fmtDate = use(F_DATE);
export const fmtTime = use(F_TIME);
export const fmtMonth = use(F_MONTH);
export const fmtMonthLong = use(F_MONTH_LONG);
export const fmtMon = use(F_MON);
export const fmtDateTime = (text) => (asUtc(text) ? `${fmtDate(text)}, ${fmtTime(text)}` : '');
export const dayOf = (text) => (text || '').slice(0, 10);

export function monthEnd(month) {
  const [y, m] = month.split('-').map(Number);
  return `${month}-${String(new Date(Date.UTC(y, m, 0)).getUTCDate()).padStart(2, '0')}`;
}

export function debounce(fn, wait) {
  let timer = 0;
  return (...args) => { clearTimeout(timer); timer = setTimeout(() => fn(...args), wait); };
}

// -------------------------------------------------------------------- icons --

const ICONS = {
  search: [['circle', { cx: 11, cy: 11, r: 6.5 }], ['path', { d: 'M16 16l5 5' }]],
  user: [['circle', { cx: 12, cy: 8, r: 4 }], ['path', { d: 'M4 21c0-4.4 3.6-7 8-7s8 2.6 8 7' }]],
  chat: [['path', { d: 'M4 5h16a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1h-9l-5 4v-4H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1z' }]],
  phone: [['path', { d: 'M6.5 3h3l1.5 4.5-2 1.5a12 12 0 0 0 6 6l1.5-2 4.5 1.5v3a2 2 0 0 1-2 2A16 16 0 0 1 4.5 5a2 2 0 0 1 2-2z' }]],
  voicemail: [['circle', { cx: 6.5, cy: 12, r: 3.5 }], ['circle', { cx: 17.5, cy: 12, r: 3.5 }], ['path', { d: 'M6.5 15.5h11' }]],
  photo: [['rect', { x: 3, y: 4, width: 18, height: 16, rx: 2 }], ['circle', { cx: 8.5, cy: 9.5, r: 1.8 }], ['path', { d: 'M4 18l5-5 4 4 3-3 4 4' }]],
  pin: [['path', { d: 'M12 21s-6.5-5.6-6.5-11a6.5 6.5 0 0 1 13 0c0 5.4-6.5 11-6.5 11z' }], ['circle', { cx: 12, cy: 10, r: 2.3 }]],
  terminal: [['rect', { x: 3, y: 4, width: 18, height: 16, rx: 2 }], ['path', { d: 'M7 9l3 3-3 3M12.5 15H17' }]],
  grid: [['rect', { x: 3, y: 3, width: 7, height: 9, rx: 1.5 }], ['rect', { x: 14, y: 3, width: 7, height: 5, rx: 1.5 }],
    ['rect', { x: 14, y: 12, width: 7, height: 9, rx: 1.5 }], ['rect', { x: 3, y: 16, width: 7, height: 5, rx: 1.5 }]],
  people: [['circle', { cx: 9, cy: 8, r: 3.5 }], ['path', { d: 'M2.5 20c0-3.6 2.9-6 6.5-6s6.5 2.4 6.5 6' }], ['circle', { cx: 17.5, cy: 9, r: 2.5 }], ['path', { d: 'M17 14.2c2.6.3 4.5 2.3 4.5 5.3' }]],
  lock: [['rect', { x: 5, y: 10.5, width: 14, height: 10, rx: 2 }], ['path', { d: 'M8 10.5V7.5a4 4 0 0 1 8 0v3' }]],
  calendar: [['rect', { x: 3.5, y: 5, width: 17, height: 15.5, rx: 2 }], ['path', { d: 'M3.5 10h17M8 3v4M16 3v4' }]],
  alert: [['path', { d: 'M12 4l9 16H3z' }], ['path', { d: 'M12 10v4.5M12 17.2v.3' }]],
  inbox: [['path', { d: 'M3 13l3-8h12l3 8v6H3z' }], ['path', { d: 'M3 13h5l1.5 2.5h5L16 13h5' }]],
  play: [['path', { d: 'M8 5.5l11 6.5-11 6.5z' }]],
  pause: [['path', { d: 'M7 5h3.5v14H7zM13.5 5H17v14h-3.5z' }]],
};

export function icon(name, cls) {
  return s('svg', { class: `ic${cls ? ` ${cls}` : ''}`, viewBox: '0 0 24 24', 'aria-hidden': 'true' },
    (ICONS[name] || []).map(([tag, attrs]) => s(tag, attrs)));
}

// ---------------------------------------------------- states and skeletons --

export function emptyState(title, detail, iconName) {
  return h('div', { class: 'empty', role: 'status' }, h('span', { class: 'glyph-big' }, icon(iconName || 'inbox')),
    h('strong', null, title), detail ? h('span', null, detail) : null);
}

export function errorState(error, retry) {
  const text = error && error.message ? error.message : String(error);
  return h('div', { class: 'empty error', role: 'alert' }, h('span', { class: 'glyph-big' }, icon('alert')),
    h('strong', null, 'That did not work'), h('span', null, text),
    retry ? h('button', { type: 'button', onclick: retry }, 'Try again') : null);
}

/** A placeholder shaped like what is about to load: rows, tiles, chart, grid or thread. */
export function skeleton(kind) {
  const blocks = (n, cls) => Array.from({ length: n }, () => h('div', { class: `skel ${cls || ''}` }));
  const wrap = (cls, kids) => h('div', { class: cls, 'aria-busy': 'true', 'aria-label': 'Loading' }, kids);
  if (kind === 'tiles') return wrap('', [h('div', { class: 'skel-tiles' }, blocks(6, 'skel-tile')), h('div', { class: 'skel skel-chart' })]);
  if (kind === 'chart') return wrap('', h('div', { class: 'skel skel-chart' }));
  if (kind === 'grid') return wrap('skel-grid', blocks(18));
  if (kind === 'thread') return wrap('skel-thread', blocks(9));
  return wrap('skel-list', blocks(8, 'skel-row'));
}

// ------------------------------------------------------------------- theme --

/** Call `fn` whenever the colours change (toggle or system switch). Returns an unsubscribe. */
export function onTheme(fn) {
  const media = window.matchMedia('(prefers-color-scheme: dark)');
  document.addEventListener('factory-theme', fn);
  media.addEventListener('change', fn);
  return () => { document.removeEventListener('factory-theme', fn); media.removeEventListener('change', fn); };
}

export const cssVar = (el, name) => getComputedStyle(el).getPropertyValue(name).trim();

// ------------------------------------------------------------ answer prose --
// Local models tend to answer in light Markdown. This turns the common parts
// (paragraphs, lists, headings, **bold**, `code`) into elements. It builds
// nodes one by one and never hands a string to the HTML parser.

function inline(text) {
  return text.split(/(\*\*[^*\n]+\*\*|`[^`\n]+`)/).map((piece) => {
    if (piece.length > 4 && piece.startsWith('**') && piece.endsWith('**')) return h('strong', null, piece.slice(2, -2));
    if (piece.length > 2 && piece.startsWith('`') && piece.endsWith('`')) return h('code', null, piece.slice(1, -1));
    return piece;
  });
}

export function prose(text) {
  const out = [];
  let para = [], list = null;
  const flush = () => { if (para.length) out.push(h('p', null, inline(para.join('\n')))); para = []; };
  for (const raw of String(text || '').split(/\r?\n/)) {
    const line = raw.trimEnd();
    const bullet = /^\s*[-*•]\s+(.*)$/.exec(line), numbered = /^\s*\d+[.)]\s+(.*)$/.exec(line), heading = /^#{1,6}\s+(.*)$/.exec(line);
    if (bullet || numbered) {
      flush();
      const tag = bullet ? 'ul' : 'ol';
      if (!list || list.tagName.toLowerCase() !== tag) { list = h(tag); out.push(list); }
      list.append(h('li', null, inline((bullet || numbered)[1])));
      continue;
    }
    list = null;
    if (heading) { flush(); out.push(h('h4', null, inline(heading[1]))); } else if (!line.trim()) flush(); else para.push(line);
  }
  flush();
  return out;
}
