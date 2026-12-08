// Personal Data Factory dashboard: a single page, no framework, no build step.
//
// Every URL below is relative (no leading slash) so the app keeps working when
// a reverse proxy serves it under a path prefix. Record text is untrusted
// input and only ever reaches the page as text nodes (see ui.js).

import {
  h, icon, fmtNum, fmtDuration, fmtClock, fmtBytes, fmtDay, fmtDate, fmtTime, fmtDateTime, fmtMonthLong,
  dayOf, monthEnd, debounce, emptyState, errorState, skeleton, prose,
} from './ui.js';
import { activityCharts } from './chart.js';
import { calendarHeatmap } from './heatmap.js';
import { createMap } from './map.js';
import { casesView, caseView } from './cases.js';
import { storyView } from './story.js';
import { buildView, readingView } from './build.js';
import { createReplay } from './replay.js';
import { lifeGlobe, journeyScene, memoryPalace, configureMap } from './globe.js';

const main = document.getElementById('main');
const lightbox = document.getElementById('lightbox');
const app = { meta: null, seq: 0, disposers: [], playing: null };

// ---------------------------------------------------------------- plumbing --

function qs(params) {
  const out = new URLSearchParams();
  for (const [key, value] of Object.entries(params || {})) {
    if (value == null || value === '' || value === false) continue;
    out.set(key, value === true ? '1' : String(value));
  }
  const text = out.toString();
  return text ? `?${text}` : '';
}

async function request(path, options) {
  let response;
  try {
    response = await fetch(path, { cache: 'no-store', ...options });
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new Error('The dashboard server is not answering. Is `factory dashboard` still running?');
  }
  let body = null;
  try { body = await response.json(); } catch { /* not JSON */ }
  if (!response.ok) throw new Error((body && body.error) || `The request failed (HTTP ${response.status}).`);
  return body;
}

const api = (path, params) => request(`api/${path}${qs(params)}`, { headers: { Accept: 'application/json' } });
const mediaUrl = (path, download) => `media${qs({ path, download })}`;
const thumbUrl = (path, size) => `api/thumb${qs({ path, size })}`;
const extOf = (path) => { const m = /\.([A-Za-z0-9]+)$/.exec(path || ''); return m ? m[1].toLowerCase() : ''; };
const VIDEO_OK = new Set(['mp4', 'm4v', 'webm', 'mov']);
const plural = (n, word) => `${fmtNum(n)} ${word}${Number(n) === 1 ? '' : 's'}`;

function href(name, arg, params) {
  return `#/${name}${arg ? `/${encodeURIComponent(arg)}` : ''}${qs(params)}`;
}

