// Starting a story, and watching it being read.
//
// The builder asks one question at a time. Which question comes next is decided on this machine by a
// fixed script (storybuilder.py), never by a model: the page only shows what the script hands it.
// Behind the questions the same scenery as the story view moves on a little with every answer, from
// open space toward the tree; the reading then carries it on into the lattice.
//
// While a story is read the page shows a thread with one point per day. A point lights when its day
// has been read, brighter when something was found in it. Only counts and dates reach this page.

import { h, s, put, fmtNum, fmtDate, debounce } from './ui.js';
import { scenery, filament } from './story.js';

const still = window.matchMedia('(prefers-reduced-motion: reduce)');
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
const TAU = Math.PI * 2;
const TINT = { work: '#ffd089', life: '#fff0d2', travel: '#8fc5ff', relationships: '#ffa9b8', health: '#8ff0c4', exploration: '#c4a8ff', moments: '#ffe08a' };
const GLYPHS = {
  work: [['rect', { x: 3, y: 7, width: 18, height: 13, rx: 2 }], ['path', { d: 'M9 7V5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2M3 13h18' }]],
  life: [['circle', { cx: 12, cy: 12, r: 4 }], ['path', { d: 'M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M18.7 5.3l-2.1 2.1M7.4 16.6l-2.1 2.1' }]],
  travel: [['path', { d: 'M3 11.5l18-8-7.5 18-2.6-7.6z' }], ['path', { d: 'M10.9 13.9L21 3.5' }]],
  relationships: [['circle', { cx: 9, cy: 12, r: 5.5 }], ['circle', { cx: 15, cy: 12, r: 5.5 }]],
  health: [['path', { d: 'M12 20s-7.5-4.7-7.5-10.2A4.3 4.3 0 0 1 12 7.2a4.3 4.3 0 0 1 7.5 2.6C19.5 15.3 12 20 12 20z' }], ['path', { d: 'M6.5 12.2h2.7l1.4-2.6 2.2 4.6 1.3-2h3.4' }]],
  exploration: [['path', { d: 'M2.5 19.5l6.2-10.4 3.9 6 2.1-3.2 6.8 7.6z' }], ['circle', { cx: 17.5, cy: 6, r: 1.8 }]],
  moments: [['path', { d: 'M12 3l1.9 5.6L19.5 10.5l-5.6 1.9L12 18l-1.9-5.6L4.5 10.5l5.6-1.9z' }], ['path', { d: 'M18.5 15.5l.7 2 2 .7-2 .7-.7 2-.7-2-2-.7 2-.7z' }]],
  me: [['circle', { cx: 12, cy: 8, r: 4 }], ['path', { d: 'M4 21c0-4.4 3.6-7 8-7s8 2.6 8 7' }]],
  all: [['circle', { cx: 8, cy: 9, r: 3.2 }], ['circle', { cx: 16.5, cy: 9.5, r: 2.6 }], ['path', { d: 'M2.5 20c0-3.4 2.5-5.4 5.5-5.4s5.5 2 5.5 5.4M14.2 14.9c.7-.2 1.5-.3 2.3-.3 2.7 0 5 1.7 5 4.9' }]],
};
const glyph = (name) => s('svg', { class: 'kind-glyph', viewBox: '0 0 24 24', width: 30, height: 30, 'aria-hidden': 'true' },
  (GLYPHS[name] || GLYPHS.life).map(([tag, attrs]) => s(tag, attrs)));
const YOU = 'That is you. You are in every story already: choose who else it is about.';
const SCENE_AT = { kind: 0, who: 0.14, about: 0.22, want: 0.33, remembered: 0.33, when: 0.46, title: 0.58, review: 0.66 };
const plural = (n, one, many) => `${fmtNum(n)} ${Number(n) === 1 ? one : (many || `${one}s`)}`;
const initials = (name) => { const parts = String(name || '').trim().split(/\s+/).filter((x) => /[\p{L}]/u.test(x)); return parts.length ? (parts[0][0] + (parts.length > 1 ? parts[parts.length - 1][0] : '')).toUpperCase() : '#'; };

