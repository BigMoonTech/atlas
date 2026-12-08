// The Earth, and a life drawn on it.
//
// Three scenes share one way of building the planet:
//   lifeGlobe      everywhere you have been, as lights on a slowly turning night Earth
//   journeyScene   a day or a trip replayed in 3D: the route, the stops, the photos, who you spoke to
//   memoryPalace   every located photo standing where it was taken
//
// Your records are fetched only from this machine. The planet itself (satellite
// imagery, terrain, night lights, place labels) is public data: the browser asks
// the map hosts for tiles of the area in view, and sends them nothing of yours.

import * as ml from './maplibre-gl.js';
import { h, fmtNum, fmtDuration } from './ui.js';

ml.setWorkerUrl(new URL('./maplibre-gl-worker.js', import.meta.url).href);

const SAT = 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}';
const LABELS = 'https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}';
const NIGHT = 'https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/VIIRS_Black_Marble/default/2016-01-01/GoogleMapsCompatible_Level8/{z}/{y}/{x}.png';
const TERRAIN = 'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png';
const BUILDINGS = 'https://tiles.openfreemap.org/planet';
const MAPBOX_SAT = 'https://api.mapbox.com/v4/mapbox.satellite/{z}/{x}/{y}@2x.jpg90?access_token=';
const CREDIT = 'Imagery © Esri, Maxar, Earthstar Geographics · Night lights NASA · Terrain Mapzen/AWS · Buildings © OpenStreetMap';
const CREDIT_MAPBOX = 'Imagery © Mapbox © Maxar · Night lights NASA · Terrain Mapzen/AWS · Buildings © OpenStreetMap';

// What the owner chose on the Settings page. A saved Mapbox public token switches the imagery to Mapbox's.
const chosen = { mapbox: '' };
export function configureMap(map) { chosen.mapbox = (map && map.mapbox_token) || ''; }

const GOLD = '#ffd89a', DIM = 'rgba(255, 216, 154, 0.32)', CLEAR = 'rgba(255, 216, 154, 0)';
const reduced = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const lerp = (a, b, f) => a + (b - a) * f;
const pad2 = (n) => String(Math.floor(n)).padStart(2, '0');
const clock = (t) => `${pad2(((t % 86400) + 86400) % 86400 / 3600)}:${pad2((((t % 86400) + 86400) % 86400 % 3600) / 60)}`;

function km(a, b) {
  const r = Math.PI / 180, dLat = (b[1] - a[1]) * r, dLon = (b[0] - a[0]) * r;
  const s = Math.sin(dLat / 2) ** 2 + Math.cos(a[1] * r) * Math.cos(b[1] * r) * Math.sin(dLon / 2) ** 2;
  return 12742 * Math.asin(Math.sqrt(s));
}
function bearing(a, b) {
  const r = Math.PI / 180, y = Math.sin((b[0] - a[0]) * r) * Math.cos(b[1] * r);
  const x = Math.cos(a[1] * r) * Math.sin(b[1] * r) - Math.sin(a[1] * r) * Math.cos(b[1] * r) * Math.cos((b[0] - a[0]) * r);
  return (Math.atan2(y, x) / r + 360) % 360;
}