function parseHash() {
  const raw = location.hash.replace(/^#\/?/, '');
  const cut = raw.indexOf('?');
  const path = cut < 0 ? raw : raw.slice(0, cut);
  const parts = path.split('/').filter(Boolean).map((part) => { try { return decodeURIComponent(part); } catch { return part; } });
  return { name: parts[0] || 'overview', arg: parts[1] || '', params: Object.fromEntries(new URLSearchParams(cut < 0 ? '' : raw.slice(cut + 1))) };
}

function setTitle(text) { document.title = `${text} · Atlas`; }

/** Fill `box` with whatever `make()` resolves to, with a skeleton while waiting and a designed error. */
async function load(ctx, box, make, kind) {
  box.replaceChildren(skeleton(kind));
  try {
    const nodes = await make();
    if (ctx.alive()) box.replaceChildren(...[nodes].flat(Infinity).filter(Boolean));
  } catch (error) {
    if (ctx.alive()) box.replaceChildren(errorState(error, () => load(ctx, box, make, kind)));
  }
}

function field(label, control, cls) {
  return h('label', { class: `field ${cls || ''}` }, h('span', null, label), control);
}

const dateField = (label, name, value) => field(label, h('input', { type: 'date', name, value: value || '' }));

function selectField(label, name, value, options) {
  return field(label, h('select', { name }, options.map(([v, text]) => h('option', { value: v, selected: v === (value || '') }, text))));
}

const check = (label, name, on) => h('label', null, h('input', { type: 'checkbox', name, checked: Boolean(on) }), label);

function formValues(form) {
  const out = {};
  for (const el of form.elements) {
    if (!el.name) continue;
    out[el.name] = el.type === 'checkbox' ? el.checked : el.value.trim();
  }
  return out;
}

function filterForm(onSubmit, ...kids) {
  return h('form', { class: 'filters', onsubmit: (event) => { event.preventDefault(); onSubmit(formValues(event.currentTarget)); } }, kids);
}

function pager(page, makeHref, noun) {
  const { total, limit, offset } = page;
  if (!total) return null;
  const last = Math.floor((total - 1) / limit) * limit;
  const link = (text, to, enabled) => h('a', { class: 'button', href: enabled ? makeHref(to) : null, 'aria-disabled': enabled ? null : 'true' }, text);
  return h('nav', { class: 'pager', 'aria-label': 'Pages' },
    h('span', { class: 'count num' }, `${fmtNum(offset + 1)}–${fmtNum(Math.min(offset + limit, total))} of ${fmtNum(total)} ${noun || ''}`),
    total > limit ? [
      link('First', 0, offset > 0), link('Previous', Math.max(0, offset - limit), offset > 0),
      link('Next', offset + limit, offset + limit < total), link('Last', last, offset < last),
    ] : null);
}

// +16175550163 reads as (617) 555-0163; anything else is left as it is.
const fmtPhone = (text) => (text == null ? text : String(text).replace(/\+1(\d{3})(\d{3})(\d{4})\b/g, '($1) $2-$3'));
const personLink = (id, name) => (id ? h('a', { href: href('person', id) }, fmtPhone(name)) : h('span', null, fmtPhone(name) || '(unknown)'));

function tile(label, value, note, to, cls) {
  const text = typeof value === 'string';
  return h(to ? 'a' : 'div', { class: `tile ${cls || ''}`, href: to || null },
    h('div', { class: 'label' }, label), h('div', { class: `value${text ? ' text' : ''}` }, text ? value : fmtNum(value)),
    note ? h('div', { class: 'note' }, note) : null);
}

let suggestCount = 0;
/** Offer matching names from the warehouse as the owner types in a "person" box. */
function peopleSuggest(input) {
  suggestCount += 1;
  const list = h('datalist', { id: `people-suggest-${suggestCount}` });
  input.setAttribute('list', list.id);
  input.setAttribute('autocomplete', 'off');
  input.addEventListener('input', debounce(async () => {
    const q = input.value.trim();
    if (q.length < 2) return;
    try {
      const found = await api('people', { q, limit: 8, sort: 'messages' });
      list.replaceChildren(...found.items.map((p) => h('option', { value: p.name })));
    } catch { /* suggestions are a nicety */ }
  }, 200));
  return list;
}

function whoField(value, label) {
  const input = h('input', { type: 'text', name: 'who', value: value || '', placeholder: 'Name or number' });
  return field(label || 'Person', [input, peopleSuggest(input)]);
}

// ------------------------------------------------------------------- media --

function noPreview(text) { return h('span', { class: 'noprev' }, text); }

function thumbImage(path, size, alt) {
  const img = h('img', { src: thumbUrl(path, size), alt: alt || '', loading: 'lazy', decoding: 'async' });
  img.addEventListener('load', () => img.classList.add('ready'), { once: true });
  img.addEventListener('error', () => img.replaceWith(noPreview(`No preview (.${extOf(path) || 'file'})`)), { once: true });
  return img;
}

function seededBars(seed, count) {
  let state = 2166136261;
  for (const ch of String(seed)) { state ^= ch.charCodeAt(0); state = Math.imul(state, 16777619); }
  const next = () => { state |= 0; state = (state + 0x6d2b79f5) | 0; let t = Math.imul(state ^ (state >>> 15), 1 | state); t ^= t + Math.imul(t ^ (t >>> 7), 61 | t); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  const bars = [];
  let level = 0.5;
  for (let i = 0; i < count; i += 1) {
    level = Math.max(0.12, Math.min(1, level + (next() - 0.5) * 0.7));
    bars.push(level * (0.55 + 0.45 * Math.sin((i / count) * Math.PI)));
  }
  return bars;
}

/**
 * A recording as a play button, a bar strip that fills as it plays (click or
 * drag to seek) and a clock. The bars are a stylised strip seeded from the
 * record id, not the measured waveform.
 */
function wavePlayer(path, mode, seed, duration) {
  if (!path || mode === 'none') return h('div', { class: 'wave-note' }, 'No recording is stored for this one.');
  const ext = extOf(path) || 'audio';
  const bars = seededBars(seed || path, 56).map((v) => { const bar = h('i'); bar.style.height = `${Math.round(14 + v * 86)}%`; return bar; });
  const live = mode !== 'download';
  const wave = h('div', { class: 'wave', role: live ? 'slider' : null, tabindex: live ? '0' : null, 'aria-label': 'Playback position',
    'aria-valuemin': '0', 'aria-valuemax': '100', 'aria-valuenow': '0' }, bars);
  const time = h('span', { class: 'time' }, `0:00 / ${fmtClock(duration)}`);
  const download = h('a', { class: 'extra', href: mediaUrl(path, true) }, `Download .${ext}`);
  const button = h('button', { class: 'play', type: 'button', disabled: !live, 'aria-label': 'Play recording' }, icon('play', 'solid'));
  const note = h('div', { class: `wave-note${live ? ' hidden' : ''}` }, live ? '' : 'Install ffmpeg to play this recording in the browser.');
  const root = h('div', { class: `wave-player${live ? '' : ' off'}` }, button, wave, time, download, note);
  if (!live) return root;

  let audio = null;
  const total = () => (audio && Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : Number(duration) || 0);
  const paint = () => {
    const length = total();
    const fraction = audio && length ? Math.min(1, audio.currentTime / length) : 0;
    bars.forEach((bar, i) => bar.classList.toggle('on', (i + 0.5) / bars.length <= fraction));
    time.textContent = `${fmtClock(audio ? audio.currentTime : 0)} / ${fmtClock(length)}`;
    wave.setAttribute('aria-valuenow', String(Math.round(fraction * 100)));
  };
  const setIcon = (playing) => { button.replaceChildren(icon(playing ? 'pause' : 'play', 'solid')); button.setAttribute('aria-label', playing ? 'Pause recording' : 'Play recording'); };
  const ensure = () => {
    if (audio) return audio;
    audio = new Audio();
    audio.preload = 'metadata';
    audio.src = mode === 'direct' ? mediaUrl(path) : `api/audio${qs({ path })}`;
    audio.addEventListener('timeupdate', paint);
    audio.addEventListener('loadedmetadata', paint);
    audio.addEventListener('play', () => { if (app.playing && app.playing !== audio) app.playing.pause(); app.playing = audio; setIcon(true); });
    audio.addEventListener('pause', () => setIcon(false));
    audio.addEventListener('ended', () => { audio.currentTime = 0; paint(); });
    audio.addEventListener('error', () => { note.textContent = 'This recording could not be played here. Download it instead.'; note.classList.remove('hidden'); setIcon(false); });
    return audio;
  };
  const toggle = () => { const a = ensure(); if (a.paused) a.play().catch(() => {}); else a.pause(); };
  const seek = (fraction) => { const a = ensure(); const length = total(); if (length) { a.currentTime = Math.max(0, Math.min(length - 0.05, fraction * length)); paint(); } };
  const fractionAt = (event) => { const box = wave.getBoundingClientRect(); return Math.max(0, Math.min(1, (event.clientX - box.left) / box.width)); };
  button.addEventListener('click', toggle);
  wave.addEventListener('pointerdown', (event) => { wave.setPointerCapture(event.pointerId); seek(fractionAt(event)); });
  wave.addEventListener('pointermove', (event) => { if (event.buttons & 1) seek(fractionAt(event)); });
  wave.addEventListener('keydown', (event) => {
    const length = total();
    if (event.key === ' ' || event.key === 'Enter') { event.preventDefault(); toggle(); }
    if ((event.key === 'ArrowRight' || event.key === 'ArrowLeft') && length) { event.preventDefault(); seek(((audio ? audio.currentTime : 0) + (event.key === 'ArrowRight' ? 5 : -5)) / length); }
  });
  return root;
}

// A lightbox that steps through a list: arrow keys, on-screen arrows, Esc.
const gallery = { items: [], index: 0 };

function showGalleryItem() {
  const item = gallery.items[gallery.index];
  if (!item) return;
  let node;
  if (item.kind === 'video' && VIDEO_OK.has(extOf(item.path))) {
    node = h('video', { controls: true, preload: 'metadata', src: mediaUrl(item.path), poster: thumbUrl(item.path, 1600) });
  } else {
    node = h('img', { src: thumbUrl(item.path, 1600), alt: '' });
    node.addEventListener('error', () => node.replaceWith(noPreview('No preview can be made for this file. Download the original instead.')), { once: true });
  }
  const many = gallery.items.length > 1;
  lightbox.replaceChildren(
    h('div', { class: 'lb-media' }, node,
      many ? h('button', { class: 'lb-nav prev', type: 'button', 'aria-label': 'Previous', onclick: () => stepGallery(-1) }, '‹') : null,
      many ? h('button', { class: 'lb-nav next', type: 'button', 'aria-label': 'Next', onclick: () => stepGallery(1) }, '›') : null),
    h('div', { class: 'lb-info' }, item.caption,
      h('a', { href: mediaUrl(item.path), target: '_blank', rel: 'noopener' }, 'Open original'),
      h('a', { href: mediaUrl(item.path, true) }, 'Download'),
      h('span', { class: 'spacer' }),
      many ? h('span', { class: 'muted num' }, `${gallery.index + 1} / ${gallery.items.length}`) : null,
      many ? h('span', { class: 'muted wide-only' }, h('kbd', null, '←'), ' ', h('kbd', null, '→')) : null,
      h('button', { type: 'button', onclick: () => lightbox.close() }, 'Close ', h('kbd', null, 'Esc'))));
}

function stepGallery(delta) {
  const count = gallery.items.length;
  if (count < 2) return;
  gallery.index = (gallery.index + delta + count) % count;
  showGalleryItem();
}

function openGallery(items, index) {
  gallery.items = items.filter((item) => item.path);
  gallery.index = Math.max(0, gallery.items.indexOf(items[index]));
  showGalleryItem();
  if (!lightbox.open) lightbox.showModal();
}

lightbox.addEventListener('click', (event) => { if (event.target === lightbox) lightbox.close(); });
lightbox.addEventListener('close', () => { lightbox.replaceChildren(); gallery.items = []; });
lightbox.addEventListener('keydown', (event) => {
  if (event.target instanceof HTMLVideoElement) return;
  if (event.key === 'ArrowLeft') { event.preventDefault(); stepGallery(-1); }
  if (event.key === 'ArrowRight') { event.preventDefault(); stepGallery(1); }
});

function attachmentNode(a, all) {
  const label = a.name || `${a.kind} attachment`;
  if (!a.held_locally || !a.path) {
    return h('span', { class: 'file-chip' }, label, h('span', { class: 'muted' }, 'not stored locally'));
  }
  if (a.kind === 'image') {
    const images = all.filter((x) => x.kind === 'image' && x.held_locally && x.path).map((x) => ({ path: x.path, kind: 'image', caption: h('span', null, x.name || 'image'), source: x }));
    return h('button', { class: 'thumb-btn', type: 'button', title: label, 'aria-label': `Open image ${label}`,
      onclick: () => openGallery(images, images.findIndex((x) => x.source === a)) }, thumbImage(a.path, 320, label));
  }
  if (a.kind === 'video' && VIDEO_OK.has(extOf(a.path))) {
    return h('video', { class: 'inline', controls: true, preload: 'none', src: mediaUrl(a.path), poster: thumbUrl(a.path, 640), title: label });
  }
  if (a.kind === 'audio') {
    return h('span', { class: 'file-chip' }, label, wavePlayer(a.path, a.audio_mode || 'download', a.path, null));
  }
  return h('span', { class: 'file-chip' }, label,
    h('span', { class: 'muted' }, [a.mime, fmtBytes(a.size)].filter(Boolean).join(' · ')),
    h('a', { href: mediaUrl(a.path, true) }, 'Download'));
}

// ---------------------------------------------------------------- messages --

function daySeparator(at, link) {
  return link ? h('a', { class: 'day', href: href('day', dayOf(at)), title: 'Everything on this day' }, fmtDay(at)) : h('div', { class: 'day' }, fmtDay(at));
}

/**
 * One message as a chat bubble. `m` comes either from a thread page
 * ({sender_name, body, attachments}) or from a merged timeline ({who, text}).
 */
function messageNode(m, opts = {}) {
  const out = m.direction === 'out';
  const aside = m.kind && m.kind !== 'message';
  const who = m.sender_name != null ? m.sender_name : m.who;
  const body = m.body != null ? m.body : m.text;
  const attachments = m.attachments || [];
  const missing = (m.n_attachments || 0) - attachments.length;
  const jump = opts.conversation || opts.threadLink;
  const meta = h('div', { class: 'meta' },
    !out && opts.showSender ? h('span', { class: 'sender' }, who) : null,
    h('time', { title: m.at }, fmtTime(m.at)),
    aside ? h('span', null, m.kind) : null,
    opts.conversation ? h('span', null, out ? 'to ' : 'in ', h('a', { href: href('conversation', m.conversation_key, { at: m.id }) }, m.conversation)) : null,
    opts.threadLink ? h('a', { href: href('conversation', m.conversation_key, { at: m.id }) }, 'open thread') : null);
  return h('div', { class: `msg ${out ? 'out' : 'in'}${aside ? ' aside' : ''}${opts.focus ? ' focus' : ''}`, id: opts.focus ? 'focus-message' : null },
    meta,
    body ? h('div', { class: 'bubble' }, body) : (attachments.length || missing > 0 ? null : h('div', { class: 'bubble muted' }, '(no text)')),
    attachments.length ? h('div', { class: 'files' }, attachments.map((a) => attachmentNode(a, attachments))) : null,
    missing > 0 ? h('div', { class: 'meta' }, `${plural(missing, 'attachment')}${jump ? ': open the thread to see what is stored' : ' not extracted from the export'}`) : null);
}

const CALL_WORDS = {
  in: 'Incoming call', out: 'Outgoing call', missed: 'Missed call', rejected: 'Rejected call', blocked: 'Blocked call',
  voicemail: 'Call sent to voicemail', unknown: 'Call',
};

function eventNode(e, opts = {}) {
  const who = opts.showWho ? h('span', { class: 'who-name' }, personLink(e.person, e.who)) : null;
  if (e.event === 'call') {
    return h('div', { class: 'event call' }, h('span', { class: 'what' }, icon('phone'), CALL_WORDS[e.direction] || CALL_WORDS.unknown), who,
      h('time', { class: 'muted', title: e.at }, fmtTime(e.at)),
      h('span', { class: 'dur num' }, e.duration_s ? fmtDuration(e.duration_s) : 'not connected'));
  }
  return h('div', { class: 'event voicemail' }, h('span', { class: 'what' }, icon('voicemail'), 'Voicemail'), who,
    h('time', { class: 'muted', title: e.at }, fmtTime(e.at)),
    h('span', { class: 'dur num' }, fmtDuration(e.duration_s)),
    wavePlayer(e.audio_path, e.audio_mode || 'none', e.id, e.duration_s),
    e.text ? h('div', { class: 'transcript' }, e.text) : null);
}

function timelineNodes(items, opts) {
  const thread = h('div', { class: 'thread' });
  let day = '';
  for (const e of items) {
    if (dayOf(e.at) !== day) { day = dayOf(e.at); thread.append(daySeparator(e.at, opts.dayLinks)); }
    thread.append(e.event && e.event !== 'message' ? eventNode(e, opts) : messageNode(e, opts.message ? opts.message(e) : opts));
  }
  return thread;
}

function highlight(text, terms) {
  const usable = (terms || []).filter(Boolean).map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  if (!usable.length || !text) return [text || ''];
  const pattern = new RegExp(`(${usable.join('|')})`, 'giu');
  return text.split(pattern).map((piece, i) => (i % 2 ? h('mark', null, piece) : piece));
}

function snippet(text, terms) {
  if (!text || text.length <= 700) return text || '';
  const lower = text.toLowerCase();
  const at = Math.min(...(terms || []).map((t) => lower.indexOf(t)).filter((i) => i >= 0), text.length);
  const start = Math.max(0, (at === text.length ? 0 : at) - 250);
  const end = Math.min(text.length, start + 700);
  return `${start > 0 ? '… ' : ''}${text.slice(start, end)}${end < text.length ? ' …' : ''}`;
}

// ------------------------------------------------------------------- views --

// ---------------------------------------------------------- journeys & home --

const fmtSpan = (start, end) => (start === end ? fmtDay(start) : `${fmtDate(start)} – ${fmtDate(end)}`);

function journeyCard(j) {
  return h('a', { class: `journey-card ${j.kind}`, href: href('journey', j.id) },
    j.kind === 'trip' ? h('span', { class: 'kind' }, j.days > 1 ? `${j.days} days` : 'Trip') : j.kind === 'glimpse' ? h('span', { class: 'kind dim' }, 'One position') : null,
    h('span', { class: 'date' }, fmtSpan(j.start, j.end)),
    h('span', { class: 'title' }, j.title),
    h('span', { class: 'places' }, j.places.filter((x) => x !== j.title).slice(0, 4).join(' · ')),
    h('span', { class: 'facts' }, h('span', null, h('b', null, fmtNum(Math.round(j.far_km))), ' km out'),
      j.photos ? h('span', null, h('b', null, fmtNum(j.photos)), ' photos') : null,
      j.contacts ? h('span', null, h('b', null, fmtNum(j.contacts)), ' messages & calls') : null));
}

async function journeysView(ctx) {
  setTitle('Journeys');
  const box = h('div');
  const only = ctx.params.show === 'all' ? 'all' : 'trips';
  ctx.root.append(h('div', { class: 'head' }, h('h1', null, 'Journeys'),
    h('p', { class: 'sub' }, 'Every time you left home, found from where your phone and your photos say you were. Open one to watch it again.')), box);
  await load(ctx, box, async () => {
    const d = await api('journeys');
    if (!d.journeys.length) return emptyState('No journeys yet', 'They appear once location history or photos with a location are in the warehouse.', 'pin');
    const shown = d.journeys.filter((j) => only === 'all' || j.kind === 'trip');
    const byYear = new Map();
    for (const j of shown) { const y = j.start.slice(0, 4); if (!byYear.has(y)) byYear.set(y, []); byYear.get(y).push(j); }
    const trips = d.journeys.filter((j) => j.kind === 'trip').length;
    return [
      h('div', { class: 'seg', role: 'group', 'aria-label': 'Show' },
        h('a', { href: href('journeys'), 'aria-current': String(only === 'trips') }, `Trips · ${fmtNum(trips)}`),
        h('a', { href: href('journeys', '', { show: 'all' }), 'aria-current': String(only === 'all') }, `Everything · ${fmtNum(d.journeys.length)}`)),
      only === 'all' && d.journeys.some((j) => j.kind === 'glimpse') ? h('p', { class: 'muted small' }, 'Entries marked “One position” rest on a single located record, usually one photo. They show you were recorded there, not how you got there.') : null,
      [...byYear.entries()].map(([year, list]) => [
        h('div', { class: 'year-mark' }, year, h('small', null, `${fmtNum(list.length)} ${only === 'all' ? 'outings' : 'trips'} · farthest ${fmtNum(Math.round(Math.max(...list.map((j) => j.far_km))))} km`)),
        h('div', { class: 'journeys' }, list.map(journeyCard))]),
    ];
  }, 'tiles');
}

/** The 3D scene for a span of days, or the flat replay drawn on this machine when the map is kept offline. */
async function mountSpan(ctx, host, from, to) {
  const doc = await api('span', { from, to });
  if (!ctx.alive()) return null;
  let scene = doc.map_online ? journeyScene(doc, kit) : null;
  if (!scene && from === to) {
    const flat = await api('day/track', { date: from });
    if (!ctx.alive()) return doc;
    scene = createReplay(flat, kit);
  }
  if (scene) { host.replaceChildren(scene.node); ctx.onDispose(() => scene.destroy()); }
  return doc;
}

async function journeyView(ctx) {
  const m = /^(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})$/.exec(ctx.arg || '');
  if (!m) { ctx.root.append(emptyState('No such journey', h('a', { href: href('journeys') }, 'All journeys'), 'pin')); return; }
  const [, start, end] = m;
  setTitle(fmtSpan(start, end));
  const sceneHost = h('div'), box = h('div');
  const title = h('h1', null, fmtSpan(start, end));
  ctx.root.append(h('div', { class: 'crumb' }, h('a', { href: href('journeys') }, 'Journeys'), ' / ', start.slice(0, 4)),
    h('div', { class: 'head' }, title), sceneHost, box);
  await load(ctx, box, async () => {
    const [doc, all] = await Promise.all([mountSpan(ctx, sceneHost, start, end), api('journeys')]);
    const j = all.journeys.find((x) => x.id === ctx.arg);
    if (j) { title.replaceChildren(j.title, h('em', null, '')); setTitle(j.title); }
    const away = (doc.stops || []).filter((x) => !x.home);
    const people = new Map();
    for (const e of doc.events || []) if (e.who && e.type !== 'photo') people.set(e.who, (people.get(e.who) || 0) + (e.n || 1));
    const top = [...people.entries()].sort((a, b) => b[1] - a[1]).slice(0, 12);
    return [
      h('p', { class: 'sub' }, fmtSpan(start, end), j ? ` · ${fmtNum(Math.round(j.far_km))} km from home at the farthest` : ''),
      h('div', { class: 'tiles' }, tile('Distance recorded', `${fmtNum(Math.round(doc.distance_km))} km`), tile('Stops', away.length),
        tile('Photos along the way', (doc.photos || []).length, null, null, 'warm'), tile('Messages & calls', (doc.events || []).filter((e) => e.type !== 'photo').reduce((n, e) => n + (e.n || 1), 0), null, null, 'warm')),
      top.length ? h('section', { class: 'card' }, h('div', { class: 'card-head' }, h('h2', null, 'Who you were in touch with')),
        h('ul', { class: 'chips' }, top.map(([who, n]) => h('li', { class: 'chip' }, who, ' ', h('span', { class: 'num' }, fmtNum(n)))))) : null,
      h('section', { class: 'card' }, h('div', { class: 'card-head' }, h('h2', null, 'Day by day')),
        h('ul', { class: 'chips' }, doc.days.map((day) => h('li', { class: 'chip' }, h('a', { href: href('day', day) }, fmtDay(day)))))),
    ];
  }, 'tiles');
}

async function memoriesView(ctx) {
  setTitle('Memories');
  const host = h('div');
  ctx.root.append(h('div', { class: 'head' }, h('h1', null, 'Memories'),
    h('p', { class: 'sub' }, 'Your photos, standing where they were taken. Turn the Earth, fly in, and they rise.')), host,
    h('p', { class: 'muted small' }, h('a', { href: href('photos') }, 'Browse every photo by date'), ' · ', h('a', { href: href('map') }, 'The flat map, drawn without any map service')));
  await load(ctx, host, async () => {
    const d = await api('photos/points', {});
    if (!d.points.length) return emptyState('No located photos yet', 'Photos with a location appear here once they are in the warehouse.', 'photo');
    const palace = memoryPalace(d.points, kit);
    ctx.onDispose(() => palace.destroy());
    return palace.node;
  }, 'grid');
}

// ---------------------------------------------------------------- settings --

const saveSettings = (body) => request('api/settings', { method: 'POST', body: JSON.stringify(body),
  headers: { 'Content-Type': 'application/json', Accept: 'application/json', 'X-Requested-With': 'factory-dashboard' } });

async function settingsView(ctx) {
  setTitle('Settings');
  const box = h('div');
  ctx.root.append(h('div', { class: 'head' }, h('h1', null, 'Settings'),
    h('p', { class: 'sub' }, 'Choices are saved on this machine the moment you press a button. Nothing here needs a file to be edited.')), box);
  const draw = (d, note) => {
    const m = d.map, has = Boolean(m.mapbox_token);
    const token = h('input', { type: 'password', name: 'token', autocomplete: 'off', spellcheck: 'false', placeholder: has ? 'A token is saved. Paste another to replace it.' : 'pk.…', 'aria-label': 'Mapbox public token' });
    const status = h('p', { class: `set-note ${note && note.bad ? 'bad' : ''}`, role: 'status' }, note ? note.text : '');
    const act = async (body, done) => {
      status.textContent = 'Saving…'; status.classList.remove('bad');
      try { const next = await saveSettings(body); configureMap(next.map); if (ctx.alive()) put(next, { text: done }); }
      catch (error) { status.textContent = error.message; status.classList.add('bad'); }
    };
    const put = (next, n) => box.replaceChildren(...draw(next, n));
    return [
      d.writable ? null : h('div', { class: 'card set-warn' }, 'Settings cannot be saved yet: the settings folder is not writable. If the app runs in Docker, start it again with ', h('code', null, 'docker compose up -d'), '.'),
      d.you ? h('section', { class: 'card set-card' },
        h('div', { class: 'card-head' }, h('h2', null, 'You'), h('span', { class: `set-pill ${d.you.people.length ? 'on' : ''}` }, d.you.people.length ? plural(d.you.people.length, 'contact') : 'Not known yet')),
        h('p', null, 'Your own contact card, and your numbers as your other phones see them. Texts sent from any of these are read as yours, and none of them can be picked as a person in a story: you are in every story already.'),
        d.you.people.length ? h('ul', { class: 'chips you-list' }, d.you.people.map((p) => h('li', { class: 'chip' }, h('a', { href: href('person', p.id) }, p.name), p.handles > 1 ? ` · ${fmtNum(p.handles)} numbers and addresses` : ''))) : null,
        h('p', { class: 'muted small' }, 'Is one of your numbers or addresses missing, or listed by mistake? Open it in ', h('a', { href: href('people') }, 'People'), ' and press “This is me” or “This is not me”.'),
        d.you.regroup ? h('p', { class: 'muted small' }, 'A change is waiting: threads are regrouped the next time the warehouse is built. In a terminal: ', h('code', null, 'factory build')) : null) : null,
      h('section', { class: 'card set-card' },
        h('div', { class: 'card-head' }, h('h2', null, 'The map'), h('span', { class: `set-pill ${m.online ? 'on' : ''}` }, m.online ? 'Online layers on' : 'Kept offline')),
        h('p', null, 'The 3D Earth is public imagery fetched by your browser: satellite pictures, terrain, night lights, place names and building shapes. The hosts learn which area is on screen. They are never sent your messages, photos, names or routes.'),
        h('div', { class: 'set-row' },
          h('button', { type: 'button', class: m.online ? '' : 'primary', onclick: () => act({ online: !m.online }, m.online ? 'The map is now kept offline. Reload the page to apply.' : 'Online map layers are on. Reload the page to apply.') },
            m.online ? 'Keep the map offline' : 'Turn the 3D Earth on'),
          h('span', { class: 'muted small' }, m.online ? 'Offline, journeys replay on a flat map drawn on this machine and no outside host is contacted.' : 'Nothing outside this machine is being contacted.'))),
      h('section', { class: 'card set-card' },
        h('div', { class: 'card-head' }, h('h2', null, 'Mapbox imagery'), h('span', { class: `set-pill ${has ? 'on' : ''}` }, has ? `Saved · ends …${m.mapbox_token.slice(-4)}` : 'Not set')),
        h('p', null, 'Optional. With a Mapbox public token, the satellite imagery comes from Mapbox at twice the sharpness. Without one, the free Esri imagery is used. Either way the buildings, terrain and night lights stay the same.'),
        h('form', { class: 'set-row', onsubmit: (event) => { event.preventDefault(); if (token.value.trim()) act({ mapbox_token: token.value.trim() }, 'Token saved. Open any journey to see Mapbox imagery.'); } },
          token, h('button', { type: 'submit', class: 'primary' }, has ? 'Replace' : 'Save token'),
          has ? h('button', { type: 'button', onclick: () => act({ mapbox_token: '' }, 'Token removed. Back to the free imagery.') }, 'Remove') : null),
        h('ul', { class: 'set-list' },
          h('li', null, 'Create it at mapbox.com → Account → Tokens. Keep the default public scopes; tick no secret scopes; leave the URL restriction empty.'),
          h('li', null, 'It must start with ', h('code', null, 'pk.'), ' A secret token (', h('code', null, 'sk.'), ') is refused here on purpose.'),
          h('li', null, 'It is stored only in the settings folder of your data directory on this machine.')),
        status),
      h('section', { class: 'card set-card' },
        h('div', { class: 'card-head' }, h('h2', null, 'The model on this machine'), h('span', { class: `set-pill ${d.model.available ? 'on' : ''}` }, d.model.available ? 'Answering' : 'Not running')),
        h('p', null, d.model.available ? `Storylines and Ask are read by ${d.model.models.join(', ') || 'a local model'}, running here. Nothing is sent to an outside AI service.`
          : 'Storylines and Ask need a language model running on this machine. Journeys, replays, memories and everything else work without one.'),
        d.model.available ? null : h('p', { class: 'muted small' }, 'Start one from a terminal in the project folder: ', h('code', null, 'scripts/local-ai.sh up'))),
    ];
  };
  await load(ctx, box, async () => draw(await api('settings')), 'tiles');
}

async function overviewView(ctx) {
  setTitle('Home');
  const box = h('div');
  ctx.root.append(box);
  await load(ctx, box, async () => {
    const [d, daily, life, trips] = await Promise.all([api('overview'), api('activity/daily'), api('life').catch(() => ({ places: [], on_this_day: [] })),
      api('journeys').catch(() => ({ journeys: [] }))]);
    const t = d.totals;
    if (!t.first_at) {
      return emptyState('The warehouse is empty', 'Ingest an export with `factory ingest`, then reload this page.', 'inbox');
    }
    const months = Math.max(1, Math.round((new Date(t.last_at.replace(' ', 'T')) - new Date(t.first_at.replace(' ', 'T'))) / 2629800000));
    const span = months < 24 ? `${months} month${months === 1 ? '' : 's'}` : `${Math.round(months / 12)} years`;
    const lt = life.totals || {};
    let globe = null;
    if (life.map_online && life.places.length) { globe = lifeGlobe(life); ctx.onDispose(() => globe.destroy()); }
    const count = (n, label) => (n ? h('div', null, h('b', null, fmtNum(n)), h('span', null, label)) : null);
    const hero = h('section', { class: 'life-hero' }, globe ? globe.node : null,
      h('div', null,
        h('div', { class: 'life-words' }, h('div', { class: 'eyebrow' }, `${fmtDate(t.first_at)} — ${fmtDate(t.last_at)}`),
          h('h1', null, `${span} of your life, `, h('em', null, 'in one place.')),
          h('p', null, 'Every light is somewhere you have been. Everything here was gathered from your own phones and is kept on this machine.')),
        h('div', { class: 'life-count' }, count(t.people, 'people'), count(t.messages, 'messages'), count(t.calls, 'calls'), count(t.photos, 'photos & videos'),
          count(lt.towns, 'towns'), count(lt.states, 'states'), count(lt.countries > 1 ? lt.countries : 0, 'countries'), count(trips.journeys.filter((j) => j.kind === 'trip').length, 'trips'))));
    const otd = life.on_this_day || [];
    const recent = trips.journeys.filter((j) => j.kind === 'trip').slice(0, 8);
    const before = [
      hero,
      otd.length ? [h('div', { class: 'section-rule' }, 'On this day'),
        h('div', { class: 'strip' }, otd.map((o) => h('a', { class: 'otd-card', href: href('day', o.date) },
          h('div', { class: 'ago' }, `${o.years_ago} year${o.years_ago === 1 ? '' : 's'} ago`), h('div', { class: 'date' }, fmtDay(o.date)),
          h('div', { class: 'what' }, [o.place, o.photos ? plural(o.photos, 'photo') : null, o.messages ? plural(o.messages, 'message') : null, o.calls ? plural(o.calls, 'call') : null].filter(Boolean).join(' · ')))))] : null,
      recent.length ? [h('div', { class: 'section-rule' }, 'Recent journeys'), h('div', { class: 'strip' }, recent.map(journeyCard)),
        h('p', { class: 'muted small' }, h('a', { href: href('journeys') }, 'All journeys'))] : null,
      h('div', { class: 'section-rule' }, 'The record'),
    ];
    const heatHost = h('div'), chartHost = h('div');
    queueMicrotask(() => {
      if (!ctx.alive()) return;
      ctx.onDispose(calendarHeatmap(heatHost, daily.days, { onPick: (date) => { location.hash = href('day', date); } }));
      ctx.onDispose(activityCharts(chartHost, d.monthly, { height: 180 }));
    });
    const num = (n) => h('td', { class: 'num' }, n ? fmtNum(n) : '');
    return [
      before,
      h('div', { class: 'tiles' },
        tile('Messages', t.messages, `${fmtNum(t.messages_in)} received · ${fmtNum(t.messages_out)} sent`, href('conversations')),
        tile('People', t.people, 'in your contacts', href('people')),
        tile('Conversations', t.conversations, null, href('conversations')),
        tile('Calls', t.calls, null, href('calls'), 'warm'),
        tile('Voicemails', t.voicemails, null, href('voicemails'), 'warm'),
        tile('Photos & videos', t.photos, `${fmtNum(t.photos_with_gps)} with a location`, href('photos')),
        tile('Attachments', t.attachments, `${fmtNum(t.files)} files catalogued`)),
      h('section', { class: 'card' },
        h('div', { class: 'card-head' }, h('h2', null, 'Every day at a glance'),
          h('span', { class: 'muted small right' }, 'Messages, calls and voicemails per day. Click a day to open it.')),
        heatHost),
      h('section', { class: 'card' }, h('div', { class: 'card-head' }, h('h2', null, 'Month by month')), chartHost),
      h('section', { class: 'card' }, h('div', { class: 'card-head' }, h('h2', null, 'Date coverage by device'),
        h('span', { class: 'muted small right' }, 'A record seen on two phones is stored once and counted under both.')),
      h('div', { class: 'table-wrap' }, h('table', null,
        h('thead', null, h('tr', null, h('th', null, 'Device'), h('th', null, 'Records'), h('th', { class: 'num' }, 'Count'), h('th', null, 'First'), h('th', null, 'Last'))),
        h('tbody', null, d.coverage.map((c) => h('tr', null, h('td', { class: 'name' }, c.device), h('td', null, c.what),
          num(c.n), h('td', { class: 'nowrap' }, h('time', null, fmtDate(c.first_at))), h('td', { class: 'nowrap' }, h('time', null, fmtDate(c.last_at))))))))),
      h('section', { class: 'card' }, h('div', { class: 'card-head' }, h('h2', null, 'Snapshots loaded')),
        h('div', { class: 'table-wrap' }, h('table', null,
          h('thead', null, h('tr', null, h('th', null, 'Device'), h('th', null, 'Source'), h('th', null, 'Registered'),
            ['Messages', 'Contacts', 'Calls', 'Voicemails', 'Photos', 'Attachments', 'Files'].map((x) => h('th', { class: 'num' }, x)))),
          h('tbody', null, d.snapshots.map((sn) => h('tr', null, h('td', { class: 'name' }, sn.device), h('td', { class: 'mono small' }, sn.source),
            h('td', { class: 'nowrap' }, h('time', null, fmtDate(sn.registered_at))),
            [sn.n_messages, sn.n_contacts, sn.n_calls, sn.n_voicemails, sn.n_photos, sn.n_attachments, sn.n_files].map(num))))))),
    ];
  }, 'tiles');
}

function shiftDay(date, delta) {
  const [y, m, d] = date.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1, d + delta)).toISOString().slice(0, 10);
}

