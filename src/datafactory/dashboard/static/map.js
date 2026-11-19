// A map of photo locations drawn entirely in the browser.
//
// There is no basemap: coordinates are projected (Web Mercator) onto a canvas
// with a faint latitude/longitude grid and a scale bar for orientation. No tile
// server, geocoder or any other host ever sees a coordinate.

import { onTheme } from './ui.js';

const CELL = 56;            // clustering grid, in screen pixels
const MAX_SCALE = 256 * 2 ** 21;
const STEPS = [90, 45, 30, 15, 10, 5, 2, 1, 0.5, 0.25, 0.1, 0.05, 0.02, 0.01, 0.005, 0.002, 0.001, 0.0005];
const EARTH = 40075016.686; // metres round the equator

const lonToX = (lon) => (lon + 180) / 360;
const latToY = (lat) => {
  const clamped = Math.max(-85.05, Math.min(85.05, lat));
  return 0.5 - Math.log(Math.tan(Math.PI / 4 + (clamped * Math.PI) / 360)) / (2 * Math.PI);
};
const xToLon = (x) => x * 360 - 180;
const yToLat = (y) => (Math.atan(Math.sinh(Math.PI * (1 - 2 * y))) * 180) / Math.PI;

function degreeLabel(value, positive, negative, step) {
  const digits = step >= 1 ? 0 : Math.min(4, Math.ceil(-Math.log10(step)));
  return `${Math.abs(value).toFixed(digits)}°${value === 0 ? '' : value > 0 ? positive : negative}`;
}

function niceDistance(metres) {
  const pow = 10 ** Math.floor(Math.log10(metres));
  const nice = [5, 2, 1].map((k) => k * pow).find((v) => v <= metres) || pow;
  return { metres: nice, label: nice >= 1000 ? `${nice / 1000} km` : `${nice} m` };
}

/**
 * createMap(canvas, { onSelect(cluster | null), onHover(text) })
 * Returns { setPoints([[lat, lon], ...]), fit(), zoomBy(factor), destroy() }.
 * A cluster is { count, south, west, north, east }.
 */