/** The full-window stage both views stand on: the scenery behind, and a frame loop that eases it along. */
function makeStage(ctx, cls, label) {
  const scene = h('canvas', { class: 'story-scene', 'aria-hidden': 'true' });
  const stage = h('section', { class: `story build ${cls}`, 'aria-label': label }, scene);
  ctx.root.append(stage);
  const sky = scenery(scene);
  const st = { stage, W: 0, H: 0, ratio: 1, p: 0, to: 0, onFit: [], onFrame: [] };
  let raf = 0, last = 0;
  const fit = () => {
    const shell = document.querySelector('.shell'), bar = document.querySelector('.topbar');
    const left = shell ? shell.getBoundingClientRect().left : 0, top = bar ? bar.getBoundingClientRect().bottom : 0;
    stage.style.left = `${left}px`; stage.style.top = `${top}px`;
    st.W = Math.max(320, window.innerWidth - left); st.H = Math.max(420, window.innerHeight - top);
    st.ratio = Math.min(2, window.devicePixelRatio || 1);
    sky.build(st.W, st.H, st.ratio);
    for (const fn of st.onFit) fn();
  };
  const frame = (now) => {
    raf = requestAnimationFrame(frame);
    const dt = Math.min(50, now - (last || now)); last = now;
    st.p += (st.to - st.p) * (still.matches ? 1 : 1 - Math.exp(-dt / 1300));
    sky.draw(st.p, still.matches ? 0 : now);
    for (const fn of st.onFrame) fn(now, dt);
  };
  window.addEventListener('resize', fit);
  document.body.classList.add('in-story');
  ctx.onDispose(() => { cancelAnimationFrame(raf); window.removeEventListener('resize', fit); document.body.classList.remove('in-story'); });
  st.start = () => { fit(); raf = requestAnimationFrame(frame); };
  return st;
}

// ------------------------------------------------------------------ builder --