async function dayView(ctx) {
  const date = /^\d{4}-\d{2}-\d{2}$/.test(ctx.arg) ? ctx.arg : '';
  if (!date) { ctx.root.append(emptyState('That is not a date', 'Days look like 2026-03-31.', 'calendar')); return; }
  setTitle(fmtDay(date));
  const box = h('div');
  const replayHost = h('div');
  const offset = Number(ctx.params.offset) || 0;
  ctx.root.append(
    h('div', { class: 'crumb' }, h('a', { href: href('overview') }, 'Overview'), ' / day'),
    h('div', { class: 'head' }, h('h1', null, fmtDay(date)),
      h('div', { class: 'links' },
        h('a', { class: 'button', href: href('day', shiftDay(date, -1)) }, '‹ Previous day'),
        h('a', { class: 'button', href: href('day', shiftDay(date, 1)) }, 'Next day ›'))),
    replayHost, box);
  // The day replayed: in 3D on the globe, or on the flat map drawn here when the map is kept offline.
  mountSpan(ctx, replayHost, date, date).catch(() => {});
  await load(ctx, box, async () => {
    const d = await api('day', { date, limit: 200, offset });
    const sm = d.summary;
    const places = d.places || [];
    if (!d.total && !places.length) return emptyState('A quiet day', 'No messages, calls, voicemails or locations are recorded on this date.', 'calendar');
    const placeName = (p) => (p.city ? [p.city, p.region || p.country].filter(Boolean).join(', ')
      : `${Number(p.latitude).toFixed(2)}, ${Number(p.longitude).toFixed(2)}`);
    const pages = () => pager(d, (o) => href('day', date, { offset: o || '' }), 'events');
    return [
      h('div', { class: 'tiles' }, tile('Received', sm.msg_in), tile('Sent', sm.msg_out), tile('Calls', sm.calls, null, null, 'warm'), tile('Voicemails', sm.voicemails, null, null, 'warm')),
      places.length ? h('section', { class: 'card' }, h('div', { class: 'card-head' }, h('h2', null, 'Where you were')),
        h('ul', { class: 'chips' }, places.map((p) => h('li', { class: 'chip', title: `${fmtNum(p.n_points)} location records` },
          placeName(p), ' ', h('span', { class: 'num' }, p.first_at === p.last_at ? fmtTime(p.first_at) : `${fmtTime(p.first_at)} – ${fmtTime(p.last_at)}`))))) : null,
      d.threads.length ? h('section', { class: 'card' }, h('div', { class: 'card-head' }, h('h2', null, 'Who you were talking to')),
        h('ul', { class: 'chips' }, d.threads.map((c) => h('li', { class: 'chip' },
          h('a', { href: href('conversation', c.key, { date }) }, fmtPhone(c.title)), ' ', h('span', { class: 'num' }, fmtNum(c.n)))))) : null,
      pages(),
      timelineNodes(d.items, { showWho: true, message: () => ({ showSender: true, conversation: true }) }),
      pages(),
    ];
  }, 'thread');
}

