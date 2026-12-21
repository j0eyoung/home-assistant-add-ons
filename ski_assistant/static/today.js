// Ski Assistant: the Today tab. One screen that answers "where, when do I leave, what's the drive like, what's open,
// what do I bring, and why that resort". Built with DS.h (static/ds/ds.js): text from the server is always text.
// Shared helpers (api, t12, ip, hrs, dayName, SHORT, SET...) live in app.js and are used at call time.
const TD = { out: null, rows: null, date: null, pick: null, seq: 0 };
const h = (...a) => DS.h(...a);
// replaceChildren would print null and lists as text; DS.append skips empties and flattens lists
const fill = (box, ...kids) => { box.replaceChildren(); DS.append(box, kids); return box; };
const UP_ARROW = 'M12 20V4M5 11l7-7 7 7';
const signArrow = () => { const s = DS.icon(UP_ARROW); s.setAttribute('stroke-width', '3'); s.style.cssText = 'width:16px;height:16px'; return s; };

function todayQuery() {
  return `skis=${$('skis').checked}&departure=${encodeURIComponent($('dep').value || '')}`;
}

/* ---------- Loading ---------- */
async function loadToday() {
  const q = todayQuery();
  if (!TD.out) { const c = unstash('outlook_' + q); if (c) { TD.out = c; renderPlates(); renderSign(); } }
  try {
    TD.out = await api('outlook?' + q);
    stash('outlook_' + q, TD.out);
  } catch (e) {
    if (!TD.out) { fill($('t_sign'), signBox(h('p', { class: 'dim' }, e.message))); return; }
  }
  if (!TD.date || !TD.out.days.some(d => d.date === TD.date)) TD.date = bestDay().date;
  renderPlates(); renderSign(); renderAlerts();
  await loadTodayRows();
}

async function loadTodayRows() {
  const my = ++TD.seq, date = TD.date;
  TD.rows = null;
  for (const id of ['t_why', 't_mountain', 't_bring', 't_getting']) $(id).replaceChildren(h('p', { class: 'dim' }, 'Loading…'));
  renderCompare();
  let rows;
  try { rows = await api(`best-days?date=${date}&${todayQuery()}`); }
  catch (e) { if (my === TD.seq) fill($('t_why'), h('p', { class: 'dim' }, e.message)); return; }
  if (my !== TD.seq) return;   // a newer day or setting was picked meanwhile
  TD.rows = rows;
  renderToday();
}

function pickDay(date) {
  if (date === TD.date) return;
  TD.date = date; TD.pick = null;
  renderPlates(); renderSign(true);
  loadTodayRows();
}

function pickResort(id) {
  const top = topRow();
  TD.pick = top && top.id === id ? null : id;
  renderToday(true);
  $('t_sign').scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' });
}

/* ---------- What the screen shows ---------- */
const days = () => ((TD.out && TD.out.days) || []).filter(x => x.date >= today);
function bestDay() {
  const ds = days();
  return ds.find(x => x.date === TD.out.best_date) || ds.reduce((a, b) => (b.score > a.score ? b : a), ds[0] || {});
}
const dayOut = () => days().find(x => x.date === TD.date);
const okRows = () => (TD.rows || []).filter(r => !r.error);
const topRow = () => okRows().find(r => !r.not_open) || okRows()[0];
// The row on show: the one picked from the list, else the day's top pick from the outlook, else the top row
function shownRow() {
  const rows = okRows(), d = dayOut();
  return rows.find(r => r.id === TD.pick) || (d && rows.find(r => r.id === d.id)) || topRow();
}

function renderToday(swap) {
  renderSign(swap); renderBoard(); renderRoads(); renderWhy(); renderMountain(); renderBring(); renderGetting(); renderCompare();
}