/** Route #/build: the questions that make a storyline. */
export async function buildView(ctx, kit) {
  kit.setTitle('A new story');
  const meta = await kit.api('story/kinds');
  if (!ctx.alive()) return;
  const st = makeStage(ctx, 'is-building', 'Start a new story');
  const answers = { people: [] };
  let draft = { steps: [] }, at = 'kind', moving = false;

  const trail = h('ol', { class: 'build-trail', 'aria-label': 'Your answers so far' });
  const panel = h('div', { class: 'build-panel' });
  const trouble = h('p', { class: 'build-trouble', role: 'alert', hidden: true });
  st.stage.append(
    h('header', { class: 'story-hud build-hud' },
      h('div', { class: 'story-crumbs' }, h('a', { href: kit.href('cases') }, 'Storylines'), ' / a new story'), trail),
    h('div', { class: 'build-flow' }, panel, trouble));

  // A problem, or (calm) something worth knowing that is not one.
  const say = (text, calm = false) => { trouble.hidden = !text; trouble.textContent = text || ''; trouble.classList.toggle('is-note', Boolean(text) && calm); };
  const stepOf = (key) => draft.steps.find((x) => x.key === key);
  const question = (text, hint) => [h('h1', { class: 'build-ask' }, text), hint ? h('p', { class: 'build-hint' }, hint) : null];
  const goButton = (label, onclick) => h('button', { type: 'button', class: 'build-go', onclick }, label);
  const backButton = () => { const i = draft.steps.findIndex((x) => x.key === at); const prev = at === 'review' ? draft.steps[draft.steps.length - 1] : draft.steps[i - 1]; return prev ? h('button', { type: 'button', class: 'build-back', onclick: () => go(prev.key) }, 'Back') : null; };
  const actions = (...kids) => h('div', { class: 'build-actions' }, backButton(), h('span', { class: 'build-gap' }), kids);

  async function sync() {
    try {
      draft = await kit.post('story/draft', { answers });
      // Anyone the app knows to be you is left out: you are in every story already.
      const you = new Set((draft.you || []).map((p) => p.id));
      if (you.size) answers.people = answers.people.filter((p) => !you.has(p.id));
      say(draft.problem || (you.size ? YOU : ''), !draft.problem);
      return !draft.problem;
    }
    catch (error) { say(error.message); return false; }
  }

  function paintTrail() {
    const want = stepOf('want');
    const text = {
      kind: () => draft.kind && draft.kind.name,
      who: () => (draft.solo ? 'Just me' : draft.everyone ? 'Everyone' : (draft.people || []).length ? (() => { const names = draft.people.map((p) => p.name); return names.length > 2 ? `${names.slice(0, 2).join(', ')} +${names.length - 2}` : names.join(' and '); })() : ''),
      want: () => (want && 'want' in answers ? want.options.filter((o) => want.chosen.includes(o.key)).map((o) => o.label).join(', ') : ''),
      remembered: () => { const n = String(answers.remembered || '').split('\n').filter((x) => x.trim()).length; return n ? plural(n, 'job remembered', 'jobs remembered') : ''; },
      when: () => { const p = (draft.periods || []).find((x) => x.key === answers.period); return p ? p.label : ''; },
      title: () => answers.title || '',
    };
    put(trail, draft.steps.filter((x) => x.done && text[x.key] && text[x.key]()).map((x) =>
      h('li', null, h('button', { type: 'button', 'aria-current': x.key === at ? 'step' : null, onclick: () => go(x.key) }, text[x.key]()))));
  }

  /** Show a question. The one on screen folds away first; the next unfolds in its place. */
  function go(key) {
    if (moving) return;
    moving = true; at = key; say('');
    st.to = SCENE_AT[key] ?? 0.66;
    panel.classList.add('is-leaving');
    setTimeout(() => {
      if (!ctx.alive()) return;
      put(panel, (RENDER[key] || RENDER.review)(stepOf(key)));
      paintTrail();
      panel.className = `build-panel is-arriving step-${key}`;
      requestAnimationFrame(() => requestAnimationFrame(() => { panel.classList.remove('is-arriving'); moving = false; }));
      const first = panel.querySelector('[data-first]');
      if (first) setTimeout(() => first.focus({ preventScroll: true }), 420);
    }, still.matches || !panel.childElementCount ? 0 : 300);
  }

  async function advance() {
    if (!(await sync())) return;
    const i = draft.steps.findIndex((x) => x.key === at), next = draft.steps[i + 1];
    go(next ? next.key : 'review');
  }

  const RENDER = {
    kind() {
      const cards = meta.kinds.map((k, i) => {
        const card = h('button', { type: 'button', class: `kind-card${answers.kind === k.key ? ' is-on' : ''}`, onclick: () => {
          if (answers.kind !== k.key) { delete answers.want; delete answers.remembered; answers.solo = false; answers.everyone = false; delete answers.title; }
          answers.kind = k.key;
          for (const other of cards) other.classList.add(other === card ? 'is-chosen' : 'is-gone');
          setTimeout(advance, still.matches ? 0 : 480);
        } }, glyph(k.key), h('strong', null, k.name), h('span', null, k.line));
        card.style.setProperty('--tint', TINT[k.key] || TINT.life);
        card.style.setProperty('--n', String(i));
        return card;
      });
      return [question('What kind of story are we building together?'), h('div', { class: 'kind-grid' }, cards)];
    },

    who(step) {
      const picked = h('ul', { class: 'who-picked', 'aria-label': 'Chosen' });
      const list = h('div', { class: 'who-list' });
      const input = h('input', { type: 'search', class: 'build-input', 'data-first': '', placeholder: 'Find someone by name or number', 'aria-label': 'Find someone', autocomplete: 'off', spellcheck: 'false' });
      const cont = goButton('Continue', () => { answers.solo = false; answers.everyone = false; advance(); });
      const has = (id) => answers.people.some((p) => p.id === id);
      const paint = () => {
        put(picked, answers.people.map((p) => h('li', null, p.name, h('button', { type: 'button', 'aria-label': `Remove ${p.name}`, onclick: () => { answers.people = answers.people.filter((x) => x.id !== p.id); paint(); } }, '×'))));
        cont.disabled = !answers.people.length;
        for (const tile of list.children) if (tile.hasAttribute('aria-pressed')) tile.setAttribute('aria-pressed', String(has(tile.dataset.id)));
      };
      const counts = (p) => [p.n_messages ? plural(p.n_messages, 'message') : '', p.n_calls ? plural(p.n_calls, 'call') : ''].filter(Boolean).join(' · ') || 'in your contacts';
      // Your own card, or your number on another phone: shown so you can see the app knows it is you, never picked.
      const yours = (p) => h('button', { type: 'button', class: 'who-tile is-you', dataset: { id: p.id }, 'aria-disabled': 'true', title: YOU, onclick: () => say(YOU, true) },
        h('i', { 'aria-hidden': 'true' }, initials(p.name)), h('strong', null, h('b', null, p.name), h('em', null, 'You')), h('span', null, 'Already in every story'));
      const tile = (p) => (p.you ? yours(p) : h('button', { type: 'button', class: 'who-tile', dataset: { id: p.id }, 'aria-pressed': String(has(p.id)), onclick: () => {
        answers.people = has(p.id) ? answers.people.filter((x) => x.id !== p.id) : [...answers.people, { id: p.id, name: p.name }];
        delete answers.title; say(''); paint();
      } }, h('i', { 'aria-hidden': 'true' }, initials(p.name)), h('strong', null, p.name), h('span', null, counts(p))));
      const find = async () => {
        const q = input.value.trim();
        try {
          const out = await kit.api('people', { q, sort: q ? 'last' : 'messages', limit: 12 });
          if (!ctx.alive() || at !== 'who') return;
          // Anything already chosen that turns out to be you is dropped here too (a list made before the app knew).
          const mine = new Set(out.items.filter((p) => p.you).map((p) => p.id));
          if (answers.people.some((p) => mine.has(p.id))) { answers.people = answers.people.filter((p) => !mine.has(p.id)); say(YOU, true); }
          put(list, out.items.length ? out.items.map(tile) : h('p', { class: 'build-hint' }, q ? 'Nobody in your records matches that.' : 'There is nobody in your records yet.'));
          paint();
        } catch (error) { say(error.message); }
      };
      input.addEventListener('input', debounce(find, 220));
      input.addEventListener('keydown', (event) => { if (event.key === 'Enter' && answers.people.length) cont.click(); });
      find(); paint();
      const solo = step && step.solo ? h('button', { type: 'button', class: 'who-solo', onclick: () => { answers.people = []; answers.solo = true; delete answers.about; delete answers.title; advance(); } },
        glyph('me'), h('strong', null, 'Just me'), h('span', null, 'Go by where I went. Nobody else is named.')) : null;
      // A story about how conversations felt can take in everybody: every thread you have written in.
      const everyone = step && step.everyone ? h('button', { type: 'button', class: 'who-solo', onclick: () => { answers.people = []; answers.everyone = true; delete answers.about; delete answers.title; advance(); } },
        glyph('all'), h('strong', null, 'Everyone'), h('span', null, 'Every conversation you took part in.')) : null;
      return [question(step ? step.ask : 'Who is in it?', step && step.hint), everyone, picked, input, list, solo, actions(cont)];
    },

    about(step) {
      const input = h('input', { type: 'text', class: 'build-input', 'data-first': '', maxlength: '600', value: answers.about || '', placeholder: step.example || 'For example: my oldest friend; we met at school.', 'aria-label': step.ask });
      const done = () => { answers.about = input.value.trim(); advance(); };
      input.addEventListener('keydown', (event) => { if (event.key === 'Enter') done(); });
      return [question(step.ask, step.hint), input, actions(h('button', { type: 'button', class: 'build-skip', onclick: () => { answers.about = ''; advance(); } }, 'Skip'), goButton('Continue', done))];
    },

    want(step) {
      const one = step.type === 'pick-one';
      let chosen = [...step.chosen];
      const cont = one ? null : goButton('Continue', () => { answers.want = chosen; advance(); });
      const cards = step.options.map((o, i) => {
        const card = h('button', { type: 'button', class: 'want-card', 'data-first': o.key === chosen[0] ? '' : null, 'aria-pressed': String(chosen.includes(o.key)), onclick: () => {
          if (one) { answers.want = [o.key]; advance(); return; }
          chosen = chosen.includes(o.key) ? chosen.filter((x) => x !== o.key) : [...chosen, o.key];
          card.setAttribute('aria-pressed', String(chosen.includes(o.key)));
          cont.disabled = !chosen.length;
        } }, h('strong', null, o.label), h('span', null, o.line));
        card.style.setProperty('--n', String(i));
        return card;
      });
      return [question(step.ask, one ? null : 'Choose as many as you like.'), h('div', { class: `want-grid${one ? ' is-one' : ''}` }, cards), actions(cont)];
    },

    remembered(step) {
      const box = h('textarea', { class: 'build-input build-lines', 'data-first': '', rows: '5', maxlength: '6000', placeholder: 'Set up the new office computer on site\nCleaned up the website after it was hacked', 'aria-label': step.ask }, answers.remembered || '');
      return [question(step.ask, step.hint), box, actions(h('button', { type: 'button', class: 'build-skip', onclick: () => { answers.remembered = ''; advance(); } }, 'None'), goButton('Continue', () => { answers.remembered = box.value; advance(); }))];
    },

    when(step) {
      const note = h('div', { class: 'when-note', 'aria-live': 'polite' });
      const cont = goButton('Continue', () => advance());
      const periods = draft.periods || [];
      const most = Math.max(1, ...periods.map((p) => p.total_seconds));
      const describe = (p) => {
        if (!p) { put(note, null); cont.disabled = true; return; }
        cont.disabled = !p.active_days;
        if (!p.active_days) { put(note, h('p', null, 'Nothing in your records falls in this period.')); return; }
        const range = `between ${p.at_least} and ${p.at_most}`;
        const length = !p.to_read ? h('p', null, h('strong', null, 'Already read. '), 'Every one of these days has been read before, so this costs no more time.')
          : p.weight === 2 ? h('p', { class: 'is-heavy' }, h('strong', null, `A very long read: ${p.takes}`), ` (${range}). Start it when this machine can be left running. You can stop at any moment and carry on later; nothing already read is read twice.`)
          : p.weight === 1 ? h('p', { class: 'is-long' }, h('strong', null, `A long read: ${p.takes}`), ` (${range}). You can leave this page while it runs, and stop at any moment without losing what was read.`)
          : h('p', null, h('strong', null, `A short read: ${p.takes}`), ` (${range}).`);
        put(note, length,
          h('p', { class: 'when-small' }, `${plural(p.active_days, 'day')} with something to read, from ${fmtDate(p.first_day)} to ${fmtDate(p.last_day)}; about ${plural(p.events_expected, 'event')} expected. `,
            `Each day is read on its own, in ${plural(p.requests, 'separate request')}, so a longer period takes longer but is never too much for the model at once. `,
            p.measured ? `The time is worked out from earlier readings on this machine with ${p.model}.` : 'The time is a first guess: no reading has been timed on this machine yet.'));
      };
      const cards = periods.map((p, i) => {
        const bar = h('i', { class: 'when-bar', 'aria-hidden': 'true' });
        bar.style.setProperty('--w', `${Math.round(6 + 94 * Math.sqrt(p.total_seconds / most))}%`);
        const card = h('button', { type: 'button', class: `when-card w${p.weight}`, 'data-first': i === 0 ? '' : null, disabled: !p.active_days, 'aria-pressed': String(answers.period === p.key), onclick: () => {
          answers.period = p.key;
          for (const other of cards) other.setAttribute('aria-pressed', String(other === card));
          describe(p);
        } }, h('strong', null, p.label),
        h('span', { class: 'when-span' }, p.since ? `${fmtDate(p.since)} to ${p.until ? fmtDate(p.until) : 'today'}` : (p.until ? `up to ${fmtDate(p.until)}` : (p.first_day ? `since ${fmtDate(p.first_day)}` : 'all of it'))),
        h('span', { class: 'when-days' }, p.active_days ? plural(p.active_days, 'day') : 'nothing on record'),
        p.active_days ? h('span', { class: 'when-takes' }, p.to_read ? p.takes : 'already read') : null, bar);
        card.style.setProperty('--n', String(i));
        return card;
      });
      const from = h('input', { type: 'date', class: 'build-input', value: answers.since || '', 'aria-label': 'First day' });
      const to = h('input', { type: 'date', class: 'build-input', value: answers.until || '', 'aria-label': 'Last day' });
      const own = h('form', { class: 'when-own', onsubmit: async (event) => {
        event.preventDefault();
        if (!from.value && !to.value) return;
        Object.assign(answers, { period: 'custom', since: from.value || null, until: to.value || null });
        if (await sync()) go('when');
      } }, h('span', null, 'Or your own dates'), from, h('span', { 'aria-hidden': 'true' }, 'to'), to, h('button', { type: 'submit', class: 'build-skip' }, 'Size it'));
      describe(periods.find((p) => p.key === answers.period));
      return [question(step.ask, 'The further back, the longer the reading. Here is what each would take.'), h('div', { class: 'when-grid' }, cards), own, note, actions(cont)];
    },

    title(step) {
      const input = h('input', { type: 'text', class: 'build-input build-title', 'data-first': '', maxlength: '80', value: answers.title || draft.title || '', 'aria-label': step.ask });
      const done = () => { answers.title = input.value.trim() || draft.title; advance(); };
      input.addEventListener('keydown', (event) => { if (event.key === 'Enter') done(); });
      setTimeout(() => input.select(), 460);
      return [question(step.ask), input, actions(goButton('Continue', done))];
    },

    review() {
      const p = draft.estimate || {}, want = stepOf('want');
      const row = (label, value) => (value ? h('div', null, h('dt', null, label), h('dd', null, value)) : null);
      const begin = goButton(meta.model.available ? 'Begin reading' : 'Save it for later', async () => {
        begin.disabled = true; say('');
        try {
          const made = await kit.post('story/create', { answers, begin: meta.model.available });
          if (!ctx.alive()) return;
          if (made.waiting) sessionStorage.setItem(`reading-note:${made.id}`, made.waiting);
          st.to = 0.72;
          location.hash = kit.href('reading', made.id);
        } catch (error) { say(error.message); begin.disabled = false; }
      });
      begin.dataset.first = '';
      begin.disabled = !draft.ready;
      const card = h('div', { class: 'review-card' },
        h('div', { class: 'review-kind' }, glyph(answers.kind), draft.kind ? draft.kind.name : ''),
        h('h2', null, draft.title || ''),
        h('dl', null,
          row('With', draft.solo ? 'Just you: read from where you went' : draft.everyone ? 'Everyone: every conversation you took part in' : (draft.people || []).map((x) => x.name).join(', ')),
          row('Looking for', want ? want.options.filter((o) => want.chosen.includes(o.key)).map((o) => o.label).join(', ') : ''),
          row('Period', p.since ? `${fmtDate(p.since)} to ${p.until ? fmtDate(p.until) : 'today'}` : p.until ? `Up to ${fmtDate(p.until)}` : 'Everything on record'),
          row('To read', p.active_days ? `${plural(p.active_days, 'day')}, about ${plural(p.events_expected, draft.read_once ? 'moment' : 'event')} expected` : ''),
          draft.read_once ? row('How', 'Each day is read once. Conversations that carry on are joined, and about one moment in four is then read a second time by itself, to check the first reading.') : null,
          row('Takes', p.to_read ? `${p.takes} (between ${p.at_least} and ${p.at_most})` : p.active_days ? 'No time: these days are already read' : '')));
      card.style.setProperty('--tint', TINT[answers.kind] || TINT.life);
      return [question('Shall we begin?'), card,
        meta.model.available ? (p.weight ? h('p', { class: 'build-hint' }, 'This is a long read. You can leave the page while it runs, and stop at any moment without losing what was read.') : null)
          : h('p', { class: 'build-hint' }, 'The model on this machine is not answering right now. The story will be saved, and you can begin reading from the Storylines page once the model is running.'),
        actions(begin)];
    },
  };

  st.stage.addEventListener('keydown', (event) => { if (event.key === 'Escape' && !event.target.closest('input, textarea')) { const b = panel.querySelector('.build-back'); if (b) b.click(); } });
  st.start();
  await sync();
  if (ctx.alive()) go('kind');
}