async function peopleView(ctx) {
  setTitle('People');
  const params = { q: ctx.params.q || '', sort: ctx.params.sort || 'last', offset: Number(ctx.params.offset) || 0 };
  const box = h('div');
  const search = h('input', { type: 'search', name: 'q', value: params.q, placeholder: 'Name, number or email', 'aria-label': 'Find a person', 'data-slash': true });
  const state = () => ({ q: params.q, sort: params.sort === 'last' ? '' : params.sort });
  const refresh = () => {
    history.replaceState(null, '', href('people', '', { ...state(), offset: params.offset || '' }));
    return load(ctx, box, async () => {
      const d = await api('people', { q: params.q, sort: params.sort, limit: 50, offset: params.offset });
      if (!d.total) return emptyState(params.q ? 'Nobody matches that' : 'No people yet', params.q ? 'Try part of a name, or the last digits of a number.' : null, 'people');
      const pages = () => pager(d, (offset) => href('people', '', { ...state(), offset: offset || '' }), 'people');
      const most = Math.max(1, ...d.items.map((p) => p.n_messages));
      return [pages(),
        h('div', { class: 'people-grid' }, d.items.map((p) => {
          const share = h('i');
          share.style.width = `${Math.max(3, Math.round((p.n_messages / most) * 100))}%`;
          return h('a', { class: `person-card tone-${tone(p.name)}`, href: href('person', p.id) },
            h('span', { class: 'orb', 'aria-hidden': 'true' }, initials(p.name)),
            h('span', { class: 'who' }, h('b', null, fmtPhone(p.name)), p.you ? h('em', { class: 'is-you' }, 'you') : p.in_contacts ? null : h('em', null, 'not in contacts')),
            h('span', { class: 'meta' }, [p.n_messages ? plural(p.n_messages, 'message') : null, p.n_calls ? plural(p.n_calls, 'call') : null,
              p.n_voicemails ? plural(p.n_voicemails, 'voicemail') : null, p.n_groups ? plural(p.n_groups, 'group chat') : null].filter(Boolean).join(' · ') || 'groups only'),
            h('span', { class: 'presence', 'aria-hidden': 'true' }, share),
            h('span', { class: 'last' }, p.last_at ? ['last ', h('time', null, fmtDate(p.last_at))] : ''));
        })),
        pages()];
    });
  };
  search.addEventListener('input', debounce(() => { params.q = search.value.trim(); params.offset = 0; refresh(); }, 250));
  const sort = h('select', { name: 'sort', onchange: (event) => { params.sort = event.target.value; params.offset = 0; refresh(); } },
    [['last', 'Most recent contact'], ['messages', 'Most messages'], ['calls', 'Most calls'], ['name', 'Name']]
      .map(([v, text]) => h('option', { value: v, selected: v === params.sort }, text)));
  ctx.root.append(
    h('div', { class: 'head' }, h('h1', null, 'People'),
      h('div', { class: 'sub' }, 'Everyone you have exchanged messages, calls or voicemail with. Message counts are for one-to-one conversations.')),
    h('form', { class: 'filters', onsubmit: (event) => { event.preventDefault(); params.q = search.value.trim(); params.offset = 0; refresh(); } },
      field('Find', search, 'grow'), field('Sort by', sort)),
    box);
  await refresh();
}