/** A planet. `night` shows city lights from orbit and gives way to daylight imagery as you descend. */
function planet(container, { night = true, terrain = true, interactive = true, center = [-98, 39], zoom = 1.4 } = {}) {
  const map = new ml.Map({
    container, center, zoom, pitch: 0, bearing: 0, interactive, attributionControl: false,
    maxPitch: 80, renderWorldCopies: false, fadeDuration: 250,
    style: {
      version: 8,
      projection: { type: 'globe' },
      sky: { 'atmosphere-blend': ['interpolate', ['linear'], ['zoom'], 0, 1, 5, 1, 8, 0.2, 11, 0],
        'sky-color': '#0b1a33', 'horizon-color': '#6f8fc4', 'fog-color': '#0a1020', 'sky-horizon-blend': 0.6,
        'horizon-fog-blend': 0.6, 'fog-ground-blend': 0.2 },
      sources: {
        sat: chosen.mapbox ? { type: 'raster', tiles: [MAPBOX_SAT + encodeURIComponent(chosen.mapbox)], tileSize: 512, maxzoom: 20 }
          : { type: 'raster', tiles: [SAT], tileSize: 256, maxzoom: 18 },
        osm: { type: 'vector', url: BUILDINGS },
        night: { type: 'raster', tiles: [NIGHT], tileSize: 256, maxzoom: 8 },
        labels: { type: 'raster', tiles: [LABELS], tileSize: 256, maxzoom: 13 },
        dem: { type: 'raster-dem', tiles: [TERRAIN], tileSize: 256, encoding: 'terrarium', maxzoom: 13 },
      },
      layers: [
        { id: 'void', type: 'background', paint: { 'background-color': '#01030a' } },
        { id: 'sat', type: 'raster', source: 'sat', paint: { 'raster-saturation': -0.12, 'raster-contrast': 0.08, 'raster-fade-duration': 300,
          'raster-brightness-max': ['interpolate', ['linear'], ['zoom'], 0, 0.82, 6, 0.95] } },
        { id: 'night', type: 'raster', source: 'night', paint: { 'raster-fade-duration': 300,
          'raster-opacity': night ? ['interpolate', ['linear'], ['zoom'], 0, 1, 3.6, 1, 5.6, 0] : 0 } },
        { id: 'labels', type: 'raster', source: 'labels', layout: { visibility: 'none' }, paint: { 'raster-opacity': 0.85 } },
        // Building shapes, raised to their real heights when you are close enough to see them.
        { id: 'buildings', type: 'fill-extrusion', source: 'osm', 'source-layer': 'building', minzoom: 13.5, layout: { visibility: 'none' },
          paint: { 'fill-extrusion-color': ['interpolate', ['linear'], ['coalesce', ['get', 'render_height'], 6], 0, '#cfc8ba', 60, '#e9e4da', 200, '#ffffff'],
            'fill-extrusion-height': ['coalesce', ['get', 'render_height'], 6], 'fill-extrusion-base': ['coalesce', ['get', 'render_min_height'], 0],
            'fill-extrusion-opacity': ['interpolate', ['linear'], ['zoom'], 13.5, 0, 14.5, 0.86] } },
      ],
    },
  });
  map.on('style.load', () => { if (terrain) { try { map.setTerrain({ source: 'dem', exaggeration: 1.35 }); } catch { /* flat is fine */ } } });
  if (chosen.mapbox) {            // a token that is refused must not leave a black planet: fall back to the keyless imagery
    let failed = false;
    map.on('error', (event) => {
      if (failed || event.sourceId !== 'sat') return;
      failed = true;
      try { map.getSource('sat').setTiles([SAT]); } catch { /* the map is gone */ }
      container.dispatchEvent(new CustomEvent('imagery-fallback', { bubbles: true }));
    });
  }
  // The container often gets its size after the map is made (it is attached to the page a moment later).
  const watch = new ResizeObserver(() => { try { map.resize(); } catch { /* removed */ } });
  watch.observe(container);
  map.once('remove', () => watch.disconnect());
  return map;
}

function stage(extraClass) {
  const mapBox = h('div', { class: 'earth-map' });
  const credit = h('div', { class: 'earth-credit' }, chosen.mapbox ? CREDIT_MAPBOX : CREDIT);
  const node = h('div', { class: `earth ${extraClass || ''}` }, mapBox, credit);
  node.addEventListener('imagery-fallback', () => { credit.textContent = `${CREDIT} · Mapbox refused the saved token; check it in Settings`; });
  return { node, mapBox };
}

function toggle(label, on, onChange, title) {
  const button = h('button', { type: 'button', class: 'earth-toggle', 'aria-pressed': String(on), title: title || label }, label);
  button.addEventListener('click', () => { const next = button.getAttribute('aria-pressed') !== 'true'; button.setAttribute('aria-pressed', String(next)); onChange(next); });
  return button;
}