/* ---------- Day plates ---------- */
function renderPlates() {
  const best = bestDay();
  fill($('plates'), ...days().map(x => h('button', {
    type: 'button', class: ['plate', x.date === TD.date && 'on', x.busy && 'busy'], 'aria-pressed': String(x.date === TD.date),
    title: x.busy ? 'Busy: ' + x.busy : null, onclick: () => pickDay(x.date),
  }, h('span', { class: 'dn' }, dayName(x.date)), h('span', { class: 'dv' }, ip(x.fresh_in)),
     h('span', { class: 'dr' }, SHORT[x.id] || x.resort),
     x === best ? h('span', { class: 'best' }, 'Best') : x.busy ? h('span', { class: 'best' }, 'Busy') : null)));
}

/* ---------- The sign and the message board ---------- */
const signBox = (...kids) => h('div', { class: 'sign' }, h('div', { class: 'sign-in' }, ...kids));

let SIGN_SHOWN = null;
function renderSign(swap) {
  const d = dayOut(), r = shownRow();
  if (!d) { fill($('t_sign'), signBox(h('p', { class: 'dim' }, 'No resort forecast yet. It shows here once Open-Meteo answers.'))); return; }
  // From the ranked row once it's in (it can be a resort picked from the list), from the outlook until then
  const s = r ? { name: r.resort, fresh: r.fresh_in, tmax: r.tmax_f, gust: r.gust_mph } : { name: d.resort, fresh: d.fresh_in, tmax: d.tmax_f, gust: d.gust_mph };
  const powder = s.fresh >= ((TD.out && TD.out.powder_in) || 6);
  const picked = r && TD.pick === r.id;
  const next = picked ? null : d.next_best;
  fill($('t_sign'), signBox(
    h('h2', { class: 'rtab' }, signArrow(), s.name),
    h('div', { class: 'big' }, h('span', { class: 'n' }, ip(s.fresh)),
      h('span', { class: 'u' }, 'fresh ', d.date === today ? 'today' : ['by', h('br'), dayName(d.date, true)],
        powder ? [h('br'), h('span', { class: 'powder' }, 'Powder day')] : null)),
    h('div', { class: 'facts' },
      h('span', {}, h('b', {}, `${Math.round(s.tmax)}°F`), ' high'),
      h('span', {}, h('b', {}, `${Math.round(s.gust)} mph`), ' gusts'),
      next ? h('span', {}, 'next best ', h('b', {}, next)) : null,
      d.busy ? h('span', {}, 'your calendar: ', h('b', {}, d.busy)) : null),
    picked ? h('p', { class: 'picked' }, 'You picked this from the list. ',
      h('button', { type: 'button', class: 'linkish', onclick: () => pickResort(topRow().id) }, `Back to the best pick, ${topRow().resort}`)) : null));
  const key = `${d.date}:${s.name}`;
  if (swap && SIGN_SHOWN && SIGN_SHOWN !== key) $('t_sign').firstElementChild.classList.add('flip');
  SIGN_SHOWN = key;
}

// The amber board: when to leave, and the "I'm going" button. Amber only ever marks the next move.
function renderBoard() {
  const r = shownRow(), d = dayOut();
  const l = r ? r.leave : d && d.leave;
  if (!l) { fill($('t_board'), ); return; }
  const name = r ? (SHORT[r.id] || r.resort) : (SHORT[d.id] || d.resort);
  const id = r ? r.id : d.id;
  const btn = h('button', { type: 'button', onclick: async () => {
    btn.disabled = true;
    try {
      const res = await api('going', { method: 'POST', body: JSON.stringify({ date: TD.date, resort_id: id, skis: $('skis').checked }) });
      DS.toast(res.note || 'Saved.');
    } catch (e) { DS.toast(e.message, { kind: 'bad' }); }
    btn.disabled = false;
  } }, "I'm going");
  fill($('t_board'), h('div', { class: 'vms' },
    h('div', { class: 'msg' }, `Leave ${t12(l.leave_at)}`,
      h('small', {}, `${hrs(l.drive_min)} to ${name}${l.reason === 'traffic' ? ', ahead of the I-70 rush' : ''}`)), btn));
}