/** A steady colour family for a name: the same person is always the same light. */
const tone = (name) => [...String(name || '')].reduce((sum, ch) => (sum * 31 + ch.codePointAt(0)) % 997, 7) % 4;

function initials(name) {
  const words = String(name || '').replace(/[^\p{L}\p{N} ]/gu, ' ').trim().split(/\s+/).filter((w) => /^\p{L}/u.test(w));
  if (!words.length) return '#';
  return (words[0][0] + (words.length > 1 ? words[words.length - 1][0] : '')).toUpperCase();
}

async function personView(ctx) {
  const id = ctx.arg;
  const p = ctx.params;
  const groups = p.groups === '1';
  const filters = { since: p.since || '', until: p.until || '', groups, types: p.types || '', order: p.order || '', offset: Number(p.offset) || 0 };
  const to = (changes) => href('person', id, { ...filters, groups: filters.groups ? 1 : '', offset: '', ...changes });
  const head = h('div'), timeline = h('div');
  ctx.root.append(h('div', { class: 'crumb' }, h('a', { href: href('people') }, 'People'), ' /'), head, timeline);

  const filtered = Boolean(p.since || p.until || p.types || p.order || p.offset);
  const headReady = load(ctx, head, async () => {
    const [d, daily] = await Promise.all([api('person', { id, groups }), api('activity/daily', { id, groups })]);
    setTitle(fmtPhone(d.name));
    const t = d.totals;
    const heatHost = h('div'), chartHost = h('div');
    const range = filters.since && filters.until ? [filters.since, filters.until] : null;
    queueMicrotask(() => {
      if (!ctx.alive()) return;
      ctx.onDispose(calendarHeatmap(heatHost, daily.days, { selected: range, showYears: 2,
        onPick: (date) => { location.hash = to({ since: date, until: date }); } }));
      ctx.onDispose(activityCharts(chartHost, d.monthly, { height: 120, selected: range && [range[0].slice(0, 7), range[1].slice(0, 7)],
        onPick: (month) => { location.hash = to({ since: `${month}-01`, until: monthEnd(month) }); } }));
    });
    const stat = (value, label) => h('div', null, h('b', null, fmtNum(value)), h('span', null, label));
    // "This is me": your own card, or one of your numbers seen from another phone. The app then reads what it
    // sent as yours and keeps it out of the people a story can be about.
    const meNote = h('span', { class: 'muted small', role: 'status' });
    const meButton = h('button', { type: 'button', class: 'button', onclick: async () => {
      meButton.disabled = true; meNote.textContent = 'Saving…';
      try { await post('me', { id, mine: !d.you }); if (ctx.alive()) render(); }
      catch (error) { meButton.disabled = false; meNote.textContent = error.message; }
    } }, icon('user'), d.you ? 'This is not me' : 'This is me');
    const WHY = { phone: 'It holds the number of one of your phones.', marked: 'You said so.', card: 'It shares a contact card with one of your numbers.' };
    return [
      h('section', { class: 'hero' },
        h('div', { class: 'avatar', 'aria-hidden': 'true' }, initials(d.name)),
        h('div', { class: 'who' }, h('h1', null, fmtPhone(d.name)),
          h('div', { class: 'span' }, t.first_at ? `${fmtDate(t.first_at)}  →  ${fmtDate(t.last_at)}` : 'No one-to-one contact recorded'),
          h('ul', { class: 'chips', 'aria-label': 'Numbers and addresses' }, d.you ? h('li', { class: 'chip you-chip' }, 'This is you') : null,
            d.handles.map((x) => h('li', { class: 'chip' }, fmtPhone(x))),
            d.in_contacts ? null : h('li', { class: 'chip' }, 'not in contacts'))),
        h('div', { class: 'hero-stats' }, stat(t.msg_in, 'Received'), stat(t.msg_out, 'Sent'), stat(t.calls, 'Calls'), stat(t.voicemails, 'Voicemails'))),
      d.you ? h('section', { class: 'card you-card' },
        h('p', null, h('b', null, 'This is you. '), WHY[d.you] || '', ' What is listed here is what you sent to yourself or between your own phones. Texts you sent from any of these numbers are read as yours, and you are part of every story already, so you never add yourself to one.'),
        d.regroup ? h('p', { class: 'muted small' }, 'Threads are regrouped the next time the warehouse is built. In a terminal: ', h('code', null, 'factory build')) : null) : null,
      h('div', { class: 'links' },
        h('a', { class: 'button', href: href('search', '', { who: d.name }) }, icon('search'), 'Search their messages'),
        h('a', { class: 'button', href: href('calls', '', { person: id }) }, icon('phone'), 'Calls'),
        h('a', { class: 'button', href: href('voicemails', '', { person: id }) }, icon('voicemail'), 'Voicemail'),
        h('a', { class: 'button', href: href('ask', '', { who: d.name }) }, icon('terminal'), 'Ask about them'),
        meButton, meNote),
      h('section', { class: 'card' },
        h('div', { class: 'card-head' }, h('h2', null, 'When you were in touch'),
          h('span', { class: 'muted small right' }, groups ? 'Includes group chats. ' : 'One-to-one only. ', 'Click a day or a month to read it below.')),
        heatHost, h('div', { class: 'card-head' }), chartHost),
      h('details', { class: 'more' },
        h('summary', null, `Conversations with ${d.name} (${fmtNum(d.conversations.length)})`),
        h('div', { class: 'table-wrap' }, h('table', null,
          h('thead', null, h('tr', null, h('th', null, 'Conversation'), h('th', null, 'Kind'), h('th', { class: 'num' }, 'Messages'), h('th', null, 'First'), h('th', null, 'Last'))),
          h('tbody', null, d.conversations.map((c) => h('tr', null,
            h('td', { class: 'name' }, h('a', { href: href('conversation', c.key) }, fmtPhone(c.title))), h('td', null, c.kind === 'direct' ? 'one-to-one' : c.kind),
            h('td', { class: 'num' }, fmtNum(c.n_messages)), h('td', { class: 'nowrap' }, h('time', null, fmtDate(c.first_at))), h('td', { class: 'nowrap' }, h('time', null, fmtDate(c.last_at))))))))),
    ];
  }, 'tiles');

  const types = new Set((filters.types || 'message,call,voicemail').split(','));
  const form = filterForm((v) => {
    const chosen = ['message', 'call', 'voicemail'].filter((k) => v[`t_${k}`]);
    location.hash = to({ since: v.since, until: v.until, groups: v.groups ? 1 : '', order: v.order,
      types: chosen.length === 3 || !chosen.length ? '' : chosen.join(',') });
  },
  dateField('From', 'since', filters.since), dateField('To', 'until', filters.until),
  h('div', { class: 'checks' }, check('Messages', 't_message', types.has('message')), check('Calls', 't_call', types.has('call')),
    check('Voicemail', 't_voicemail', types.has('voicemail')), check('Include group chats', 'groups', groups)),
  selectField('Order', 'order', filters.order, [['', 'Oldest first'], ['desc', 'Newest first']]),
  h('button', { class: 'primary', type: 'submit' }, 'Apply'),
  h('a', { class: 'button', href: href('person', id) }, 'Clear'));
  const list = h('div');
  timeline.append(h('h2', null, 'Timeline'), form, list);

  await load(ctx, list, async () => {
    const d = await api('person/timeline', { id, since: filters.since, until: filters.until, groups, types: filters.types,
      order: filters.order, limit: 100, offset: filters.offset });
    if (!d.total) return emptyState('Nothing in that range', 'Widen the dates or clear the filters.', 'calendar');
    const pages = () => pager(d, (offset) => to({ offset: offset || '' }), 'events');
    return [pages(), timelineNodes(d.items, { dayLinks: true, message: (e) => (e.conversation_kind === 'direct'
      ? { threadLink: true } : { showSender: true, conversation: true }) }), pages()];
  }, 'thread');
  // After picking a day, a month or a page, land on the timeline rather than back at the top.
  await headReady;
  if (filtered && ctx.alive()) requestAnimationFrame(() => timeline.scrollIntoView({ block: 'start' }));
}

async function searchView(ctx) {
  setTitle('Search');
  const p = ctx.params;
  const offset = Number(p.offset) || 0;
  const to = (changes) => href('search', '', { q: p.q, who: p.who, since: p.since, until: p.until, order: p.order, ...changes });
  const query = h('input', { type: 'search', name: 'q', value: p.q || '', placeholder: 'Words, or "an exact phrase"', autofocus: !p.q, 'data-slash': true });
  const box = h('div');
  ctx.root.append(
    h('div', { class: 'head' }, h('h1', null, 'Search messages'),
      h('div', { class: 'sub' }, 'Every word has to appear in the message. Put quotes round an exact phrase.')),
    filterForm((v) => { location.hash = href('search', '', v); },
      field('Text', query, 'grow'), whoField(p.who, 'Person (optional)'),
      dateField('From', 'since', p.since), dateField('To', 'until', p.until),
      selectField('Order', 'order', p.order, [['', 'Newest first'], ['asc', 'Oldest first']]),
      h('button', { class: 'primary', type: 'submit' }, icon('search'), 'Search')),
    box);
  if (!(p.q || '').trim()) {
    box.append(emptyState('What are you looking for?', 'Search every message you have sent or received. Narrow it to a person or a date range if you like.', 'search'));
    if (!p.q) queueMicrotask(() => query.focus());
    return;
  }
  await load(ctx, box, async () => {
    const d = await api('search', { q: p.q, who: p.who, since: p.since, until: p.until, order: p.order, limit: 25, offset });
    if (!d.total) return emptyState('No messages match', 'Try fewer words, or drop the person and date filters.', 'search');
    const pages = () => pager(d, (o) => to({ offset: o || '' }), 'messages');
    const line = (m, cls, terms) => (m ? h('div', { class: `line ${cls}` }, h('span', { class: 'who' }, m.sender_name),
      cls === 'hit' ? highlight(snippet(m.body, terms), terms) : (m.body || h('span', { class: 'muted' }, '(no text)'))) : null);
    return [pages(), d.items.map((m) => h('article', { class: 'result' },
      h('div', { class: 'where' },
        h('a', { class: 'title', href: href('conversation', m.conversation_key, { at: m.id }) }, m.conversation),
        m.conversation_kind === 'group' ? h('span', { class: 'badge' }, 'group') : null,
        h('time', { class: 'muted nowrap small', title: m.at }, fmtDateTime(m.at)),
        h('a', { class: 'open', href: href('conversation', m.conversation_key, { at: m.id }) }, 'Open conversation here →')),
      line(m.before, 'ctx'), line(m, 'hit', d.terms), line(m.after, 'ctx'))), pages()];
  });
}