// ---------------------------------------------------------------- life globe --

/** Everywhere on record, as lights. `data.places` = [{lat, lon, days, name, first, last}]. */
export function lifeGlobe(data, { onPlace } = {}) {
  const { node, mapBox } = stage('earth-life');
  const readout = h('div', { class: 'earth-readout' });
  node.append(readout);
  const places = data.places || [];
  const top = places[0];
  let map = null, frame = 0, held = false, last = 0, disposed = false;

  const start = () => {
    if (disposed || map) return;
    // A phone is too narrow for the close-up: show the whole Earth behind the words instead.
    map = planet(mapBox, { night: true, terrain: false, center: [top ? top.lon : -98, top ? clamp(top.lat, -50, 55) : 30], zoom: window.innerWidth < 760 ? 1.05 : 2.05 });
    // The planet sits to the right, large, leaving the dark for the words.
    const place = () => { const wide = mapBox.clientWidth; map.setPadding({ left: wide > 900 ? wide * 0.42 : 0, top: 0, right: 0, bottom: wide > 900 ? 40 : 220 }); };
    map.on('resize', place);
    map.on('load', () => {
      place();
      const most = Math.max(1, ...places.map((p) => p.days));
      map.addSource('life', { type: 'geojson', data: { type: 'FeatureCollection', features: places.map((p) => ({
        type: 'Feature', geometry: { type: 'Point', coordinates: [p.lon, p.lat] },
        properties: { w: Math.sqrt(p.days / most), days: p.days, name: p.name || '', first: p.first, last: p.last } })) } });
      map.addLayer({ id: 'life-glow', type: 'circle', source: 'life', paint: {
        'circle-radius': ['interpolate', ['linear'], ['zoom'], 0, ['+', 3, ['*', 10, ['get', 'w']]], 6, ['+', 8, ['*', 26, ['get', 'w']]]],
        'circle-color': GOLD, 'circle-blur': 1, 'circle-opacity': ['+', 0.22, ['*', 0.5, ['get', 'w']]] } });
      map.addLayer({ id: 'life-core', type: 'circle', source: 'life', paint: {
        'circle-radius': ['interpolate', ['linear'], ['zoom'], 0, ['+', 0.9, ['*', 1.8, ['get', 'w']]], 6, ['+', 2, ['*', 4, ['get', 'w']]]],
        'circle-color': '#fff6e0', 'circle-opacity': 0.95 } });
      map.on('mousemove', 'life-core', (e) => {
        const p = e.features[0].properties;
        map.getCanvas().style.cursor = 'pointer';
        readout.textContent = `${p.name || 'Somewhere'} · ${fmtNum(p.days)} day${Number(p.days) === 1 ? '' : 's'} · ${p.first === p.last ? p.first : `${p.first}–${p.last}`}`;
      });
      map.on('mouseleave', 'life-core', () => { map.getCanvas().style.cursor = ''; readout.textContent = ''; });
      map.on('click', 'life-glow', (e) => {
        const f = e.features[0];
        map.flyTo({ center: f.geometry.coordinates, zoom: Math.max(map.getZoom(), 6.5), pitch: 35, duration: 2600, essential: true });
        if (onPlace) onPlace(f.properties);
      });
    });
    // The globe is the top of a page that scrolls: the wheel scrolls the page until the globe is clicked,
    // and goes back to scrolling once the pointer leaves it.
    map.scrollZoom.disable();
    map.getCanvas().addEventListener('pointerdown', () => map.scrollZoom.enable());
    mapBox.addEventListener('pointerleave', () => map.scrollZoom.disable());
    for (const name of ['mousedown', 'touchstart']) map.on(name, () => { held = true; });
    const spin = (now) => {
      if (disposed) return;
      frame = requestAnimationFrame(spin);
      const dt = Math.min(0.1, (now - last) / 1000 || 0);
      last = now;
      if (held || reduced() || !map.loaded() || map.getZoom() > 3) return;
      const c = map.getCenter();
      map.jumpTo({ center: [c.lng + dt * 2.2, c.lat] });
    };
    frame = requestAnimationFrame(spin);
  };
  queueMicrotask(start);
  return { node, destroy() { disposed = true; cancelAnimationFrame(frame); if (map) map.remove(); } };
}