// Live road alerts for the shown resort's roads, on the same amber board. Only today has live roads.
function renderRoads() {
  const box = $('t_roads'), r = shownRow();
  fill(box, );
  if (!r || TD.date !== today) return;
  const tr = r.traffic || {}, al = (tr.cotrip && tr.cotrip.alerts) || [];
  const now = al.filter(a => a.status !== 'later');
  const lines = [];
  if (tr.waze) lines.push(h('li', {}, `Waze right now: ${hm(tr.waze.minutes)}${tr.waze.route ? ' via ' + tr.waze.route : ''}`));
  for (const a of now.slice(0, 3)) {
    const road = [a.road, a.direction].filter(Boolean).join(' ');
    const what = a.what ? a.what.charAt(0).toLowerCase() + a.what.slice(1) : (a.kind || '').toLowerCase();
    lines.push(h('li', {}, `${road}${a.where ? ', ' + a.where : ''}: ${what} `, h('span', {}, `${a.when || ''}${a.status === 'soon' ? ' (soon)' : ''}`)));
  }
  if (lines.length) {
    box.append(h('div', { class: 'vms list', role: 'status' }, h('ul', {}, lines),
      now.length > 3 ? h('p', {}, `+${now.length - 3} more on ${(tr.roads || []).join(', ') || 'the way'}`) : null));
  } else if (tr.cotrip && tr.cotrip.configured) {
    box.append(h('p', { class: 'fine' }, `No CDOT alerts on ${(tr.roads || []).join(', ') || 'the way'} right now.`));
  } else {
    box.append(h('p', { class: 'fine' }, 'For live CDOT incidents, chain laws and closures here, add a free COtrip key in the add-on Configuration tab.'));
  }
}

function renderAlerts() {
  const al = (TD.out && TD.out.alerts) || [];
  fill($('t_alerts'), al.length ? h('div', { class: 'panel alerts' },
    h('h3', {}, 'Powder alerts'),
    h('ul', { class: 'plain' }, al.map(x => h('li', {}, h('b', {}, x.resort), `: ${x.snow_in}″ from ${dayName(x.first_day, true)}`)))) : '');
}

/* ---------- Why this resort: the score, part by part ---------- */
const PARTS = [['snow', 'Fresh snow', 40], ['wind', 'Wind', 15], ['temp', 'Temperature', 10], ['crowd', 'Crowds', 15], ['drive', 'Drive', 20]];
const LEARN_PARTS = [['runs', 'Open greens and blues', 10], ['share', 'Easy terrain share', 5], ['surface', 'Snow surface', 5], ['wind', 'Calm', 2.5], ['light', 'Light', 2.5]];
function crowdNote(date, pts) {
  const w = new Date(date + 'T12:00').getDay();
  if (w === 0 || w === 6) return 'weekend';
  if (pts === 0) return 'ski holiday';
  return w === 5 ? 'Friday' : 'midweek';
}
// Whole points, or tenths for the small learning parts (worth 5 or less)
const ptsText = (pts, max) => max <= 5 ? String(Math.round(pts * 10) / 10) : String(Math.round(pts));
function meter(label, pts, max, note) {
  const pct = Math.max(0, Math.min(100, pts / max * 100));
  return h('div', { class: 'why' },
    h('div', { class: 'why__top' }, h('span', { class: 'why__label' }, label, note ? h('span', { class: 'why__note' }, note) : null),
      h('span', { class: 'why__pts ds-num' }, ptsText(pts, max), h('span', {}, ` / ${max}`))),
    h('div', { class: 'ds-meter', role: 'img', 'aria-label': `${label}: ${ptsText(pts, max)} of ${max} points` }, h('i', { style: { width: pct + '%' } })));
}
function renderWhy() {
  const box = $('t_why'), r = shownRow();
  if (!r) { fill(box, h('h3', {}, 'Why this resort'), h('p', { class: 'dim' }, 'No ranking for this day.')); return; }
  const p = r.parts, notes = {
    snow: `${ip(r.fresh_in)} fresh`, wind: `gusts ${Math.round(r.gust_mph)} mph`,
    temp: `${Math.round(r.tmax_f)}° / ${Math.round(r.tmin_f)}°F`, crowd: crowdNote(TD.date, p.crowd), drive: hrs(r.leave.drive_min) };
  const kids = [h('div', { class: 'why__head' }, h('h3', {}, `Why ${r.resort}`),
    h('span', { class: 'why__score' }, h('b', {}, String(Math.round(r.score))), ' of 100'))];
  if (r.not_open) kids.push(h('p', { class: 'dim' }, 'Not open for the season yet, so it never ranks first.'));
  kids.push(...PARTS.map(([k, label, max]) => meter(label, p[k] || 0, max, notes[k])));
  if (p.learning) {
    kids.push(h('h4', { class: 'why__sub' }, 'Skis day: learning'),
      h('p', { class: 'fine' }, 'On a skis day the five above count for 75 of the 100 points, and these for the other 25.'));
    kids.push(...LEARN_PARTS.map(([k, label, max]) => meter(label, p.learning[k] || 0, max)));
  }
  fill(box, ...kids);
}