async function conversationsView(ctx) {
  setTitle('Messages');
  const p = ctx.params;
  const box = h('div');
  ctx.root.append(
    h('div', { class: 'head' }, h('h1', null, 'Conversations')),
    filterForm((v) => { location.hash = href('conversations', '', v); },
      field('Find', h('input', { type: 'search', name: 'q', value: p.q || '', placeholder: 'Name or number in the conversation', 'data-slash': true }), 'grow'),
      selectField('Kind', 'kind', p.kind, [['', 'All'], ['direct', 'One-to-one'], ['group', 'Group']]),
      h('button', { class: 'primary', type: 'submit' }, 'Show')),
    box);
  await load(ctx, box, async () => {
    const d = await api('conversations', { q: p.q, kind: p.kind, limit: 50, offset: Number(p.offset) || 0 });
    if (!d.total) return emptyState('No conversations match', null, 'chat');
    const pages = () => pager(d, (o) => href('conversations', '', { q: p.q, kind: p.kind, offset: o || '' }), 'conversations');
    return [pages(), h('div', { class: 'rows' }, d.items.map((c) => h('a', { class: `row-card tone-${tone(c.title)}`, href: href('conversation', c.key) },
      h('span', { class: `orb ${c.kind === 'group' ? 'group' : ''}`, 'aria-hidden': 'true' }, c.kind === 'group' ? '⁂' : initials(c.title)),
      h('span', { class: 'who' }, h('b', null, fmtPhone(c.title)), h('em', null, c.kind === 'direct' ? 'one to one' : c.kind)),
      h('span', { class: 'span' }, h('time', null, fmtDate(c.first_at)), ' → ', h('time', null, fmtDate(c.last_at))),
      h('span', { class: 'count' }, h('b', null, fmtNum(c.n_messages)), ' messages')))), pages()];
  });
}

async function conversationView(ctx) {
  const key = ctx.arg;
  const p = ctx.params;
  const box = h('div');
  ctx.root.append(h('div', { class: 'crumb' }, h('a', { href: href('conversations') }, 'Messages'), ' /'), box);
  await load(ctx, box, async () => {
    const d = await api('conversation', { key, limit: 100, around: p.at, date: p.date, offset: p.offset,
      end: !p.at && !p.date && p.offset == null });
    const c = d.conversation;
    setTitle(fmtPhone(c.title));
    const lastStart = d.total ? Math.floor((d.total - 1) / d.limit) * d.limit : 0;
    const link = (text, params, enabled) => h('a', { class: 'button', href: enabled ? href('conversation', key, params) : null, 'aria-disabled': enabled ? null : 'true' }, text);
    const pages = () => h('nav', { class: 'pager', 'aria-label': 'Pages' },
      h('span', { class: 'count num' }, d.total ? `Messages ${fmtNum(d.offset + 1)}–${fmtNum(Math.min(d.offset + d.limit, d.total))} of ${fmtNum(d.total)}` : 'No messages'),
      link('Oldest', { offset: 0 }, d.offset > 0), link('‹ Earlier', { offset: Math.max(0, d.offset - d.limit) }, d.offset > 0),
      link('Later ›', { offset: d.offset + d.limit }, d.offset + d.limit < d.total), link('Latest', {}, d.offset < lastStart));
    const thread = h('div', { class: 'thread' });
    let day = '';
    for (const m of d.messages) {
      if (dayOf(m.at) !== day) { day = dayOf(m.at); thread.append(daySeparator(m.at, true)); }
      thread.append(messageNode(m, { showSender: c.kind !== 'direct', focus: m.id === d.focus }));
    }
    if (d.focus) queueMicrotask(() => { const el = document.getElementById('focus-message'); if (el) el.scrollIntoView({ block: 'center' }); });
    const kind = c.kind === 'direct' ? 'One-to-one' : c.kind === 'group' ? 'Group' : 'Unknown';
    return [
      h('section', { class: 'hero' },
        h('div', { class: 'avatar', 'aria-hidden': 'true' }, c.kind === 'group' ? icon('people') : initials(c.title)),
        h('div', { class: 'who' }, h('h1', null, fmtPhone(c.title)),
          h('div', { class: 'span' }, `${fmtDate(c.first_at)}  →  ${fmtDate(c.last_at)}`),
          h('ul', { class: 'chips', 'aria-label': 'People in this conversation' }, c.parties.map((x) => h('li', { class: 'chip' }, personLink(x.id, x.name))))),
        h('div', { class: 'hero-stats' }, h('div', null, h('b', null, fmtNum(d.total)), h('span', null, `${kind} messages`)))),
      filterForm((v) => { if (v.date) location.hash = href('conversation', key, { date: v.date }); },
        dateField('Jump to date', 'date', p.date || ''), h('button', { type: 'submit' }, 'Go')),
      pages(), thread, pages(),
    ];
  }, 'thread');
}

async function callsView(ctx) {
  setTitle('Calls');
  const p = ctx.params;
  const box = h('div');
  const keep = { q: p.q, direction: p.direction, since: p.since, until: p.until, person: p.person };
  ctx.root.append(
    h('div', { class: 'head' }, h('h1', null, 'Calls'),
      p.person ? h('div', { class: 'sub' }, 'Showing one person. ', h('a', { href: href('calls') }, 'Show everyone')) : null),
    filterForm((v) => { location.hash = href('calls', '', { ...v, person: p.person }); },
      field('Who', h('input', { type: 'search', name: 'q', value: p.q || '', placeholder: 'Name or number', 'data-slash': true }), 'grow'),
      selectField('Direction', 'direction', p.direction, [['', 'All'], ['in', 'Incoming'], ['out', 'Outgoing'], ['missed', 'Missed'],
        ['rejected', 'Rejected'], ['blocked', 'Blocked'], ['voicemail', 'To voicemail'], ['unknown', 'Unknown']]),
      dateField('From', 'since', p.since), dateField('To', 'until', p.until),
      h('button', { class: 'primary', type: 'submit' }, 'Show')),
    box);
  await load(ctx, box, async () => {
    const d = await api('calls', { ...keep, limit: 50, offset: Number(p.offset) || 0 });
    if (!d.total) return emptyState('No calls match', 'Change the filters to see more of the call log.', 'phone');
    const pages = () => pager(d, (o) => href('calls', '', { ...keep, offset: o || '' }), 'calls');
    return [h('div', { class: 'tiles' }, tile('Calls', d.total, null, null, 'warm'), tile('Time on the line', fmtDuration(d.total_seconds), null, null, 'warm')),
      pages(), h('div', { class: 'rows' }, d.items.map((c) => {
        const longest = Math.max(60, ...d.items.map((x) => x.duration_s || 0));
        const length = h('i');
        length.style.width = `${Math.round(((c.duration_s || 0) / longest) * 100)}%`;
        const word = (CALL_WORDS[c.direction] || 'Call').replace(/ call$/, '').replace(/^Call sent to /, 'To ');
        return h('div', { class: `row-card call ${c.direction}` },
          h('span', { class: 'orb glyph', 'aria-hidden': 'true' }, { in: '↙', out: '↗', missed: '✕', rejected: '✕', blocked: '⦸', voicemail: '◉' }[c.direction] || '•'),
          h('span', { class: 'who' }, h('b', null, personLink(c.person, c.party_name)), h('em', null, word, c.handle && c.handle !== c.party_name ? ` · ${fmtPhone(c.handle)}` : '')),
          h('span', { class: 'span' }, h('a', { href: href('day', dayOf(c.at)), title: 'Everything on this day' }, h('time', null, fmtDateTime(c.at)))),
          h('span', { class: 'count' }, c.duration_s ? h('b', null, fmtDuration(c.duration_s)) : h('em', null, 'no answer'), h('span', { class: 'presence', 'aria-hidden': 'true' }, length)));
      })), pages()];
  });
}

async function voicemailsView(ctx) {
  setTitle('Voicemail');
  const p = ctx.params;
  const box = h('div');
  const keep = { q: p.q, since: p.since, until: p.until, person: p.person };
  ctx.root.append(
    h('div', { class: 'head' }, h('h1', null, 'Voicemail'),
      p.person ? h('div', { class: 'sub' }, 'Showing one person. ', h('a', { href: href('voicemails') }, 'Show everyone')) : null),
    filterForm((v) => { location.hash = href('voicemails', '', { ...v, person: p.person }); },
      field('Find', h('input', { type: 'search', name: 'q', value: p.q || '', placeholder: 'Caller, number or words in the transcript', 'data-slash': true }), 'grow'),
      dateField('From', 'since', p.since), dateField('To', 'until', p.until),
      h('button', { class: 'primary', type: 'submit' }, 'Show')),
    box);
  await load(ctx, box, async () => {
    const d = await api('voicemails', { ...keep, limit: 25, offset: Number(p.offset) || 0 });
    if (!d.total) return emptyState('No voicemail matches', null, 'voicemail');
    const pages = () => pager(d, (o) => href('voicemails', '', { ...keep, offset: o || '' }), 'voicemails');
    const terms = (p.q || '').toLowerCase().split(/\s+/).filter(Boolean).slice(0, 1);
    return [pages(), d.items.map((v) => h('article', { class: 'vm' },
      h('div', null,
        h('div', { class: 'top-line' },
          h('span', { class: 'name' }, personLink(v.person, v.party_name)),
          h('time', { class: 'muted nowrap small', title: v.at }, fmtDateTime(v.at)),
          v.trashed ? h('span', { class: 'badge' }, 'deleted on phone') : null,
          h('span', { class: 'muted small mono' }, (v.seen_on || []).join(', '))),
        wavePlayer(v.audio_path, v.audio_mode || 'none', v.id, v.duration_s)),
      v.transcript ? h('p', { class: 'transcript' }, highlight(v.transcript, terms)) : h('p', { class: 'transcript muted' }, 'No transcript.'))), pages()];
  });
}

function photoCaption(p) {
  return [h('time', null, p.at ? fmtDateTime(p.at) : 'Undated'), h('span', { class: 'muted mono' }, p.device),
    p.width ? h('span', { class: 'muted num' }, `${p.width} × ${p.height}`) : null,
    p.kind === 'video' && p.duration_s ? h('span', { class: 'muted num' }, fmtClock(p.duration_s)) : null,
    p.latitude != null ? h('span', { class: 'muted num' }, `${p.latitude.toFixed(5)}, ${p.longitude.toFixed(5)}`) : null];
}

/** Tiles for a justified grid: each grows in proportion to its aspect ratio so rows fill the width. */
function photoTiles(items, rowHeight) {
  const entries = items.map((p) => ({ path: p.path, kind: p.kind, caption: photoCaption(p), source: p }));
  return items.map((p, i) => {
    const ratio = Math.max(0.56, Math.min(2.2, p.width && p.height ? p.width / p.height : 4 / 3));
    const label = `${p.kind === 'video' ? 'Video' : 'Photo'}, ${p.at ? fmtDateTime(p.at) : 'undated'}`;
    const el = h('button', { class: 'photo', type: 'button', title: label, 'aria-label': label, disabled: !p.path,
      onclick: () => openGallery(entries, i) },
    p.path ? thumbImage(p.path, 320, '') : noPreview('Original is only in the cloud'),
    p.kind === 'video' ? h('span', { class: 'tag' }, `▶ ${fmtClock(p.duration_s)}`) : null,
    p.favorite ? h('span', { class: 'tag right', title: 'Favourite' }, '♥') : null);
    el.style.flexGrow = String(Math.round(ratio * 100));
    el.style.flexBasis = `${Math.round(ratio * rowHeight)}px`;
    el.style.aspectRatio = String(ratio);
    return el;
  });
}

const PHOTO_KINDS = [['', 'Photos and videos'], ['image', 'Photos'], ['video', 'Videos']];