export function createMap(canvas, handlers = {}) {
  const ctx = canvas.getContext('2d');
  let points = [];          // [{x, y, lat, lon}] in normalised mercator
  let view = { cx: 0.5, cy: 0.5, scale: 512 };
  let clusters = [];
  let selected = null;      // {south, west, north, east}
  let size = { w: 0, h: 0 };
  let frame = 0;
  let colors = {};

  function readColors() {
    const css = getComputedStyle(canvas);
    const get = (name) => css.getPropertyValue(name).trim();
    colors = { surface: get('--map-bg'), grid: get('--line'), ink: get('--ink'), muted: get('--ink-3'),
      dot: get('--accent'), dotInk: get('--accent-ink'), glow: get('--accent-glow'), warm: get('--warm'),
      font: get('--mono') || 'monospace' };
  }

  function resize() {
    const box = canvas.getBoundingClientRect();
    const ratio = window.devicePixelRatio || 1;
    size = { w: Math.max(1, box.width), h: Math.max(1, box.height) };
    canvas.width = Math.round(size.w * ratio);
    canvas.height = Math.round(size.h * ratio);
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    requestDraw();
  }

  const toScreen = (x, y) => [(x - view.cx) * view.scale + size.w / 2, (y - view.cy) * view.scale + size.h / 2];
  const toWorld = (sx, sy) => [(sx - size.w / 2) / view.scale + view.cx, (sy - size.h / 2) / view.scale + view.cy];

  function clampView() {
    view.scale = Math.max(Math.min(size.w, size.h) * 0.9, Math.min(MAX_SCALE, view.scale));
    view.cx = Math.max(0, Math.min(1, view.cx));
    view.cy = Math.max(0, Math.min(1, view.cy));
  }

  function fit() {
    if (!points.length) { view = { cx: 0.5, cy: 0.5, scale: Math.max(size.w, 256) }; clampView(); requestDraw(); return; }
    let minX = 1, maxX = 0, minY = 1, maxY = 0;
    for (const p of points) {
      if (p.x < minX) minX = p.x; if (p.x > maxX) maxX = p.x;
      if (p.y < minY) minY = p.y; if (p.y > maxY) maxY = p.y;
    }
    const pad = 48;
    const spanX = Math.max(maxX - minX, 1e-9), spanY = Math.max(maxY - minY, 1e-9);
    const scale = Math.min((size.w - 2 * pad) / spanX, (size.h - 2 * pad) / spanY, 256 * 2 ** 14);
    view = { cx: (minX + maxX) / 2, cy: (minY + maxY) / 2, scale };
    clampView();
    requestDraw();
  }

  function zoomAt(factor, sx, sy) {
    const [wx, wy] = toWorld(sx, sy);
    view.scale *= factor;
    clampView();
    view.cx = wx - (sx - size.w / 2) / view.scale;
    view.cy = wy - (sy - size.h / 2) / view.scale;
    clampView();
    requestDraw();
  }

  let tween = 0;
  /** Ease the zoom over ~180 ms so buttons, keys and double-click do not jump. */
  function zoomSmooth(factor, sx, sy) {
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) { zoomAt(factor, sx, sy); return; }
    cancelAnimationFrame(tween);
    const from = view.scale, to = Math.max(Math.min(size.w, size.h) * 0.9, Math.min(MAX_SCALE, from * factor));
    const started = performance.now();
    const tick = (now) => {
      const t = Math.min(1, (now - started) / 180), eased = 1 - (1 - t) ** 3;
      zoomAt((from * (to / from) ** eased) / view.scale, sx, sy);
      if (t < 1) tween = requestAnimationFrame(tick);
    };
    tween = requestAnimationFrame(tick);
  }

  function buildClusters() {
    const cells = new Map();
    const margin = CELL;
    for (const p of points) {
      const [sx, sy] = toScreen(p.x, p.y);
      if (sx < -margin || sy < -margin || sx > size.w + margin || sy > size.h + margin) continue;
      // Cells are anchored to the world, not the viewport, so clusters hold still while panning.
      const key = `${Math.floor((p.x * view.scale) / CELL)}:${Math.floor((p.y * view.scale) / CELL)}`;
      let c = cells.get(key);
      if (!c) { c = { count: 0, sx: 0, sy: 0, south: 90, north: -90, west: 180, east: -180 }; cells.set(key, c); }
      c.count += 1; c.sx += sx; c.sy += sy;
      if (p.lat < c.south) c.south = p.lat; if (p.lat > c.north) c.north = p.lat;
      if (p.lon < c.west) c.west = p.lon; if (p.lon > c.east) c.east = p.lon;
    }
    clusters = [...cells.values()].map((c) => ({ ...c, sx: c.sx / c.count, sy: c.sy / c.count,
      r: c.count === 1 ? 4.5 : Math.min(26, 8 + 3.3 * Math.log2(c.count)) }));
    clusters.sort((a, b) => a.count - b.count);
  }

  function drawGrid() {
    const [west, north] = toWorld(0, 0), [east, south] = toWorld(size.w, size.h);
    const lonSpanPx = view.scale / 360;  // pixels per degree of longitude
    const step = [...STEPS].reverse().find((d) => d * lonSpanPx >= 90) || 90;
    ctx.lineWidth = 1; ctx.strokeStyle = colors.grid; ctx.fillStyle = colors.muted;
    ctx.font = `11px ${colors.font}`; ctx.textBaseline = 'alphabetic';
    const lon0 = Math.max(-180, Math.ceil(xToLon(west) / step) * step), lon1 = Math.min(180, xToLon(east));
    for (let lon = lon0; lon <= lon1 + 1e-9; lon += step) {
      const [sx] = toScreen(lonToX(lon), 0);
      ctx.beginPath(); ctx.moveTo(Math.round(sx) + 0.5, 0); ctx.lineTo(Math.round(sx) + 0.5, size.h); ctx.stroke();
      ctx.textAlign = 'left';
      ctx.fillText(degreeLabel(Math.round(lon / step) * step, 'E', 'W', step), sx + 4, size.h - 6);
    }
    const lat1 = Math.min(85, yToLat(north)), latStart = Math.max(-85, Math.ceil(yToLat(south) / step) * step);
    for (let lat = latStart; lat <= lat1 + 1e-9; lat += step) {
      const [, sy] = toScreen(0, latToY(lat));
      ctx.beginPath(); ctx.moveTo(0, Math.round(sy) + 0.5); ctx.lineTo(size.w, Math.round(sy) + 0.5); ctx.stroke();
      ctx.fillText(degreeLabel(Math.round(lat / step) * step, 'N', 'S', step), 6, sy - 4);
    }
  }

  function drawScaleBar() {
    const centreLat = yToLat(view.cy);
    const metresPerPx = (EARTH * Math.cos((centreLat * Math.PI) / 180)) / view.scale;
    if (!(metresPerPx > 0)) return;
    const bar = niceDistance(metresPerPx * 120);
    const px = bar.metres / metresPerPx;
    const x = size.w - px - 14, y = size.h - 26;
    ctx.strokeStyle = colors.muted; ctx.fillStyle = colors.muted; ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.moveTo(x, y - 4); ctx.lineTo(x, y); ctx.lineTo(x + px, y); ctx.lineTo(x + px, y - 4); ctx.stroke();
    ctx.font = `11px ${colors.font}`; ctx.textAlign = 'right';
    ctx.fillText(bar.label, x + px, y - 8);
  }

  const isSelected = (c) => selected && c.south >= selected.south - 1e-9 && c.north <= selected.north + 1e-9
    && c.west >= selected.west - 1e-9 && c.east <= selected.east + 1e-9;

  function draw() {
    frame = 0;
    if (!colors.surface) readColors();
    ctx.fillStyle = colors.surface;
    ctx.fillRect(0, 0, size.w, size.h);
    drawGrid();
    buildClusters();
    for (const c of clusters) {
      const picked = isSelected(c);
      // Soft halo first, then a surface ring so overlapping clusters stay distinct, then the dot.
      ctx.save();
      ctx.shadowColor = picked ? colors.warm : colors.glow; ctx.shadowBlur = 10 + c.r;
      ctx.beginPath(); ctx.arc(c.sx, c.sy, c.r, 0, Math.PI * 2);
      ctx.fillStyle = picked ? colors.warm : colors.dot; ctx.fill();
      ctx.restore();
      ctx.beginPath(); ctx.arc(c.sx, c.sy, c.r + 1.5, 0, Math.PI * 2);
      ctx.lineWidth = 2; ctx.strokeStyle = colors.surface; ctx.stroke();
      if (c.count > 1) {
        ctx.fillStyle = colors.dotInk; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
        ctx.font = `700 ${c.count > 999 ? 10 : 11}px ${colors.font}`;
        ctx.fillText(c.count > 9999 ? `${Math.round(c.count / 1000)}k` : String(c.count), c.sx, c.sy + 0.5);
        ctx.textBaseline = 'alphabetic';
      }
    }
    drawScaleBar();
  }

  function requestDraw() { if (!frame) frame = requestAnimationFrame(draw); }

  function clusterAt(sx, sy) {
    let best = null, bestD = Infinity;
    for (const c of clusters) {
      const d = Math.hypot(c.sx - sx, c.sy - sy);
      if (d <= c.r + 6 && d < bestD) { best = c; bestD = d; }
    }
    return best;
  }

  // ------------------------------------------------------------ interaction --
  const pointers = new Map();
  let moved = 0, pinch = 0;

  const local = (event) => { const box = canvas.getBoundingClientRect(); return [event.clientX - box.left, event.clientY - box.top]; };

  function onDown(event) {
    canvas.setPointerCapture(event.pointerId);
    pointers.set(event.pointerId, local(event));
    moved = 0;
    if (pointers.size === 2) { const [a, b] = [...pointers.values()]; pinch = Math.hypot(a[0] - b[0], a[1] - b[1]); }
  }

  function onMove(event) {
    const now = local(event);
    const before = pointers.get(event.pointerId);
    if (!before) {
      const c = clusterAt(now[0], now[1]);
      canvas.classList.toggle('over', Boolean(c));
      canvas.title = c ? `${c.count.toLocaleString()} photo${c.count === 1 ? '' : 's'} here` : '';
      return;
    }
    pointers.set(event.pointerId, now);
    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      const dist = Math.hypot(a[0] - b[0], a[1] - b[1]);
      if (pinch > 0 && dist > 0) zoomAt(dist / pinch, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2);
      pinch = dist; moved = 99;
      return;
    }
    const dx = now[0] - before[0], dy = now[1] - before[1];
    moved += Math.abs(dx) + Math.abs(dy);
    if (moved > 4) canvas.classList.add('dragging');
    view.cx -= dx / view.scale; view.cy -= dy / view.scale;
    clampView(); requestDraw();
  }

  function onUp(event) {
    const had = pointers.delete(event.pointerId);
    canvas.classList.remove('dragging');
    if (!had || pointers.size || moved > 4 || event.type === 'pointercancel') return;
    const [sx, sy] = local(event);
    const c = clusterAt(sx, sy);
    selected = c ? { south: c.south, west: c.west, north: c.north, east: c.east, count: c.count } : null;
    requestDraw();
    if (handlers.onSelect) handlers.onSelect(selected);
  }

  function onWheel(event) {
    event.preventDefault();
    const [sx, sy] = local(event);
    zoomAt(Math.exp(-event.deltaY * (event.deltaMode ? 0.05 : 0.0018)), sx, sy);
  }

  function onDouble(event) { const [sx, sy] = local(event); zoomSmooth(2, sx, sy); }

  function onKey(event) {
    const pan = 60 / view.scale;
    const act = { ArrowLeft: () => { view.cx -= pan; }, ArrowRight: () => { view.cx += pan; },
      ArrowUp: () => { view.cy -= pan; }, ArrowDown: () => { view.cy += pan; },
      '+': () => zoomSmooth(1.6, size.w / 2, size.h / 2), '=': () => zoomSmooth(1.6, size.w / 2, size.h / 2),
      '-': () => zoomSmooth(1 / 1.6, size.w / 2, size.h / 2), '0': () => fit() }[event.key];
    if (!act) return;
    event.preventDefault(); act(); clampView(); requestDraw();
  }

  canvas.addEventListener('pointerdown', onDown);
  canvas.addEventListener('pointermove', onMove);
  canvas.addEventListener('pointerup', onUp);
  canvas.addEventListener('pointercancel', onUp);
  canvas.addEventListener('wheel', onWheel, { passive: false });
  canvas.addEventListener('dblclick', onDouble);
  canvas.addEventListener('keydown', onKey);
  const observer = new ResizeObserver(resize);
  observer.observe(canvas);
  const offTheme = onTheme(() => { readColors(); requestDraw(); });
  resize();

  return {
    setPoints(list) {
      points = list.map(([lat, lon]) => ({ lat, lon, x: lonToX(lon), y: latToY(lat) }));
      selected = null;
      fit();
    },
    fit,
    zoomBy(factor) { zoomSmooth(factor, size.w / 2, size.h / 2); },
    clearSelection() { selected = null; requestDraw(); },
    destroy() { observer.disconnect(); offTheme(); cancelAnimationFrame(tween); if (frame) cancelAnimationFrame(frame); },
  };
}