/* ---------- On the mountain ---------- */
function renderMountain() {
  const box = $('t_mountain'), r = shownRow();
  if (!r) { fill(box, ); return; }
  const live = r.live || {}, sp = r.snowpack;
  const frac = (o, n) => (o != null && n != null ? `${o} of ${n}` : null);
  const lines = [
    ['Lifts open', frac(live.lifts_open, live.lifts_total)],
    ['Trails open', frac(live.trails_open, live.trails_total)],
    ['Greens and blues', r.learner ? learnerShort(r.learner) : null],
    ['Base', live.base_in != null ? ip(live.base_in) : sp ? `${ip(sp.depth_in)} (SNOTEL)` : null],
    ['Last 24 hours', live.new_24h_in != null ? ip(live.new_24h_in) : null],
    ['Conditions', live.conditions || null],
  ].filter(([, v]) => v != null && v !== '');
  const feel = [r.surface === 'firm' ? 'Firm, icy snow all day after a thaw and a hard freeze.' : r.surface === 'softens' ? 'Firm first thing, softer by midday.' : null,
    r.flat_light ? 'Flat light under thick cloud: bring a low-light lens.' : null].filter(Boolean);
  fill(box, h('h3', {}, 'On the mountain'),
    r.not_open ? h('p', { class: 'dim' }, 'Not open for the season yet.') : null,
    lines.length ? h('dl', { class: 'ledger' }, lines.map(([k, v]) => h('div', {}, h('dt', {}, k), h('dd', {}, v))))
      : h('p', { class: 'dim' }, 'No live report from the resort right now.'),
    feel.map(f => h('p', { class: 'feel' }, f)),
    TD.date !== today && lines.length ? h('p', { class: 'fine' }, 'Lifts and trails are what’s open today; the snow is the forecast for the day.') : null,
    h('p', { class: 'more' }, h('a', { href: `#resort/${r.id}` }, 'Trail map, webcams and the 15-day forecast')));
}
const learnerShort = t => t.estimated ? `about ${t.open} (estimated)` : `${t.open}${t.of ? ' of ' + t.of : ''}${t.open ? `, ${t.groomed} groomed` : ''}`;

/* ---------- What to bring ---------- */
function renderBring() {
  const box = $('t_bring'), r = shownRow();
  if (!r || !r.gear) { fill(box, ); return; }
  const g = r.gear;
  fill(box, h('h3', {}, 'What to bring'),
    h('p', { class: 'dim' }, `Feels like ${g.feels_like_f}°F on the hill.`),
    h('ul', { class: 'bring' }, g.wear.map(x => h('li', {}, x))),
    g.notes.length ? h('ul', { class: 'bring also' }, g.notes.map(x => h('li', {}, x))) : null,
    h('p', { class: 'fine' }, '“I’m going” puts the packing list on your Home Assistant to-do list.'));
}