async function photosView(ctx) {
  setTitle('Photos');
  const p = ctx.params;
  const keep = { month: p.month, since: p.since, until: p.until, kind: p.kind, gps: p.gps, local: p.local, favorite: p.favorite, hidden: p.hidden };
  const months = h('select', { name: 'month' }, h('option', { value: '' }, 'All months'));
  const box = h('div');
  ctx.root.append(
    h('div', { class: 'head' }, h('h1', null, 'Photos'),
      h('div', { class: 'links' }, h('a', { class: 'button', href: href('map', '', { since: p.since, until: p.until, month: p.month, kind: p.kind }) }, icon('pin'), 'See these on the map'))),
    filterForm((v) => { location.hash = href('photos', '', v); },
      field('Month', months), dateField('From', 'since', p.since), dateField('To', 'until', p.until),
      selectField('Show', 'kind', p.kind, PHOTO_KINDS),
      h('div', { class: 'checks' }, check('Has a location', 'gps', p.gps), check('Stored locally', 'local', p.local),
        check('Favourites', 'favorite', p.favorite), check('Include hidden', 'hidden', p.hidden)),
      h('button', { class: 'primary', type: 'submit' }, 'Show'), h('a', { class: 'button', href: href('photos') }, 'Clear')),
    h('div', null, app.meta && !app.meta.features.thumbnails
      ? h('p', { class: 'muted small' }, 'Thumbnails need the Pillow library (and pillow-heif for .heic). Without it only formats the browser reads natively are shown.') : null),
    box);
  api('photos/months', { hidden: p.hidden }).then((d) => {
    if (!ctx.alive()) return;
    for (const m of d.months) {
      if (m.month) months.append(h('option', { value: m.month, selected: m.month === p.month }, `${fmtMonthLong(m.month)} (${fmtNum(m.n)})`));
    }
  }).catch(() => {});
  await load(ctx, box, async () => {
    const d = await api('photos', { ...keep, limit: 120, offset: Number(p.offset) || 0 });
    if (!d.total) return emptyState('No photos match', 'Change the month or clear the filters.', 'photo');
    const pages = () => pager(d, (o) => href('photos', '', { ...keep, offset: o || '' }), 'items');
    const all = photoTiles(d.items, 168);
    const nodes = [pages()];
    let month = null, grid = null, count = 0, counter = null;
    d.items.forEach((item, i) => {
      if (item.month !== month || !grid) {
        if (counter) counter.textContent = fmtNum(count);
        month = item.month; count = 0;
        grid = h('div', { class: 'justified' });
        counter = h('span');
        nodes.push(h('div', { class: 'month-head' }, h('b', null, month ? fmtMonthLong(month) : 'Undated'), counter), grid);
      }
      count += 1;
      grid.append(all[i]);
    });
    if (counter) counter.textContent = fmtNum(count);
    nodes.push(pages());
    return nodes;
  }, 'grid');
}

async function mapView(ctx) {
  setTitle('Map');
  const p = ctx.params;
  const filters = { since: p.since, until: p.until, month: p.month, kind: p.kind, hidden: p.hidden };
  const canvas = h('canvas', { tabindex: '0', role: 'img', 'aria-label': 'Map of photo locations. Use the list below the map to read the photos in a selected area.' });
  const note = h('div', { class: 'map-note' }, 'Loading locations…');
  const picked = h('div');
  let map = null;
  ctx.root.append(
    h('div', { class: 'head' }, h('h1', null, 'Photo map'),
      h('div', { class: 'sub' }, 'Drawn on this machine from the coordinates in your photos. There is no background map, so no location is ever sent to a map service.')),
    filterForm((v) => { location.hash = href('map', '', v); },
      dateField('From', 'since', p.since), dateField('To', 'until', p.until), selectField('Show', 'kind', p.kind, PHOTO_KINDS),
      h('div', { class: 'checks' }, check('Include hidden', 'hidden', p.hidden)),
      h('button', { class: 'primary', type: 'submit' }, 'Show'), h('a', { class: 'button', href: href('map') }, 'Clear')),
    h('div', { class: 'map-wrap' }, canvas, note,
      h('div', { class: 'map-tools' },
        h('button', { type: 'button', title: 'Zoom in (+)', 'aria-label': 'Zoom in', onclick: () => map && map.zoomBy(1.8) }, '+'),
        h('button', { type: 'button', title: 'Zoom out (-)', 'aria-label': 'Zoom out', onclick: () => map && map.zoomBy(1 / 1.8) }, '−'),
        h('button', { type: 'button', title: 'Show everything (0)', 'aria-label': 'Show everything', onclick: () => map && map.fit() }, '⤢'))),
    h('p', { class: 'muted small' }, 'Drag to move, scroll or pinch to zoom, double-click to zoom in. Click a circle to list the photos taken there.'),
    picked);

  async function showCluster(cluster, offset) {
    if (!cluster) { picked.replaceChildren(); return; }
    const pad = 0.00002;
    const bbox = [cluster.south - pad, cluster.west - pad, cluster.north + pad, cluster.east + pad]
      .map((v, i) => Math.max(i % 2 ? -180 : -90, Math.min(i % 2 ? 180 : 90, v)).toFixed(6)).join(',');
    await load(ctx, picked, async () => {
      const d = await api('photos', { ...filters, bbox, limit: 60, offset });
      const step = (text, to, enabled) => h('button', { type: 'button', disabled: !enabled, onclick: () => showCluster(cluster, to) }, text);
      return [h('h2', null, `${plural(d.total, 'photo')} in the selected area`),
        d.total > d.limit ? h('div', { class: 'pager' },
          h('span', { class: 'count num' }, `${fmtNum(d.offset + 1)}–${fmtNum(Math.min(d.offset + d.limit, d.total))}`),
          step('Previous', Math.max(0, d.offset - d.limit), d.offset > 0), step('Next', d.offset + d.limit, d.offset + d.limit < d.total)) : null,
        h('div', { class: 'justified' }, photoTiles(d.items, 120))];
    }, 'grid');
  }

  map = createMap(canvas, { onSelect: (cluster) => showCluster(cluster, 0) });
  ctx.onDispose(() => map.destroy());
  try {
    const d = await api('photos/points', filters);
    if (!ctx.alive()) return;
    map.setPoints(d.points);
    note.textContent = d.points.length
      ? `${plural(d.points.length, 'located photo')}${d.truncated ? ' (first 50,000 shown)' : ''}`
      : 'No photos with a location in this range';
  } catch (error) {
    if (ctx.alive()) { note.classList.add('hidden'); picked.replaceChildren(errorState(error)); }
  }
}

// --------------------------------------------------------------------- ask --
// Questions outlive the view: an answer that arrives while the owner is on
// another page is still there when they come back (until the tab is reloaded).

const ask = { log: [], redraw: null };
// The server does not report progress, so these steps are staged by elapsed
// time. They describe the order things really happen in, nothing more.
const ASK_STEPS = [[0, 'Finding the records that match'], [1.5, 'Handing them to the model on this machine'], [4, 'Model is reading and writing']];

/** The waiting state. Built once and then only retouched, so its Cancel button stays put under the pointer. */
function thinkingNode(entry) {
  const steps = ASK_STEPS.map(([, label]) => {
    const tick = h('span', { class: 'tick', 'aria-hidden': 'true' });
    return { tick, row: h('div', { class: 'step' }, tick, h('span', { class: 'label' }, label)) };
  });
  const elapsed = h('span', { class: 'elapsed', 'aria-hidden': 'true' });
  const hint = h('span', { class: 'muted' });
  const node = h('div', { class: 'thinking' },
    h('div', { role: 'status', 'aria-label': 'The local model is working' }, steps.map((step) => step.row)),
    h('div', { class: 'row' }, elapsed, hint, h('button', { type: 'button', onclick: () => entry.abort.abort() }, 'Cancel')));
  node.dataset.thinking = '1';
  node.paint = () => {
    const seconds = (Date.now() - entry.started) / 1000;
    const live = ASK_STEPS.filter(([from]) => seconds >= from).length - 1;
    steps.forEach((step, i) => {
      const cls = `step${i < live ? ' done' : i === live ? ' live' : ''}`;
      if (step.row.className !== cls) step.row.className = cls;
      step.tick.textContent = i < live ? '✓' : i === live ? '›' : '·';
    });
    elapsed.textContent = `${fmtClock(seconds)} elapsed`;
    hint.textContent = seconds > 60 ? 'Still working. Long histories can take up to two minutes.'
      : 'Usually 10 seconds to 2 minutes. You can leave this page; the answer will wait here.';
  };
  node.paint();
  return node;
}

function askEntryNode(entry) {
  const scope = [entry.who ? `about ${entry.who}` : null, entry.since ? `from ${entry.since}` : null, entry.until ? `to ${entry.until}` : null].filter(Boolean).join(' · ');
  const node = h('article', { class: 'qa' }, h('div', { class: 'q' }, entry.question), scope ? h('div', { class: 'scope-line' }, scope) : null);
  if (entry.status === 'waiting') {
    node.append(thinkingNode(entry));
  } else if (entry.status === 'error') {
    node.append(h('div', { class: 'answer' }, errorState(new Error(entry.error))));
  } else {
    node.append(h('div', { class: 'answer' }, prose(entry.answer)),
      h('div', { class: 'trust', title: 'Your records were read by a model running on this computer. Nothing was sent anywhere else.' }, icon('lock'),
        h('span', null, `Read ${plural(entry.records, 'record')}`), h('span', { class: 'sep' }, '·'), h('span', null, 'on this machine'),
        h('span', { class: 'sep' }, '·'), h('span', null, fmtDuration(entry.seconds))));
  }
  return node;
}

async function submitQuestion(values) {
  const entry = { ...values, status: 'waiting', started: Date.now(), abort: new AbortController() };
  ask.log.unshift(entry);
  if (ask.redraw) ask.redraw();
  try {
    const d = await request('api/ask', {
      method: 'POST', signal: entry.abort.signal,
      headers: { 'Content-Type': 'application/json', Accept: 'application/json', 'X-Requested-With': 'factory-dashboard' },
      body: JSON.stringify({ question: values.question, who: values.who, since: values.since, until: values.until }),
    });
    Object.assign(entry, { status: 'done', answer: d.answer, records: d.records_used, seconds: d.seconds });
  } catch (error) {
    Object.assign(entry, { status: 'error', error: error.name === 'AbortError' ? 'Cancelled. The local model may still finish the work it had started.' : error.message });
  }
  if (ask.redraw) ask.redraw();
}

async function askView(ctx) {
  setTitle('Ask');
  const p = ctx.params;
  const status = h('div', { class: 'model-status' }, h('span', { class: 'dot' }), 'Checking the local model…');
  const log = h('div', { 'aria-live': 'polite' });
  const button = h('button', { class: 'primary', type: 'submit' }, 'Ask');
  const question = h('textarea', { name: 'question', required: true, maxlength: '4000', rows: '2', 'aria-label': 'Your question', 'data-slash': true,
    placeholder: 'When did I set up the new printer, and for whom?' });
  const form = h('form', { class: 'console', onsubmit: (event) => {
    event.preventDefault();
    const v = formValues(form);
    if (!v.question || button.disabled) return;
    submitQuestion(v);
    question.value = '';
  } },
  h('div', { class: 'prompt' }, h('span', { class: 'chev', 'aria-hidden': 'true' }, '›'), question),
  h('div', { class: 'scope' }, whoField(p.who, 'About (optional)'), dateField('From', 'since', p.since), dateField('To', 'until', p.until),
    h('span', { class: 'hint' }, h('kbd', null, 'Enter'), 'ask', h('kbd', null, 'Shift'), h('kbd', null, 'Enter'), 'new line'), button));
  question.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); form.requestSubmit(); }
  });
  const redraw = () => {
    log.replaceChildren(...ask.log.map(askEntryNode));
    button.disabled = ask.log.some((e) => e.status === 'waiting');
  };
  ask.redraw = redraw;
  const ticker = setInterval(() => { for (const node of log.querySelectorAll('[data-thinking]')) node.paint(); }, 500);
  ctx.onDispose(() => { clearInterval(ticker); if (ask.redraw === redraw) ask.redraw = null; });
  ctx.root.append(
    h('div', { class: 'head' }, h('h1', null, 'Ask'),
      h('div', { class: 'sub' }, 'Put a question to the language model running on this machine. It reads your records here and nothing leaves.')),
    form, status, log);
  redraw();
  queueMicrotask(() => question.focus());
  try {
    const d = await api('ask/status');
    if (!ctx.alive()) return;
    status.replaceChildren(h('span', { class: `dot ${d.available ? 'ok' : 'bad'}` }),
      d.available ? `local model ready${d.models && d.models.length ? `: ${d.models.join(', ')}` : ''}`
        : h('span', { title: d.error || '' }, 'No local model is answering yet. Ask needs an OpenAI-compatible server on this machine (for example ',
          h('code', null, 'scripts/local-ai.sh up'), '). Everything else in Atlas works without one.'));
  } catch (error) {
    if (ctx.alive()) status.replaceChildren(h('span', { class: 'dot bad' }), error.message);
  }
}