// ------------------------------------------------------------------ reading --

const STAGE_WORDS = {
  grouping: 'Seeing which days belong together',
  matching: 'Looking for the jobs you remember',
  stopping: 'Finishing the request in hand, then stopping',
};
const spent = (seconds) => (seconds >= 5400 ? `${(seconds / 3600).toFixed(1)} hours` : seconds >= 90 ? `${Math.round(seconds / 60)} minutes` : seconds < 5 ? 'a moment' : `${Math.round(seconds)} seconds`);

/** Route #/reading/<id>: a storyline being read, one light per day. */
export async function readingView(ctx, kit) {
  const id = ctx.arg;
  kit.setTitle('Reading');
  let state = await kit.api('case/run', { id });
  if (!ctx.alive()) return;
  let title = state.title || '', quote = null;
  if (state.state === 'idle') {
    const [list, est] = await Promise.all([kit.api('cases'), state.ready ? null : kit.api('case/estimate', { id }).catch(() => null)]);
    if (!ctx.alive()) return;
    title = ((list.cases || []).find((c) => c.id === id) || {}).title || id;
    quote = est;
  }
  kit.setTitle(title);

  const st = makeStage(ctx, 'is-reading', `${title}: being read`);
  const threadCanvas = h('canvas', { class: 'story-thread', 'aria-hidden': 'true' });
  const lightCanvas = h('canvas', { class: 'story-thread read-lights', 'aria-hidden': 'true' });
  const head = h('h1', null, title);
  const status = h('p', { class: 'read-status', 'aria-live': 'polite' });
  const sub = h('p', { class: 'read-sub' });
  const buttons = h('div', { class: 'read-actions' });
  const ends = h('div', { class: 'read-ends', 'aria-hidden': 'true' }, h('span', null), h('span', null));
  st.stage.append(threadCanvas, lightCanvas,
    h('header', { class: 'story-hud' }, h('div', { class: 'story-crumbs' }, h('a', { href: kit.href('cases') }, 'Storylines'), ' / reading'), head),
    h('div', { class: 'read-words' }, status, sub, buttons), ends);

  const string = filament(threadCanvas), g = lightCanvas.getContext('2d');
  const lit = new Map(), reviewed = new Map();     // by date: when its light came on, and when its event was checked
  let dates = [];
  let base = 0, timer = 0, seen = 0, note = sessionStorage.getItem(`reading-note:${id}`) || '';
  sessionStorage.removeItem(`reading-note:${id}`);
  st.onFit.push(() => {
    base = Math.round(st.H * 0.6);
    string.build(st.W, st.H, st.ratio, base);
    lightCanvas.width = Math.round(st.W * st.ratio); lightCanvas.height = Math.round(st.H * st.ratio);
    g.setTransform(st.ratio, 0, 0, st.ratio, 0, 0);
  });

  const xOf = (k, n) => (n <= 1 ? st.W / 2 : st.W * 0.09 + st.W * 0.82 * (k / (n - 1)));
  st.onFrame.push((now) => {
    if (!still.matches) string.step(base, 0, 0);
    string.draw(now, [], [], true);
    g.clearRect(0, 0, st.W, st.H);
    g.globalCompositeOperation = 'lighter';
    const n = Math.max(dates.length, 1), dense = n > 260, size = n <= 40 ? 1.5 : dense ? 0.7 : 1;
    for (let k = 0; k < n; k += 1) {
      const x = xOf(k, n), y = string.at(x), light = lit.get(dates[k]), age = light ? now - light.born : -1;
      if (age < 0) {      // a day still to be read: a small open ring on the thread
        if (!dense || k % Math.ceil(n / 260) === 0) {
          g.strokeStyle = 'rgba(255,240,214,0.42)'; g.lineWidth = 0.8;
          g.beginPath(); g.arc(x, y, 2.2 * size, 0, TAU); g.stroke();
        }
        continue;
      }
      const found = light.n > 0, pop = still.matches ? 1 : clamp(age / 520, 0, 1), swell = 1 + (1 - pop) * 2.4;
      const r = (found ? 2.3 + Math.min(3, light.n) * 0.75 : 1.5) * size * swell;
      if (found) {
        const halo = g.createRadialGradient(x, y, 0, x, y, r * 5.5);
        halo.addColorStop(0, `rgba(255,214,150,${0.34 + 0.1 * Math.sin(now * 0.002 + k)})`); halo.addColorStop(1, 'rgba(255,214,150,0)');
        g.fillStyle = halo; g.beginPath(); g.arc(x, y, r * 5.5, 0, TAU); g.fill();
      }
      g.fillStyle = found ? 'rgba(255,248,232,0.96)' : 'rgba(200,220,255,0.72)';
      g.beginPath(); g.arc(x, y, r, 0, TAU); g.fill();
      if (age < 1100 && !still.matches) {      // arriving: a ring let go from the point
        const f = age / 1100;
        g.strokeStyle = `rgba(255,236,200,${(found ? 0.8 : 0.35) * (1 - f)})`; g.lineWidth = 1.2 * (1 - f) + 0.2;
        g.beginPath(); g.arc(x, y, 3 + f * (found ? 34 : 14), 0, TAU); g.stroke();
      }
      const seen = reviewed.get(dates[k]);
      if (seen != null && found) {             // an event resting on this day has been checked against its evidence
        const f = still.matches ? 1 : clamp((now - seen) / 700, 0, 1);
        g.strokeStyle = `rgba(255,222,160,${0.85 * f})`; g.lineWidth = 1;
        g.beginPath(); g.arc(x, y, r + 4.5 + (1 - f) * 12, 0, TAU); g.stroke();
      }
    }
    g.globalCompositeOperation = 'source-over';
  });

  const act = (label, work, cls) => h('button', { type: 'button', class: cls || 'build-go', onclick: async (event) => {
    event.currentTarget.disabled = true; note = '';
    try { apply(await work()); } catch (error) { note = error.message; paint(); }
  } }, label);
  const start = () => kit.post('case/run', { id, action: 'start' });

  function paint() {
    const days = state.days || { done: 0, total: 0 }, reviews = state.reviews || { done: 0, total: 0 };
    const working = state.state === 'working', left = state.late ? 'this step is taking longer than usual' : state.left ? `${state.left} left` : '';
    st.stage.dataset.state = state.state;
    let words = '', small = [], next = [];
    const soFar = h('a', { class: 'build-skip', href: kit.href('story', id) }, 'See what has been found so far');
    if (state.state === 'idle' && state.ready && state.so_far) {
      words = 'Part of this story has been read.';
      small = [`${plural(days.done, 'day')} of ${fmtNum(days.total)} read`];
      next = [act('Carry on reading', start), soFar];
    } else if (state.state === 'idle' && state.ready) {
      words = 'This story has been read.';
      next = [h('a', { class: 'story-enter', href: kit.href('story', id) }, 'Travel through this story'), h('a', { class: 'build-skip', href: kit.href('case', id) }, 'Open the full account')];
    } else if (state.state === 'idle') {
      words = 'Ready to be read.';
      if (quote && quote.active_days) small = [quote.to_read ? `${plural(quote.to_read, 'day')} to read, ${quote.takes} (between ${quote.at_least} and ${quote.at_most}).` : 'Its days are already read; only the last steps remain.'];
      else if (quote) small = ['Nothing in its period is on record.'];
      next = [act('Begin reading', start)];
    } else if (working && state.stage === 'days') {
      words = days.total ? `Reading day ${fmtNum(Math.min(days.done + 1, days.total))} of ${fmtNum(days.total)}` : 'Gathering the days';
      small = [state.found ? `${plural(state.found, 'moment')} found so far` : 'Nothing found yet', left];
    } else if (working && state.stage === 'reviews' && state.read_once) {
      words = reviews.total ? `Reading moment ${fmtNum(Math.min(reviews.done + 1, reviews.total))} of ${fmtNum(reviews.total)} a second time` : 'Nothing to read twice';
      small = [`${plural(days.total, 'day')} read`, left];
    } else if (working && state.stage === 'reviews') {
      words = reviews.total ? `Checking event ${fmtNum(Math.min(reviews.done + 1, reviews.total))} of ${fmtNum(reviews.total)} against its evidence` : 'Nothing to check';
      small = [`${plural(days.total, 'day')} read`, left];
    } else if (working || state.state === 'stopping') {
      words = STAGE_WORDS[state.state === 'stopping' ? 'stopping' : state.stage] || 'Working';
      small = [state.found ? `${plural(state.found, 'moment')} from ${plural(days.total, 'day')}` : '', state.state === 'stopping' ? '' : left];
    } else if (state.state === 'done') {
      words = 'Your story is ready.';
      small = [`${plural(state.events || 0, state.kind === 'moments' ? 'moment' : 'event')} from ${plural(days.total, 'day')}, read in ${spent(state.elapsed || 0)}`];
      next = [h('a', { class: 'story-enter', href: kit.href('story', id) }, 'Travel through this story'), h('a', { class: 'build-skip', href: kit.href('case', id) }, 'Open the full account')];
    } else if (state.state === 'stopped') {
      words = 'Stopped. Everything read so far is kept.';
      small = [`${plural(days.done, 'day')} of ${fmtNum(days.total)} read`];
      next = [act('Carry on reading', start), state.so_far ? soFar : null];
    } else if (state.state === 'failed') {
      words = 'The reading stopped.';
      small = [state.error || ''];
      next = [act('Try again', start)];
    }
    if (working) next = [act('Stop reading', () => kit.post('case/run', { id, action: 'stop' }), 'build-skip'),
      // A Moments story is whole at every day, so it can be opened while the reading goes on behind it.
      state.read_once && state.found ? h('a', { class: 'build-skip', href: kit.href('story', id) }, 'Look at the story so far') : null];
    status.textContent = words;
    put(sub, small.filter(Boolean).map((text, i) => [i ? h('i', { 'aria-hidden': 'true' }, ' · ') : null, text]), note ? h('span', { class: 'read-note' }, note) : null);
    put(buttons, next);
    ends.children[0].textContent = dates.length ? fmtDate(dates[0]) : '';
    ends.children[1].textContent = dates.length > 1 ? fmtDate(dates[dates.length - 1]) : '';
    // The scenery: the tree while the days are read, into the lattice as the events are checked.
    const part = (x) => (x.total ? x.done / x.total : 0);
    st.to = state.state === 'done' || (state.state === 'idle' && state.ready) ? 1
      : state.stage === 'reviews' ? 0.86 + 0.14 * part(reviews) : state.stage === 'grouping' || state.stage === 'matching' ? 0.83
        : state.stage === 'days' ? 0.62 + 0.19 * part(days) : 0.66;
    if (state.state === 'done') { const go = buttons.querySelector('a'); if (go) go.focus({ preventScroll: true }); }
  }

  function apply(next) {
    const fresh = (next.lights || []).filter(([date]) => !lit.has(date)), now = performance.now(), late = fresh.length > 14;
    if (next.dates && next.dates.length) dates = next.dates;
    fresh.forEach(([date, n], i) => lit.set(date, { n, born: late && i < fresh.length - 8 ? now - 5000 : now + (late ? i - (fresh.length - 8) : i) * 170 }));
    seen = next.seen ?? seen;
    const have = new Set(dates), extra = [...lit.keys()].filter((date) => !have.has(date));
    if (extra.length) dates = [...dates, ...extra].sort();
    for (const date of next.beads || []) if (!reviewed.has(date)) reviewed.set(date, now + reviewed.size % 4 * 120);
    state = next;
    paint();
    clearTimeout(timer);
    if (['working', 'stopping'].includes(state.state)) timer = setTimeout(poll, 1500);
  }
  async function poll() {
    if (!ctx.alive()) return;
    try { apply(await kit.api('case/run', { id, seen })); }
    catch (error) { note = error.message; paint(); timer = setTimeout(poll, 4000); }
  }
  ctx.onDispose(() => clearTimeout(timer));

  // The thread can be taken hold of here too.
  let held = false;
  const point = (event) => { const box = st.stage.getBoundingClientRect(); return [event.clientX - box.left, event.clientY - box.top]; };
  st.stage.addEventListener('pointerdown', (event) => {
    const [x, y] = point(event);
    if (event.button !== 0 || event.target.closest('a, button') || Math.abs(y - string.at(x)) > 20) return;
    string.grab(x, y); held = true;
    try { st.stage.setPointerCapture(event.pointerId); } catch { /* still pulls without capture */ }
  });
  st.stage.addEventListener('pointermove', (event) => {
    const [x, y] = point(event);
    if (held) string.pull(y, base); else st.stage.classList.toggle('near-thread', Math.abs(y - string.at(x)) < 20);
  });
  const drop = () => { if (held) { held = false; string.release(); } };
  st.stage.addEventListener('pointerup', drop);
  st.stage.addEventListener('pointercancel', drop);

  st.start();
  string.settle(base, 0);
  apply(state);
}