/* ---------- Getting there ---------- */
function renderGetting() {
  const box = $('t_getting'), r = shownRow();
  if (!r) { fill(box, ); return; }
  const l = r.leave, kids = [h('h3', {}, 'Getting there')];
  if (l.reason === 'traffic') {
    kids.push(h('p', {}, 'Be on I-70 by ', h('b', {}, t12(l.on_i70_by)), `, ahead of the ${l.powder ? 'powder-day ' : ''}rush, and you’re there about ${t12(l.arrive_at)}.`));
    if (l.if_later) kids.push(h('p', { class: 'dim' }, `Leave at 7:00am instead and it’s about ${hm(l.if_later.drive_min)}.`));
  } else {
    kids.push(h('p', {}, `That gets you on the lifts by ${t12(SET.arrive_by)}. Drive about ${hm(l.drive_min)}.`));
  }
  if (l.home) kids.push(h('p', { class: 'dim' }, `Heading home: leave before ${t12(l.home.leave_before)} or after ${t12(l.home.or_after)}. At 3pm it’s about ${hm(l.home.drive_min_at_3pm)}.`));
  if ((r.transit || []).length) kids.push(h('ul', { class: 'plain transit' }, r.transit.map(x =>
    h('li', {}, h('a', { href: x.url, target: '_blank', rel: 'noopener' }, x.name), h('span', { class: 'dim' }, ': ' + x.note)))));
  fill(box, ...kids);
}

/* ---------- Every resort that day ---------- */
function renderCompare() {
  const box = $('t_compare');
  const d = dayOut();
  const head = h('div', { class: 'row spread' }, h('h2', { class: 'legend-h' }, `All resorts ${d ? (d.date === today ? 'today' : dayName(d.date, true)) : ''}`),
    h('span', { class: 'fine' }, 'Tap one to see it above'));
  if (!TD.rows) { fill(box, head, h('p', { class: 'dim' }, 'Ranking the resorts…')); return; }
  const shown = shownRow(), skis = $('skis').checked;
  const rows = TD.rows.map(r => r.error
    ? h('li', { class: 'cmp cmp--err' }, h('span', { class: 'cmp__name' }, r.resort), h('span', { class: 'fine' }, r.error))
    : h('li', {}, h('button', {
        type: 'button', class: ['cmp', r.not_open && 'cmp--closed', shown && r.id === shown.id && 'on'],
        'aria-pressed': String(!!(shown && r.id === shown.id)), onclick: () => pickResort(r.id) },
      h('span', { class: 'cmp__name' }, r.resort,
        h('span', { class: 'cmp__meta' }, r.not_open ? 'not open yet'
          : [skis && r.learner ? learnerText(r.learner) : '', r.surface === 'firm' ? 'firm all day' : '', r.flat_light ? 'flat light' : ''].filter(Boolean).join(' · ') || `${Math.round(r.tmax_f)}°F, gusts ${Math.round(r.gust_mph)}`)),
      h('span', { class: 'cmp__fresh ds-num' }, ip(r.fresh_in)),
      h('span', { class: 'cmp__leave ds-num' }, t12(r.leave.leave_at), h('small', {}, hrs(r.leave.drive_min))),
      h('span', { class: 'cmp__score' }, r.not_open ? '–' : String(Math.round(r.score)),
        r.not_open ? null : h('span', { class: 'ds-meter' }, h('i', { style: { width: Math.max(0, Math.min(100, r.score)) + '%' } }))))));
  fill(box, head,
    h('div', { class: 'cmp cmp--head', 'aria-hidden': 'true' }, h('span', {}, 'Resort'), h('span', { class: 'cmp__fresh' }, 'Fresh'),
      h('span', { class: 'cmp__leave' }, 'Leave'), h('span', { class: 'cmp__score' }, 'Score')),
    h('ul', { class: 'cmplist' }, rows));
}