// ----------------------------------------------------------------- palette --

const palette = document.getElementById('palette');
const paletteInput = document.getElementById('palette-q');
const paletteList = document.getElementById('palette-list');
const PALETTE_VIEWS = [
  ['Home', 'grid', 'overview'], ['People', 'people', 'people'], ['Search messages', 'search', 'search'],
  ['Messages', 'chat', 'conversations'], ['Calls', 'phone', 'calls'], ['Voicemail', 'voicemail', 'voicemails'],
  ['Photos', 'photo', 'photos'], ['Journeys', 'pin', 'journeys'], ['Memories', 'photo', 'memories'], ['Storylines', 'grid', 'cases'], ['Settings', 'terminal', 'settings'], ['Ask the local model', 'terminal', 'ask'],
];
const pal = { items: [], active: 0, seq: 0, people: [] };

function paletteItems(q) {
  const text = q.trim(), lower = text.toLowerCase();
  const groups = [];
  if (pal.people.length) {
    groups.push(['People', pal.people.map((p) => ({ icon: 'user', label: p.name, hint: p.last_at ? `last ${fmtDate(p.last_at)}` : '', to: href('person', p.id) }))]);
  }
  const views = PALETTE_VIEWS.filter(([label]) => !lower || label.toLowerCase().includes(lower))
    .map(([label, ic, name]) => ({ icon: ic, label, hint: 'view', to: href(name) }));
  if (views.length) groups.push(['Go to', views]);
  if (text) {
    const actions = [{ icon: 'search', label: `Search messages for “${text}”`, hint: 'search', to: href('search', '', { q: text }) },
      { icon: 'terminal', label: `Ask the local model about “${text}”`, hint: 'ask', to: href('ask', '', { who: text }) }];
    if (/^\d{4}-\d{2}-\d{2}$/.test(text)) actions.unshift({ icon: 'calendar', label: `Open ${fmtDay(text)}`, hint: 'day', to: href('day', text) });
    groups.push(['Actions', actions]);
  }
  return groups;
}

function paletteRender() {
  const groups = paletteItems(paletteInput.value);
  pal.items = groups.flatMap(([, items]) => items);
  pal.active = Math.max(0, Math.min(pal.active, pal.items.length - 1));
  let n = 0;
  paletteList.replaceChildren(...groups.flatMap(([title, items]) => [h('div', { class: 'palette-group' }, title),
    ...items.map((item) => {
      const index = n; n += 1;
      return h('div', { class: 'palette-item', role: 'option', id: `palette-item-${index}`, 'aria-selected': index === pal.active ? 'true' : 'false',
        onclick: () => paletteGo(index), onpointermove: () => { if (pal.active !== index) { pal.active = index; paletteMark(); } } },
      icon(item.icon), h('span', { class: 'label' }, item.label), h('span', { class: 'hint' }, item.hint));
    })]));
  paletteInput.setAttribute('aria-activedescendant', pal.items.length ? `palette-item-${pal.active}` : '');
}

function paletteMark() {
  paletteList.querySelectorAll('.palette-item').forEach((el, i) => el.setAttribute('aria-selected', i === pal.active ? 'true' : 'false'));
  paletteInput.setAttribute('aria-activedescendant', `palette-item-${pal.active}`);
  const el = document.getElementById(`palette-item-${pal.active}`);
  if (el) el.scrollIntoView({ block: 'nearest' });
}

function paletteGo(index) {
  const item = pal.items[index];
  if (!item) return;
  palette.close();
  location.hash = item.to;
}

function openPalette() {
  if (palette.open) return;
  if (lightbox.open) lightbox.close();
  paletteInput.value = ''; pal.people = []; pal.active = 0;
  paletteRender();
  palette.showModal();
  paletteInput.focus();
}

const palettePeople = debounce(async () => {
  const q = paletteInput.value.trim();
  pal.seq += 1;
  const mine = pal.seq;
  if (q.length < 2) { pal.people = []; paletteRender(); return; }
  try {
    const found = await api('people', { q, limit: 6, sort: 'messages' });
    if (mine !== pal.seq) return;
    pal.people = found.items; pal.active = 0;
    paletteRender();
  } catch { /* the palette still offers views and search */ }
}, 160);

paletteInput.addEventListener('input', () => { pal.active = 0; paletteRender(); palettePeople(); });
paletteInput.addEventListener('keydown', (event) => {
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault();
    if (pal.items.length) { pal.active = (pal.active + (event.key === 'ArrowDown' ? 1 : -1) + pal.items.length) % pal.items.length; paletteMark(); }
  } else if (event.key === 'Enter') { event.preventDefault(); paletteGo(pal.active); }
});
palette.addEventListener('click', (event) => { if (event.target === palette) palette.close(); });
document.getElementById('palette-open').addEventListener('click', openPalette);

document.addEventListener('keydown', (event) => {
  if ((event.ctrlKey || event.metaKey) && !event.altKey && event.key.toLowerCase() === 'k') { event.preventDefault(); openPalette(); return; }
  const target = event.target;
  const typing = target instanceof HTMLElement && (target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName));
  if (event.key === '/' && !typing && !event.ctrlKey && !event.metaKey && !event.altKey && !palette.open && !lightbox.open) {
    event.preventDefault();
    const box = main.querySelector('[data-slash]');
    if (box) { box.focus(); if (box.select) box.select(); } else location.hash = href('search');
  }
});

// ------------------------------------------------------------- page chrome --

const isMac = /Mac|iPhone|iPad/.test(navigator.platform || '');
for (const el of document.querySelectorAll('#mod-key, kbd.mod')) el.textContent = isMac ? '⌘' : 'Ctrl';

document.getElementById('theme-toggle').addEventListener('click', () => {
  const root = document.documentElement;
  const current = root.dataset.theme || (window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark');
  const next = current === 'dark' ? 'light' : 'dark';
  root.dataset.theme = next;
  try { localStorage.setItem('factory-theme', next); } catch { /* storage blocked: the choice lasts until reload */ }
  document.dispatchEvent(new CustomEvent('factory-theme'));
});

function paintPrivacy(meta) {
  const host = location.hostname;
  const local = meta.loopback && (host === 'localhost' || host.endsWith('.localhost') || host === '[::1]' || /^127\./.test(host));
  if (local) return;
  document.getElementById('privacy').classList.add('exposed');
  document.getElementById('privacy-label').textContent = 'On your network';
  document.getElementById('privacy-tip').textContent = `This dashboard is being reached at ${host}, not only from this computer. Anyone who can open that address can read everything here. The page itself still loads nothing from, and sends nothing to, any other host.`;
}

// ------------------------------------------------------------------ router --

// What the views that live in their own modules (cases.js, replay.js) are handed.
const post = (path, body) => request(`api/${path}`, { method: 'POST', body: JSON.stringify(body),
  headers: { 'Content-Type': 'application/json', Accept: 'application/json', 'X-Requested-With': 'factory-dashboard' } });
const kit = { api, post, href, load, setTitle, personLink, thumb: thumbUrl, openPhotos: openGallery };

const VIEWS = {
  cases: (ctx) => casesView(ctx, kit), case: (ctx) => caseView(ctx, kit), story: (ctx) => storyView(ctx, kit),
  build: (ctx) => buildView(ctx, kit), reading: (ctx) => readingView(ctx, kit),
  journeys: journeysView, journey: journeyView, memories: memoriesView, settings: settingsView,
  overview: overviewView, day: dayView, people: peopleView, person: personView, search: searchView,
  conversations: conversationsView, conversation: conversationView, calls: callsView,
  voicemails: voicemailsView, photos: photosView, map: mapView, ask: askView,
};

async function render() {
  const route = parseHash();
  app.seq += 1;
  const mine = app.seq;
  for (const dispose of app.disposers.splice(0)) { try { dispose(); } catch { /* keep going */ } }
  if (app.playing) { app.playing.pause(); app.playing = null; }
  if (lightbox.open) lightbox.close();
  for (const link of document.querySelectorAll('#nav a')) {
    if (link.dataset.view.split(' ').includes(route.name)) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  showCurrentTab();
  main.replaceChildren();
  window.scrollTo(0, 0);
  const view = VIEWS[route.name];
  if (!view) {
    setTitle('Not found');
    main.append(emptyState('There is no such page', h('a', { href: href('overview') }, 'Go to the overview'), 'grid'));
    return;
  }
  const ctx = { root: main, arg: route.arg, params: route.params, alive: () => app.seq === mine,
    onDispose: (fn) => { if (app.seq === mine) app.disposers.push(fn); else fn(); } };
  try {
    await view(ctx);
  } catch (error) {
    if (ctx.alive()) main.append(errorState(error, render));
  }
}

// On a phone the views are one row of tabs that scrolls sideways: keep the current one in sight,
// and fade whichever edge has more tabs beyond it.
const navRow = document.getElementById('nav');
function markNavEdges() {
  // Full-screen views (the story builder, a storyline) end above the phone's tab bar, however tall it is.
  const rail = navRow.closest('.rail');
  document.documentElement.style.setProperty('--tabbar', rail && getComputedStyle(rail).position === 'fixed' ? `${rail.offsetHeight}px` : '0px');
  const more = navRow.scrollWidth - navRow.clientWidth;
  navRow.classList.toggle('more-right', more > 2 && navRow.scrollLeft < more - 2);
  navRow.classList.toggle('more-left', more > 2 && navRow.scrollLeft > 2);
}
function showCurrentTab() {
  const link = navRow.querySelector('a[aria-current="page"]');
  if (link && navRow.scrollWidth > navRow.clientWidth) {
    const a = link.getBoundingClientRect(), n = navRow.getBoundingClientRect();
    if (a.left < n.left || a.right > n.right) navRow.scrollBy({ left: a.left - n.left - (n.width - a.width) / 2, behavior: 'smooth' });
  }
  markNavEdges();
}
navRow.addEventListener('scroll', markNavEdges, { passive: true });
window.addEventListener('resize', markNavEdges);

window.addEventListener('hashchange', render);
const markScrolled = () => document.documentElement.classList.toggle('scrolled', window.scrollY > 8);
window.addEventListener('scroll', markScrolled, { passive: true });
markScrolled();

api('settings').then((d) => configureMap(d.map)).catch(() => {});
api('meta').then((meta) => {
  app.meta = meta;
  document.getElementById('foot-zone').textContent = `times in ${meta.timezone}`;
  paintPrivacy(meta);
}).catch(() => {});

render();