// ------------------------------------------------------------ journey scene --

/**
 * A day or a trip, replayed. `doc` is the span document from api/span:
 * { days[], points[[t, lat, lon, kind]], stops[], moves[], events[], photos[], home, bounds }.
 * kit: { href, personLink, thumb(path, size), openPhotos(items, index) }.
 */
export function journeyScene(doc, kit) {
  const pts = (doc.points || []).filter((p) => Number.isFinite(p[1]) && Number.isFinite(p[2]));
  const stops = doc.stops || [], photos = (doc.photos || []).filter((p) => p.path), events = doc.events || [];
  let line = pts.map((p) => [p[2], p[1]]), times = pts.map((p) => p[0]);
  if (line.length < 2 && stops.length) {            // nothing recorded between the stops: join them, in order
    line = []; times = [];
    for (const s of stops) { line.push([s.lon, s.lat], [s.lon, s.lat]); times.push(s.from, s.to); }
  }
  if (line.length < 2 && photos.length > 1) { line = photos.map((p) => [p.lon, p.lat]); times = photos.map((p) => p.t); }
  if (line.length < 2 && !photos.length) return null;
  const cum = [0];
  for (let i = 1; i < line.length; i += 1) cum.push(cum[i - 1] + km(line[i - 1], line[i]));
  const total = cum[cum.length - 1] || 0;
  const marks = [...times, ...events.map((e) => e.t), ...photos.map((p) => p.t)];
  const t0 = Math.min(...marks), t1 = Math.max(...marks, t0 + 60);
  const away = stops.filter((s) => !s.home);

  const { node, mapBox } = stage('earth-journey');
  const when = h('div', { class: 'hud-when' }), where = h('div', { class: 'hud-where' }), sofar = h('div', { class: 'hud-sofar' });
  const hud = h('div', { class: 'earth-hud' }, h('div', { class: 'hud-block' }, when, where), h('div', { class: 'hud-block right' }, sofar));
  const toasts = h('div', { class: 'earth-toasts', 'aria-live': 'off' });
  const playBtn = h('button', { type: 'button', class: 'earth-play', 'aria-label': 'Play' }, '▶');
  const scrub = h('input', { type: 'range', min: '0', max: '1000', value: '0', step: '1', class: 'earth-scrub', 'aria-label': 'Time' });
  const speed = h('select', { class: 'earth-speed', 'aria-label': 'Speed' }, [['0.5', 'Slow'], ['1', 'Normal'], ['2.5', 'Fast']].map(([v, l]) => h('option', { value: v, selected: v === '1' }, l)));
  const views = h('div', { class: 'earth-views' });
  const bar = h('div', { class: 'earth-bar' }, playBtn, scrub, speed);
  const options = h('div', { class: 'earth-options' });
  node.append(hud, toasts, views, options, bar);

  let map = null, frame = 0, disposed = false, playing = false, T = t0, lastNow = 0, mode = 'overview', look = 0, fired = 0, ready = false;
  const made = [];           // markers to remove
  const photoEls = [];
  const order = [...events].sort((a, b) => a.t - b.t);
  const stayed = stops.reduce((sum, st) => sum + Math.max(0, Math.min(st.to, t1) - Math.max(st.from, t0)), 0);
  const baseRate = Math.max(30, (t1 - t0 - stayed) / 75);   // the time spent moving plays in about 75 seconds

  function at(t) {             // position, heading and distance so far at time t
    if (t <= times[0]) return { c: line[0], dist: 0, i: 0, head: line.length > 1 ? bearing(line[0], line[1]) : 0 };
    let lo = 0, hi = times.length - 1;
    while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (times[mid] <= t) lo = mid; else hi = mid; }
    if (t >= times[hi]) return { c: line[hi], dist: total, i: hi, head: bearing(line[Math.max(0, hi - 1)], line[hi]) };
    const f = (t - times[lo]) / Math.max(1e-6, times[hi] - times[lo]);
    return { c: [lerp(line[lo][0], line[hi][0], f), lerp(line[lo][1], line[hi][1], f)], dist: lerp(cum[lo], cum[hi], f), i: lo,
      head: cum[hi] - cum[lo] > 0.02 ? bearing(line[lo], line[hi]) : null };
  }
  const stopAt = (t) => stops.find((s) => t >= s.from && t <= s.to);
  function gradient(p) {
    const e = 1e-4; p = clamp(p, 2 * e, 1 - 2 * e);
    return ['interpolate', ['linear'], ['line-progress'], 0, DIM, Math.max(e, p - 0.06), DIM, p, '#fffaf0', p + e, CLEAR, 1, CLEAR];
  }
  function dayLabel(t) {
    const day = doc.days[clamp(Math.floor(t / 86400), 0, doc.days.length - 1)];
    return new Date(`${day}T12:00:00`).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' });
  }
  function toast(e) {
    const icon = { message: '✉', call: '☎', voicemail: '◉', photo: '◈' }[e.type] || '•';
    const dir = e.type === 'message' ? (e.direction === 'out' ? 'to' : 'from') : e.direction === 'out' ? 'to' : e.direction === 'missed' ? 'missed, from' : 'with';
    const card = h('div', { class: `earth-toast ${e.type}` }, h('span', { class: 'ic-glyph' }, icon),
      h('span', null, e.type === 'photo' ? `${e.n > 1 ? `${e.n} photos` : 'Photo'} taken` : `${e.type[0].toUpperCase()}${e.type.slice(1)} ${dir} `,
        e.type === 'photo' ? null : h('b', null, e.who || 'someone'), e.n > 1 && e.type !== 'photo' ? ` ×${e.n}` : null),
      h('time', null, clock(e.t)));
    toasts.prepend(card);
    while (toasts.children.length > 4) toasts.lastChild.remove();
    setTimeout(() => card.classList.add('gone'), 5200);
    setTimeout(() => card.remove(), 6200);
  }
  function paint() {
    if (!ready) return;
    const now = at(T), stop = stopAt(T);
    if (total > 0 && map.getLayer('route-line')) {
      const g = gradient(now.dist / total);
      map.setPaintProperty('route-line', 'line-gradient', g);
      map.setPaintProperty('route-glow', 'line-gradient', g);
    }
    nowMarker.setLngLat(now.c);
    when.replaceChildren(h('span', { class: 'hud-date' }, dayLabel(T)), h('span', { class: 'hud-clock' }, clock(T)));
    where.textContent = stop ? (stop.home ? 'At home' : `${stop.place || 'Stopped'} · ${fmtDuration(stop.to - stop.from)}`) : now.head == null ? 'Still' : 'On the move';
    sofar.replaceChildren(h('b', null, `${now.dist.toFixed(now.dist < 100 ? 1 : 0)} km`), h('span', null, ` of ${total.toFixed(0)} km`));
    scrub.value = String(Math.round(((T - t0) / (t1 - t0)) * 1000));
    for (const [el, t] of photoEls) el.classList.toggle('seen', T >= t);
    if (mode === 'follow' || mode === 'orbit') {
      const head = mode === 'orbit' ? (look = (look + 0.25) % 360) : (now.head == null ? map.getBearing() : now.head);
      const b = map.getBearing(), delta = ((head - b + 540) % 360) - 180;
      map.jumpTo({ center: [lerp(map.getCenter().lng, now.c[0], 0.12), lerp(map.getCenter().lat, now.c[1], 0.12)],
        bearing: b + delta * (mode === 'orbit' ? 1 : 0.035), pitch: lerp(map.getPitch(), 62, 0.05), zoom: lerp(map.getZoom(), stop ? 14.2 : 12.4, 0.03) });
    }
  }
  function tick(nowMs) {
    if (disposed) return;
    frame = requestAnimationFrame(tick);
    const dt = Math.min(0.1, (nowMs - lastNow) / 1000 || 0);
    lastNow = nowMs;
    if (!playing) { if (mode === 'orbit') paint(); return; }
    const stop = stopAt(T), mult = Number(speed.value) || 1;
    // A long stay passes in a couple of seconds; movement plays at the pace that fits the span in about a minute.
    const rate = stop ? Math.max(baseRate, (stop.to - stop.from) / 2.2) : baseRate;
    T = Math.min(t1, T + dt * rate * mult);
    while (fired < order.length && order[fired].t <= T) { toast(order[fired]); fired += 1; }
    paint();
    if (T >= t1) setPlaying(false);
  }
  function setPlaying(on) {
    if (on && T >= t1) seek(t0);
    playing = on;
    playBtn.textContent = on ? '❚❚' : '▶';
    playBtn.setAttribute('aria-label', on ? 'Pause' : 'Play');
    if (on && mode === 'overview') setMode('follow');
  }
  function seek(t) { T = clamp(t, t0, t1); fired = order.findIndex((e) => e.t > T); if (fired < 0) fired = order.length; paint(); }
  function overview(duration) {
    const b = new ml.LngLatBounds();
    for (const c of line) b.extend(c);
    for (const p of photos) b.extend([p.lon, p.lat]);
    map.fitBounds(b, { padding: { top: 110, bottom: 130, left: 70, right: 70 }, pitch: 48, bearing: -12, duration, maxZoom: 14.5, essential: true });
  }
  function setMode(next) {
    mode = next;
    for (const b of views.children) b.setAttribute('aria-pressed', String(b.dataset.mode === mode));
    if (mode === 'overview' && ready) overview(1800);
    if (mode === 'orbit') look = map.getBearing();
  }

  const nowEl = h('div', { class: 'earth-now' }, h('i'), h('i'));
  const nowMarker = new ml.Marker({ element: nowEl });
  for (const [id, label] of [['overview', 'Overview'], ['follow', 'Follow'], ['orbit', 'Orbit']]) {
    views.append(h('button', { type: 'button', class: 'earth-toggle', dataset: { mode: id }, 'aria-pressed': String(id === mode), onclick: () => setMode(id) }, label));
  }
  playBtn.addEventListener('click', () => setPlaying(!playing));
  scrub.addEventListener('input', () => { seek(t0 + (Number(scrub.value) / 1000) * (t1 - t0)); });
  const onKey = (e) => {
    if (e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement) return;
    if (e.key === ' ' && node.contains(document.activeElement)) { e.preventDefault(); setPlaying(!playing); }
  };
  document.addEventListener('keydown', onKey);

  queueMicrotask(() => {
    if (disposed) return;
    const first = line[0];
    map = planet(mapBox, { night: true, center: [first[0], clamp(first[1], -60, 70)], zoom: 1.7 });
    options.append(
      toggle('Labels', false, (on) => map.setLayoutProperty('labels', 'visibility', on ? 'visible' : 'none'), 'Place names and borders'),
      toggle('Relief', true, (on) => map.setTerrain(on ? { source: 'dem', exaggeration: 1.35 } : null), '3D terrain'),
      toggle('Buildings', true, (on) => map.setLayoutProperty('buildings', 'visibility', on ? 'visible' : 'none'), 'Buildings raised to their real heights at your destinations'),
      photos.length ? toggle('Photos', true, (on) => node.classList.toggle('no-photos', !on), 'Photos standing where they were taken') : null);
    map.on('load', () => {
      map.setLayoutProperty('buildings', 'visibility', 'visible');
      map.addSource('route', { type: 'geojson', lineMetrics: true, data: { type: 'Feature', geometry: { type: 'LineString', coordinates: line } } });
      map.addLayer({ id: 'route-ghost', type: 'line', source: 'route', layout: { 'line-cap': 'round', 'line-join': 'round' },
        paint: { 'line-color': '#ffe9c4', 'line-opacity': 0.42, 'line-width': ['interpolate', ['linear'], ['zoom'], 3, 1.4, 14, 2.4] } });
      if (total > 0) {
        map.addLayer({ id: 'route-glow', type: 'line', source: 'route', layout: { 'line-cap': 'round', 'line-join': 'round' },
          paint: { 'line-width': ['interpolate', ['linear'], ['zoom'], 3, 6, 14, 16], 'line-blur': 10, 'line-opacity': 0.75, 'line-gradient': gradient(0) } });
        map.addLayer({ id: 'route-line', type: 'line', source: 'route', layout: { 'line-cap': 'round', 'line-join': 'round' },
          paint: { 'line-width': ['interpolate', ['linear'], ['zoom'], 3, 1.6, 14, 4], 'line-gradient': gradient(0) } });
      }
      const shown = [...away].sort((a, b) => (b.to - b.from) - (a.to - a.from)).slice(0, 24);
      const tags = [];   // longest stay first: it keeps its label when two would overlap
      for (const s of shown) {
        const tag = h('span', null, h('b', null, s.place || 'Stop'), h('em', null, `${clock(s.from)} · ${fmtDuration(s.to - s.from)}`));
        const el = h('div', { class: 'earth-stop' }, h('i'), tag);
        tags.push(tag);
        made.push(new ml.Marker({ element: el, anchor: 'left', offset: [-6, 0] }).setLngLat([s.lon, s.lat]).addTo(map));
      }
      // Stops close together on screen keep their dots; only the label of the longer stay is shown.
      const declutter = () => {
        const placed = [];
        for (const tag of tags) {
          tag.style.visibility = '';
          const r = tag.getBoundingClientRect();
          if (!r.width) continue;
          if (placed.some((q) => r.left < q.right + 4 && r.right + 4 > q.left && r.top < q.bottom + 2 && r.bottom + 2 > q.top)) tag.style.visibility = 'hidden';
          else placed.push(r);
        }
      };
      let tidy = 0;
      map.on('move', () => { if (!tidy) tidy = requestAnimationFrame(() => { tidy = 0; if (!disposed) declutter(); }); });
      declutter();
      if (doc.home) made.push(new ml.Marker({ element: h('div', { class: 'earth-home', title: 'Home' }, '⌂') }).setLngLat([doc.home.lon, doc.home.lat]).addTo(map));
      const step = Math.max(1, Math.ceil(photos.length / 140));
      const gallery = photos.map((p) => ({ path: p.path, kind: p.kind, caption: `${dayLabel(p.t)}, ${clock(p.t)}` }));
      photos.forEach((p, i) => {
        if (i % step) return;
        const el = h('button', { type: 'button', class: 'memory', title: `${dayLabel(p.t)}, ${clock(p.t)}`, onclick: () => kit.openPhotos(gallery, i) },
          h('img', { src: kit.thumb(p.path, 240), alt: '', loading: 'lazy' }), h('i'));
        photoEls.push([el, p.t]);
        made.push(new ml.Marker({ element: el, anchor: 'bottom' }).setLngLat([p.lon, p.lat]).addTo(map));
      });
      nowMarker.setLngLat(first).addTo(map);
      ready = true;
      paint();
      setTimeout(() => { if (!disposed) overview(reduced() ? 0 : 4200); }, 500);   // from orbit, down to the day
    });
    frame = requestAnimationFrame(tick);
  });

  return { node, play: () => setPlaying(true),
    destroy() { disposed = true; cancelAnimationFrame(frame); document.removeEventListener('keydown', onKey); for (const m of made) m.remove(); nowMarker.remove(); if (map) map.remove(); } };
}

// ------------------------------------------------------------ memory palace --

/**
 * Every located photo, standing where it was taken. kit: { api, thumb, openPhotos }.
 * `points` = [[lat, lon], …] from api/photos/points.
 */
export function memoryPalace(points, kit, filters = {}) {
  const { node, mapBox } = stage('earth-palace');
  const note = h('div', { class: 'earth-readout' }, 'Fly in. Photos rise where they were taken.');
  node.append(note);
  let map = null, disposed = false, seq = 0, made = [];
  const clear = () => { for (const m of made) m.remove(); made = []; };

  async function raise() {
    if (disposed) return;
    const mine = (seq += 1);
    if (map.getZoom() < 8.5) { clear(); note.textContent = 'Fly in. Photos rise where they were taken.'; return; }
    const b = map.getBounds();
    const bbox = [b.getSouth(), b.getWest(), b.getNorth(), b.getEast()].map((v, i) => clamp(v, i % 2 ? -180 : -90, i % 2 ? 180 : 90).toFixed(5)).join(',');
    let d;
    try { d = await kit.api('photos', { ...filters, bbox, gps: 1, limit: 70 }); } catch { return; }
    if (disposed || mine !== seq) return;
    clear();
    const items = d.items.filter((p) => p.path && p.latitude != null);
    const gallery = items.map((p) => ({ path: p.path, kind: p.kind, caption: p.at || '' }));
    items.forEach((p, i) => {
      const el = h('button', { type: 'button', class: 'memory seen', title: p.at || '', onclick: () => kit.openPhotos(gallery, i) },
        h('img', { src: kit.thumb(p.path, 240), alt: '', loading: 'lazy' }), h('i'));
      el.style.animationDelay = `${Math.min(900, i * 18)}ms`;
      made.push(new ml.Marker({ element: el, anchor: 'bottom' }).setLngLat([p.longitude, p.latitude]).addTo(map));
    });
    note.textContent = d.total > items.length ? `${fmtNum(items.length)} of ${fmtNum(d.total)} photos here. Fly closer for the rest.` : `${fmtNum(d.total)} photo${d.total === 1 ? '' : 's'} here`;
  }

  queueMicrotask(() => {
    if (disposed) return;
    const mid = points.length ? points[Math.floor(points.length / 2)] : [39, -98];
    map = planet(mapBox, { night: true, center: [mid[1], clamp(mid[0], -55, 65)], zoom: 1.8 });
    node.append(h('div', { class: 'earth-options' },
      toggle('Labels', false, (on) => map.setLayoutProperty('labels', 'visibility', on ? 'visible' : 'none'), 'Place names and borders'),
      toggle('Buildings', true, (on) => map.setLayoutProperty('buildings', 'visibility', on ? 'visible' : 'none'), 'Buildings raised to their real heights')));
    map.on('load', () => {
      map.setLayoutProperty('buildings', 'visibility', 'visible');
      map.addSource('memories', { type: 'geojson', cluster: true, clusterRadius: 46, clusterMaxZoom: 11,
        data: { type: 'FeatureCollection', features: points.map((p) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [p[1], p[0]] }, properties: {} })) } });
      const size = ['interpolate', ['linear'], ['coalesce', ['get', 'point_count'], 1], 1, 4, 50, 12, 1000, 26, 20000, 44];
      map.addLayer({ id: 'mem-glow', type: 'circle', source: 'memories', paint: { 'circle-radius': ['*', 2.1, size], 'circle-color': GOLD, 'circle-blur': 1, 'circle-opacity': 0.4 } });
      map.addLayer({ id: 'mem-core', type: 'circle', source: 'memories', paint: { 'circle-radius': ['*', 0.42, size], 'circle-color': '#fff6e0', 'circle-opacity': 0.92 } });
      map.on('click', 'mem-glow', (e) => map.flyTo({ center: e.features[0].geometry.coordinates, zoom: Math.min(15.5, map.getZoom() + 3), pitch: 50, duration: 2200, essential: true }));
      map.on('mouseenter', 'mem-glow', () => { map.getCanvas().style.cursor = 'pointer'; });
      map.on('mouseleave', 'mem-glow', () => { map.getCanvas().style.cursor = ''; });
      map.on('moveend', raise);
    });
  });
  return { node, destroy() { disposed = true; clear(); if (map) map.remove(); } };
}
