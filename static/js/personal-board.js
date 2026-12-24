/* بوردِ فضای شخصی (/personal/) — API: personal/board.py
   ستون‌ها (به همین ترتیب):
     day    = امروز، ساعت‌به‌ساعت (planned_date + planned_time + estimate_minutes): کار را روی یک ساعت بینداز،
              لبهٔ پایینِ بلوک را بکش تا مدتش عوض شود، ‹ › برای برنامه‌ریزیِ روزهای دیگر.
     doing  = در حال انجام (status=doing) · todo = برای انجام (personal_lane خالی)
     کارِ مانده از روزهای قبل (برای انجام/آینده/سفارشی با تاریخِ گذشته) ستونِ جدا ندارد: گروهِ قرمزِ کوچک بالای
     «در حال انجام» است (laneOf='late')؛ فقط مبدأِ درگ است. اگر «در حال انجام» پنهان باشد بالای «برای انجام» می‌آید.
     future = آینده · idea = ایده · c<id> = ستون‌های سفارشیِ خودِ کاربر (PersonalColumn؛ «＋ ستون جدید»)
   کارِ امروز فقط در ستونِ «امروز» است (تکراری نمی‌شود)، جز «در حال انجام».
   کلیک روی کارت/بلوک = مودالِ اصلیِ تسک (openTask)؛ چک‌باکس = همان .st-check سراسریِ tasks.js.
   افزودن: «＋ کار جدید» بالای هر ستون؛ ‎@پروژه و ‎1:30 / ‎45د / ‎2ساعت از متن خوانده می‌شود؛ چند خط = چند کار.
   ‎/personal/?add=1 (میان‌برِ PWA) و کلیدِ N افزودنِ «برای انجام» را باز می‌کنند. */
(() => {
  'use strict';
  const root = document.getElementById('my-board');
  if (!root) return;
  const API = '/personal/api/board/';
  const $ = (s) => root.querySelector(s);
  const FA = '۰۱۲۳۴۵۶۷۸۹';
  const fa = (v) => String(v).replace(/\d/g, (d) => FA[d]);
  const en = (v) => String(v).replace(/[۰-۹]/g, (d) => FA.indexOf(d));
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const icon = (n) => (window.App && App.icon ? App.icon(n) : '');
  const pad = (n) => String(n).padStart(2, '0');
  const clock = (m) => `${pad(Math.floor(m / 60))}:${pad(m % 60)}`;
  const toMin = (t) => (t ? +t.slice(0, 2) * 60 + +t.slice(3, 5) : 480);
  const dur = (t) => t.minutes || 60;
  const hm = (m) => fa(`${Math.floor(m / 60)}:${pad(m % 60)}`);
  // مدتِ تخمین (نه ساعتِ روز): «۴۵ د»، «۲ س»، «۱ س ۳۰ د»
  const est = (m) => { const h = Math.floor(m / 60), r = m % 60; return fa([h ? h + ' س' : '', r ? r + ' د' : ''].filter(Boolean).join(' ')); };
  // ساعتِ پیش‌فرضِ مدل ۰۸:۰۰ است؛ کارِ امروزیِ بی‌مدت با همین ساعت یعنی «هنوز ساعت ندارد»
  const unscheduled = (t) => t.time === '08:00' && !t.minutes;
  const norm = (s) => String(s || '').toLowerCase().replace(/[ً-ٰٟ]/g, '').replace(/[‌\s_.\-]+/g, '')
    .replace(/[يئى]/g, 'ی').replace(/ك/g, 'ک').replace(/[أإآ]/g, 'ا').replace(/ؤ/g, 'و').replace(/ة/g, 'ه');
  const addDays = (iso, n) => { const d = new Date(iso + 'T12:00:00Z'); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
  const fmt = (iso, o) => new Intl.DateTimeFormat('fa-IR-u-ca-persian', Object.assign({ timeZone: 'UTC' }, o)).format(new Date(iso + 'T12:00:00Z'));
  const jalaliNum = (iso) => new Intl.DateTimeFormat('fa-IR-u-ca-persian-nu-latn', { timeZone: 'UTC', year: 'numeric', month: '2-digit', day: '2-digit' })
    .format(new Date(iso + 'T12:00:00Z')).replace(/[^\d/]/g, '');
  const nowMin = () => { const d = new Date(); return d.getHours() * 60 + d.getMinutes(); };

  // ساعت‌های کاری (۹ تا ۲۰) بلند، شب و صبحِ زود فشرده؛ ساعتِ فشرده‌ای که کاری در آن هست هم‌اندازهٔ بقیه باز می‌شود
  const HOUR = 52, SMALL = 16, WORK_FROM = 9, WORK_TO = 20, SNAP = 15;
  let HH = [], TOP = [];
  function layoutHours(slots) {
    const used = new Set();
    slots.forEach(([s, e]) => { for (let h = Math.floor(s / 60); h < Math.min(24, Math.ceil(e / 60)); h++) used.add(h); });
    HH = Array.from({ length: 24 }, (_, h) => (h >= WORK_FROM && h < WORK_TO) || used.has(h) ? HOUR : SMALL);
    TOP = HH.reduce((a, h, i) => (a.push(a[i] + h), a), [0]);   // TOP[24] = کلِ ارتفاع
  }
  layoutHours([]);
  const yAt = (m) => { m = Math.max(0, Math.min(1440, m)); const h = Math.min(23, Math.floor(m / 60)); return TOP[h] + (m - h * 60) / 60 * HH[h]; };
  const minAt = (y) => { y = Math.max(0, Math.min(TOP[24], y)); let h = 0; while (h < 23 && TOP[h + 1] <= y) h++; return h * 60 + (y - TOP[h]) / HH[h] * 60; };
  const span = (s, len) => Math.max(22, yAt(s + len) - yAt(s) - 3);
  const FIXED = [
    { k: 'day', label: 'امروز', color: 'primary' },
    { k: 'doing', label: 'در حال انجام', color: 'info' },
    { k: 'todo', label: 'برای انجام', color: 'success' },
    { k: 'future', label: 'آینده', color: 'violet' },
    { k: 'idea', label: 'ایده', color: 'pink' },
  ];
  let data = null, day = null, active = 'day', seq = 0, drag = null, grabY = 0, scrolled = false;
  let addCol = null, addAt = null, addText = '';   // فرمِ افزودنِ بازِ یک ستون

  const T = () => data.today;
  const DONE = { k: 'done', label: 'انجام‌شده', color: 'slate' };   // همیشه آخر، بعد از ستون‌های سفارشی
  // چیدمانِ هر کاربر (data.layout): ترتیب + نام/رنگ/پنهانِ ستون‌های ثابت. کارِ ستونِ پنهان در «برای انجام» دیده می‌شود.
  const LOCKED = ['day', 'todo'];
  const fixedCols = () => FIXED.map((f) => { const o = (data.layout.fixed || {})[f.k] || {}; return { ...f, label: o.title || f.label, color: o.color || f.color, hidden: !!o.hidden, fixed: true }; });
  function allCols() {
    const list = fixedCols().concat((data.columns || []).map((c) => ({ k: c.lane, label: c.title, color: c.color, custom: c })));
    const ord = data.layout.order || [], at = (k) => { const i = ord.indexOf(k); return i < 0 ? 1000 + list.findIndex((c) => c.k === k) : i; };
    return list.sort((a, b) => at(a.k) - at(b.k));
  }
  const cols = () => allCols().filter((c) => !c.hidden).concat([DONE]);
  async function saveLayout(next) {
    const r = await App.fetchJSON('/personal/api/columns/', { method: 'PATCH', body: { layout: next } });
    data.layout = r; render();
  }
  function moveCol(k, dir) {   // dir: -1 = یکی به راست (جلوتر)، +1 = یکی به چپ
    const keys = allCols().filter((c) => !c.hidden).map((c) => c.k), i = keys.indexOf(k), j = i + dir;
    if (i < 0 || j < 0 || j >= keys.length) return;
    [keys[i], keys[j]] = [keys[j], keys[i]];
    const hidden = allCols().filter((c) => c.hidden).map((c) => c.k);
    return saveLayout({ ...data.layout, order: keys.concat(hidden) });
  }
  function laneOf(t) {
    if (t.status === 'doing') return 'doing';
    const l = t.lane && t.lane !== 'todo' ? t.lane : 'todo';
    if (l !== 'idea' && t.date && t.date < T()) return 'late';
    return l;
  }
  function visible(src = data.tasks) {
    const pid = +$('[data-pk-project]').value || 0;
    const q = norm($('[data-pk-search]').value);
    return src.filter((t) => (!pid || t.project === pid) && (!q || norm(t.title + t.project_name).includes(q)));
  }

  // ── کارت ──
  const check = (t) => `<button type="button" class="st-check st-${t.status}" data-id="${t.id}" data-status="${t.status}" aria-label="تکمیل"><svg class="st-chk-ic" viewBox="0 0 448 512" aria-hidden="true"><path fill="currentColor" d="M438.6 105.4c12.5 12.5 12.5 32.8 0 45.3l-256 256c-12.5 12.5-32.8 12.5-45.3 0l-128-128c-12.5-12.5-12.5-32.8 0-45.3s32.8-12.5 45.3 0L160 338.7 393.4 105.4c12.5-12.5 32.8-12.5 45.3 0z"/></svg></button>`;
  const pc = (t) => (t.color ? `rgb(${t.color})` : 'var(--slate)');
  // آواتارِ پروژه کنارِ تیک (لوگو یا حرفِ اول با رنگِ پروژه)؛ پروژهٔ شخصی آواتار ندارد
  const pav = (t) => (t.project_name ? `<span class="pk-pav" style="--pc:${pc(t)}" title="${esc(t.project_name)}">${t.logo ? `<img src="${esc(t.logo)}" alt="">` : esc(t.project_name.trim().charAt(0))}</span>` : '');
  const starsTag = (n) => (n ? `<span class="pk-stars" title="اولویت ${fa(n)} از ۵">${icon('star-solid').repeat(n)}</span>` : '');
  function cardHtml(t, inDay = false, past = false) {   // inDay: داخلِ ستونِ «امروز» برچسبِ «امروز» زائد است
    if (t.done) return doneHtml(t);
    const meta = [];
    if (past) meta.push(`<span class="pk-m is-bad" title="تاریخِ برنامه‌ریزی‌شده">${esc(fmt(t.date, { day: 'numeric', month: 'long' }))} · ${ago(t.date)}</span>`);
    if (t.stars) meta.push(starsTag(t.stars));
    if (t.late) meta.push(`<span class="pk-m is-bad">${icon('alarm')}مهلت گذشته</span>`);
    return `<article class="pk-card${t.stars ? ' s' + t.stars : ''}" data-id="${t.id}" draggable="true" style="--pc:${pc(t)}">${check(t)}${pav(t)}
      <div class="pk-body"><div class="pk-title">${esc(t.title)}</div>${meta.length ? `<div class="pk-meta">${meta.join('')}</div>` : ''}</div></article>`;
  }

  let pastOpen = false;
  function pastHtml(list) {   // مانده از روزهای قبل: برنامه‌ریزی شده بود ولی انجام نشد؛ بیشتر از ۵ تا جمع می‌شود
    if (!list.length) return '';
    const one = (t) => cardHtml(t, false, true), rest = list.slice(5);
    return `<div class="pk-overdue"><h5><span>مانده از روزهای قبل</span><span>${fa(list.length)}</span></h5>${list.slice(0, 5).map(one).join('')}${rest.length
      ? `<details data-past${pastOpen ? ' open' : ''}><summary>${fa(rest.length)} کارِ دیگر</summary>${rest.map(one).join('')}</details>` : ''}</div>`;
  }
  const ago = (iso) => { const n = Math.round((new Date(T() + 'T12:00:00Z') - new Date(iso + 'T12:00:00Z')) / 864e5); return n === 1 ? 'دیروز' : `${fa(n)} روز پیش`; };

  function doneHtml(t) {   // «انجام‌شده»: خطِ نازک روی عنوان، فقط پروژه + روزِ انجام؛ درگ‌نشدنی (تیک = برگرداندن)
    const meta = [];
    if (t.done_label) meta.push(`<span class="pk-m">${icon('check')}${esc(t.done_label)}</span>`);
    return `<article class="pk-card is-done" data-id="${t.id}" style="--pc:${pc(t)}">${check(t)}${pav(t)}
      <div class="pk-body"><div class="pk-title">${esc(t.title)}</div>${meta.length ? `<div class="pk-meta">${meta.join('')}</div>` : ''}</div></article>`;
  }

  // ── افزودنِ درونِ ستون ──
  function addHtml(k) {
    if (k === 'done') return '';
    if (addCol !== k) return `<button type="button" class="pk-addbtn" data-add="${k}">${icon('plus')} کار جدید</button>`;
    const ph = k === 'day' ? `کار برای ساعتِ ${fa(clock(addAt ?? nextFree() ?? 540))}…` : 'عنوانِ کار… (Enter)';
    return `<form class="pk-addf" data-addf="${k}" autocomplete="off">
      <textarea rows="2" data-addtext placeholder="${ph}" title="‎@پروژه = پروژه · ‎1:30 یا ‎45د = مدت · هر خط یک کار">${esc(addText)}</textarea>
      <div class="pk-addf-hint" data-addhint>${hintHtml(addText)}</div>
      <div class="pk-addf-b"><button type="submit" class="btn btn-p btn-sm">افزودن</button><button type="button" class="btn btn-sm" data-add-cancel>انصراف</button>
      <button type="button" class="pk-addf-more" data-add-more>فرم کامل</button></div></form>`;
  }

  // ── امروز (ساعت‌به‌ساعت) ──
  function dayBody(list) {
    const loose = list.filter((t) => t.date === day && unscheduled(t)).sort(byOrder);
    const slots = list.filter((t) => t.date === day && !unscheduled(t)).sort((a, b) => toMin(a.time) - toMin(b.time) || dur(b) - dur(a));
    layoutHours(slots.map((t) => [toMin(t.time), toMin(t.time) + dur(t)]));
    const tracks = [];
    const placed = slots.map((t) => {
      const s = toMin(t.time), e = s + dur(t);
      let k = tracks.findIndex((end) => end <= s);
      if (k < 0) k = tracks.length;
      tracks[k] = e;
      return { t, s, e, k };
    });
    placed.forEach((p) => { p.n = Math.max(...placed.filter((q) => q.s < p.e && p.s < q.e).map((q) => q.k)) + 1; });
    const hours = Array.from({ length: 24 }, (_, h) => `<div class="pk-hr${HH[h] < HOUR ? ' is-sm' : ''}" data-hour="${h}" style="top:${TOP[h]}px;height:${HH[h]}px"><span>${fa(pad(h))}:۰۰</span>${HH[h] < HOUR ? '' : `<em>${fa(pad(h))}:۳۰</em>`}</div>`).join('');
    const blocks = placed.map(({ t, s, k, n }) => {
      const h = span(s, dur(t));
      // ستونِ ساعت سمتِ راست (۴۶px)، بلوک‌ها کنارش
      const pos = `inset-inline-start:46px;width:calc(100% - 49px);z-index:${2 + k}`;   // هر کار یک ردیفِ کامل؛ فقط ارتفاع با مدت عوض می‌شود
      return `<div class="pk-blk${t.status === 'doing' ? ' is-doing' : ''}${h < 44 ? ' is-short' : ''}${h < 30 ? ' is-tiny' : ''}" data-id="${t.id}" draggable="true" title="${esc(t.title)}" style="top:${yAt(s) + 1}px;height:${h}px;${pos};--pc:${pc(t)}">
        <b>${esc(t.title)}</b><small>${fa(clock(s))} تا ${fa(clock(Math.min(1440, s + dur(t))))} · ${est(dur(t))}</small><i class="pk-rs pk-rs-top" title="بکش تا شروع عوض شود"></i><i class="pk-rs" title="بکش تا مدت عوض شود"></i></div>`;
    }).join('');
    // «بدون ساعت» همیشه هست (خالی‌اش فقط هنگامِ درگ دیده می‌شود) تا بشود کار را بی‌ساعت به امروز آورد و جابه‌جا/اولویت‌بندی کرد
    return `<div class="pk-loose${loose.length ? '' : ' is-empty'}"><div class="pk-loose-h">${loose.length ? 'بدون ساعت · بکش تا ترتیب عوض شود یا روی یک ساعت بینداز' : 'این‌جا بینداز = امروز، بدون ساعت'}</div>${loose.map((t) => cardHtml(t, true)).join('')}</div>`
      + `<div class="pk-list pk-day-scroll"><div class="pk-tl" style="height:${TOP[24]}px">${hours}${day === T() ? `<div class="pk-now" style="top:${yAt(nowMin())}px"></div>` : ''}${blocks}</div></div>`;
  }
  function dayHead(list) {
    const total = list.filter((t) => t.date === day && !unscheduled(t)).reduce((a, t) => a + dur(t), 0);
    const name = day === T() ? 'امروز' : day === addDays(T(), 1) ? 'فردا' : fmt(day, { weekday: 'long' });
    return `<header class="pk-col-h"><b>${esc(name)}</b><small>${esc(fmt(day, { day: 'numeric', month: 'long' }))}${total ? ' · ' + est(total) + ' برنامه' : ''}</small>
      <span class="pk-nav"><button type="button" data-step="-1" title="روزِ قبل">‹</button>${day !== T() ? '<button type="button" data-step="0">امروز</button>' : ''}<button type="button" data-step="1" title="روزِ بعد">›</button></span></header>`;
  }

  // ترتیب: کارِ بی‌ترتیب (تازه) بالا با ترتیبِ پیش‌فرض (تاریخ، بعد جدیدتر)؛ بعد ترتیبِ دستیِ کاربر (درگ)
  const byOrder = (a, b) => (a.order ?? -1) - (b.order ?? -1) || (a.date || '9999').localeCompare(b.date || '9999') || b.id - a.id;
  // «برای انجام» و «در حال انجام»: پیش‌فرض اولویت (ستارهٔ بیشتر بالا)، داخلِ هر اولویت به ترتیبِ ورود (قدیمی‌تر بالا).
  // ترتیبِ دستی (درگ) نگه داشته می‌شود؛ کارِ بی‌ترتیب (تازه یا اولویتِ عوض‌شده) بالای اولین کارتِ کم‌اولویت‌ترش می‌نشیند.
  function byPriority(g) {
    const fresh = g.filter((t) => t.order == null).sort((a, b) => (b.stars || 0) - (a.stars || 0) || a.id - b.id);
    const out = g.filter((t) => t.order != null).sort((a, b) => a.order - b.order);
    fresh.forEach((t) => {
      const i = out.findIndex((x) => (x.stars || 0) < (t.stars || 0) || ((x.stars || 0) === (t.stars || 0) && x.order == null && x.id > t.id));
      out.splice(i < 0 ? out.length : i, 0, t);
    });
    return out;
  }
  function render() {
    if (!data) return;
    const list = visible(), all = cols();
    const groups = Object.fromEntries(all.map((c) => [c.k, []]));
    const past = [], pastIn = all.some((c) => c.k === 'doing') ? 'doing' : 'todo';
    list.forEach((t) => {
      const l = laneOf(t);
      if (l !== 'doing' && t.date === T()) return;
      if (l === 'late') return past.push(t);
      (groups[l] || groups.todo).push(t);
    });
    Object.entries(groups).forEach(([k, g]) => { if (k === 'todo' || k === 'doing') groups[k] = byPriority(g); else if (k !== 'done') g.sort(byOrder); });
    past.sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : byOrder(a, b)));   // تازه‌ترین جامانده بالا
    const total = (k) => groups[k].length + (k === pastIn ? past.length : 0);
    groups.day = list.filter((t) => t.date === day);
    groups.done = visible(data.done || []);   // سرور مرتب کرده: آخرین انجام‌شده اول
    $('[data-pk-count]').textContent = fa(list.length);
    if (!all.some((c) => c.k === active)) active = 'day';

    $('[data-pk-tabs]').innerHTML = all.map((c) => `<button type="button" data-tab="${c.k}" class="${c.k === active ? 'on' : ''}" style="--c:var(--${c.color})">${esc(c.label)}<span>${fa(total(c.k))}</span></button>`).join('')
      + `<button type="button" class="pk-tab-add" data-col-new title="ستون جدید">${icon('plus')}</button>`;
    const box = $('[data-pk-cols]');
    const keep = box.querySelector('.pk-day-scroll')?.scrollTop;
    const focusAdd = document.activeElement && document.activeElement.matches('[data-addtext]');
    box.style.setProperty('--pk-n', all.length);
    box.innerHTML = all.map((c) => {
      const on = c.k === active ? ' on' : '';
      const head = c.k === 'day' ? dayHead(list)
        : `<header class="pk-col-h"><b>${esc(c.label)}</b><span class="pk-count">${fa(total(c.k))}</span>
           ${c.k !== 'done' ? `<button type="button" class="pk-col-menu" data-col-edit="${c.k}" title="ویرایش / جابه‌جاییِ ستون">${icon('more')}</button>` : ''}</header>`;
      const body = c.k === 'day' ? dayBody(list)
        : (c.k === pastIn ? pastHtml(past) : '') + `<div class="pk-list">${groups[c.k].map((t) => cardHtml(t)).join('') || (c.k === pastIn && past.length ? '' : '<p class="pk-empty">خالی</p>')}</div>`;
      return `<section class="pk-col pk-col-${c.custom ? 'custom' : c.k}${on}" data-col="${c.k}" style="--c:var(--${c.color})">${head}${addHtml(c.k)}${body}</section>`;
    }).join('') + `<button type="button" class="pk-col-new" data-col-new>${icon('plus')} ستون جدید</button>`;
    const sc = box.querySelector('.pk-day-scroll');
    if (sc) sc.scrollTop = keep != null && scrolled ? keep : Math.max(0, yAt(Math.max(WORK_FROM * 60, day === T() ? nowMin() : 0) - 60));
    scrolled = true;
    if (addCol) { const ta = box.querySelector('[data-addtext]'); if (ta && (focusAdd || !ta.dataset.seen)) { ta.dataset.seen = 1; ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length); } }
  }

  // ── داده ──
  async function load() {
    const n = ++seq;
    try {
      // اولین بار: دادهٔ داخلِ HTML (#pk-initial، personal/board.payload) — بدونِ درخواستِ دوم
      const pre = document.getElementById('pk-initial');
      const next = pre ? JSON.parse(pre.textContent) : await App.fetchJSON(API);
      if (pre) pre.remove();
      if (n !== seq) return;
      const first = !data;
      data = next;
      if (first) { day = data.today; init(); }
      render();
    } catch (_) { if (!data) $('[data-pk-cols]').innerHTML = '<div class="pk-loading">دریافتِ کارها ناموفق بود.</div>'; }
  }
  const refreshCal = () => { if (window.Calendar && Calendar.any && Calendar.any()) Calendar.refreshAll(); };
  function upsert(c) { const i = data.tasks.findIndex((t) => t.id === c.id); if (i >= 0) data.tasks[i] = c; else data.tasks.unshift(c); }
  let chain = Promise.resolve();
  function patch(t, fields) {
    // خوش‌بینانه: فوراً نشان بده، بعد سرور (پشتِ سرِ هم تا version قاطی نشود)؛ خطا → بارگذاریِ دوباره
    if ('date' in fields) t.date = fields.date;
    if (fields.time) t.time = fields.time;
    if (fields.minutes) t.minutes = fields.minutes;
    if (fields.unschedule) { t.time = '08:00'; t.minutes = 0; }
    if (fields.lane === 'doing') t.status = 'doing';
    else if (fields.lane) { t.status = 'todo'; t.lane = fields.lane; }
    render();
    chain = chain.then(async () => {
      const cur = data.tasks.find((x) => x.id === t.id);
      try { upsert(await App.fetchJSON(API, { method: 'PATCH', body: Object.assign({ id: t.id, version: cur ? cur.version : t.version }, fields) })); render(); refreshCal(); }
      catch (_) { await load(); }
    });
  }
  async function markDone(t) {   // انداختن روی «انجام‌شده» = تکمیل (همان API ِ چک‌باکس؛ بازبینی‌دار → در انتظارِ بازبینی)
    data.tasks = data.tasks.filter((x) => x.id !== t.id);
    (data.done = data.done || []).unshift(Object.assign({}, t, { done: true, status: 'done', done_label: '' }));
    render();
    try { await App.fetchJSON(`/tasks/api/${t.id}/status/`, { method: 'PATCH', body: { status: 'done' } }); } catch (_) {}
    await load(); refreshCal();
  }
  function dropOnLane(t, lane) {
    if (laneOf(t) === lane && t.date !== T()) return;
    const f = { lane };
    if (t.date && t.date <= T() && !t.recurring) f.date = null;   // وگرنه دوباره «عقب‌افتاده»/امروزی می‌شود
    patch(t, f);
  }

  // ── افزودن ──
  // @پروژه: نام یا دامنه، بی‌اعتنا به فاصله/نیم‌فاصله/ی‌ک عربی، با تحملِ یکی‌دو حرف غلط یا ناقص
  const lev = (a, b) => {
    const d = Array.from({ length: b.length + 1 }, (_, j) => j);
    for (let i = 1; i <= a.length; i++) {
      let prev = d[0]; d[0] = i;
      for (let j = 1; j <= b.length; j++) { const t = d[j]; d[j] = Math.min(d[j] + 1, d[j - 1] + 1, prev + (a[i - 1] === b[j - 1] ? 0 : 1)); prev = t; }
    }
    return d[b.length];
  };
  function scoreName(key, n) {
    if (!n || !key) return 0;
    if (n === key) return 100;
    if (n.startsWith(key)) return 70 + 20 * key.length / n.length;
    if (key.length >= 3 && n.includes(key)) return 55 + 10 * key.length / n.length;
    const tol = key.length <= 3 ? 0 : key.length <= 6 ? 1 : 2;   // غلطِ تایپی: با کلِ نام یا ابتدای هم‌طولش
    const full = lev(key, n), pre = lev(key, n.slice(0, key.length)), dist = Math.min(full, pre);
    return dist <= tol ? 50 - dist * 10 - (full > pre ? 3 : 0) + 10 * Math.min(key.length, n.length) / Math.max(key.length, n.length) : 0;
  }
  function findProject(token) {
    const key = norm(token);
    if (!key) return null;
    let best = null, top = 0;
    for (const p of data.projects.filter((x) => x[2])) {
      const dom = norm(String(p[3] || '').replace(/^https?:\/\//, '').replace(/^www\./, '').split('/')[0].replace(/\.[a-z.]+$/, ''));
      const sc = Math.max(scoreName(key, norm(p[1])), scoreName(key, dom) - 1);
      if (sc > top) { top = sc; best = p; }
    }
    return best ? { p: best, score: top } : null;
  }
  function hintHtml(text) {   // پیش‌نمایشِ زندهٔ تشخیص: کاربر قبل از Enter می‌بیند چه پروژه/مدتی گرفته شد
    const ls = String(text || '').split('\n').map((l) => l.trim()).filter(Boolean).map(parseLine).filter((x) => x.title || x.project || x.minutes);
    if (!ls.length) return '<span>‎@پروژه · ‎1:30 یا ‎45د = مدت · هر خط یک کار</span>';
    if (ls.length > 1) return `<span>${fa(ls.length)} کار</span>`;
    const l = ls[0], bits = [];
    bits.push(l.project ? `<b class="pk-tag pk-tag-p" style="--pc:${esc(l.project[4] || 'var(--primary)')}">${esc(l.project[1])}</b>` : '');
    if (l.minutes) bits.push(`<b class="pk-tag">${est(l.minutes)}</b>`);
    if (/@/.test(text) && !l.project) bits.push('<span class="pk-hint-bad">پروژه پیدا نشد</span>');
    return bits.join('') || '<span>بدونِ پروژه · در پروژهٔ پیش‌فرض</span>';
  }
  function parseLine(line) {
    const words = line.split(/\s+/).filter(Boolean), keep = [];
    let project = null, minutes = 0;
    for (let i = 0; i < words.length; i++) {
      const w = words[i], e = en(w), nx = en(words[i + 1] || '');
      let m;
      if (!project && w.startsWith('@')) {   // نامِ چندکلمه‌ای: تا ۴ کلمهٔ بعد را هم امتحان کن، بهترین را بردار
        let best = null, used = 0;
        for (let n = 1; n <= 4 && i + n - 1 < words.length; n++) {
          if (n > 1 && (words[i + n - 1].startsWith('@') || /^[\d۰-۹]/.test(words[i + n - 1]))) break;
          const f = findProject(words.slice(i, i + n).join(' ').slice(1));
          if (f && (!best || f.score > best.score || (f.score === best.score && n > 1 && f.score >= 90))) { best = f; used = n; }
        }
        if (best) { project = best.p; i += used - 1; continue; }
      }
      if (!minutes && (m = e.match(/^(\d{1,2}):(\d{2})$/))) { minutes = +m[1] * 60 + +m[2]; continue; }
      if (!minutes && (m = e.match(/^(\d+(?:\.\d+)?)(ساعت|h)$/))) { minutes = Math.round(+m[1] * 60); continue; }
      if (!minutes && (m = e.match(/^(\d+)(دقیقه|د|m|min)$/))) { minutes = +m[1]; continue; }
      if (!minutes && /^\d+(\.\d+)?$/.test(e) && /^(ساعت|دقیقه)$/.test(nx)) { minutes = Math.round(+e * (nx === 'ساعت' ? 60 : 1)); i++; continue; }
      keep.push(w);
    }
    return { title: keep.join(' '), project, minutes: minutes > 0 && minutes <= 1440 ? minutes : 0 };
  }
  const defaultProject = () => +$('[data-pk-project]').value || data.personal;
  // برنامهٔ روز هم‌پوشانی ندارد: هر جاگذاری/تغییرِ مدت به نزدیک‌ترین جای خالی می‌رود (یا رد می‌شود)
  const busyOf = (skip) => data.tasks.filter((t) => t.id !== skip && t.date === day && !unscheduled(t)).map((t) => [toMin(t.time), toMin(t.time) + dur(t)]);
  function fitAt(m, len, skip) {
    const busy = busyOf(skip), free = (x) => x >= 0 && x + len <= 1440 && !busy.some(([s, e]) => x < e && s < x + len);
    m = Math.max(0, Math.min(1440 - len, m));
    for (let d = 0; d <= 1440; d += SNAP) { if (free(m + d)) return m + d; if (d && free(m - d)) return m - d; }
    return null;
  }
  const maxLen = (s, skip) => Math.min(1440, ...busyOf(skip).filter(([b]) => b >= s).map(([b]) => b)) - s;
  const nextFree = (len = 60) => fitAt(day === T() ? Math.ceil(nowMin() / SNAP) * SNAP : 540, len);
  const noRoom = () => App.toast('این روز برای این مدت جای خالی ندارد', 'err');
  function openAdd(k, at) { addCol = k; addAt = at ?? null; addText = ''; setActive(k); render(); }
  function closeAdd() { addCol = null; addAt = null; addText = ''; render(); }
  async function submitAdd(form) {
    const ta = form.querySelector('[data-addtext]');
    const ls = ta.value.split('\n').map((l) => l.trim()).filter(Boolean).map(parseLine).filter((x) => x.title);
    if (!ls.length) { ta.focus(); return; }
    const k = form.dataset.addf;
    form.classList.add('is-busy');
    let ok = 0;
    for (const l of ls) {
      const body = { title: l.title, project: l.project ? l.project[0] : defaultProject(), owner: data.owner, key: crypto.randomUUID() };
      if (k === 'day') {
        const len = l.minutes || 60, at = addAt != null ? fitAt(addAt, len) : nextFree(len);
        addAt = null;
        if (at == null) { noRoom(); continue; }
        body.date = day; body.time = clock(at); body.minutes = len;
      }
      else {
        if (k === 'doing') body.lane = 'doing'; else if (k !== 'todo') body.lane = k;
        if (l.minutes) body.minutes = l.minutes;
      }
      try {
        const r = await App.fetchJSON('/personal/api/capture/', { method: 'POST', body });
        if (r.task) {
          upsert(r.task);
          if (k === 'doing' && r.task.status !== 'doing') patch(data.tasks.find((x) => x.id === r.task.id), { lane: 'doing' });
        }
        ok++;
      } catch (_) { break; }
    }
    addText = ta.value.split('\n').filter((x) => x.trim()).slice(ok).join('\n');
    form.classList.remove('is-busy');
    if (ok) { App.toast(ok > 1 ? `${fa(ok)} کار ثبت شد` : 'ثبت شد', 'ok'); refreshCal(); }
    render();
  }
  function setActive(k) {
    active = k;
    root.querySelectorAll('[data-tab]').forEach((b) => b.classList.toggle('on', b.dataset.tab === k));
    root.querySelectorAll('[data-col]').forEach((s) => s.classList.toggle('on', s.dataset.col === k));
  }
  function init() {
    $('[data-pk-project]').insertAdjacentHTML('beforeend', data.projects.filter((p) => p[2]).map(([id, n]) =>
      `<option value="${id}">${esc(id === data.personal ? 'شخصی' : n)}</option>`).join(''));
    if (new URLSearchParams(location.search).has('add')) { addCol = 'todo'; active = 'todo'; setTimeout(() => $('[data-addf]')?.scrollIntoView({ block: 'center' }), 60); }
  }

  // ── ستونِ سفارشی (افزودن/ویرایش/حذف) ──
  // ویرایشِ ستون (سفارشی یا ثابت): نام، رنگ، جابه‌جایی، حذف (ثابت = پنهان، قابلِ بازگرداندن)
  function editColumn(col) {
    const c = col && col.custom, fx = col && col.fixed ? col : null;
    const colors = data.colors || ['violet'];
    const cur = col ? col.color : colors[(data.columns || []).length % colors.length];
    const hidden = !col ? allCols().filter((x) => x.hidden) : [];
    const vis = allCols().filter((x) => !x.hidden), idx = col ? vis.findIndex((x) => x.k === col.k) : -1;
    App.openModal(`<div class="modal-h"><h3>${col ? 'ویرایشِ ستون' : 'ستونِ جدید'}</h3><button type="button" class="x" data-x>×</button></div>
      <div class="modal-b"><label class="pk-ce-l">نام<input class="input" id="pk-ce-title" maxlength="60" value="${esc(col ? col.label : '')}" placeholder="مثلاً: منتظرِ دیگران"></label>
      <div class="pk-ce-l">رنگ<div class="pk-swatches">${colors.map((k) => `<button type="button" data-sw="${k}" class="${k === cur ? 'on' : ''}" style="--c:var(--${k})" aria-label="${k}"></button>`).join('')}</div></div>
      ${col ? `<div class="pk-ce-l">جای ستون<div class="pk-ce-move"><button type="button" class="btn btn-sm" data-mv="-1" ${idx <= 0 ? 'disabled' : ''}>${icon('arrow-right')} جلوتر</button><button type="button" class="btn btn-sm" data-mv="1" ${idx >= vis.length - 1 ? 'disabled' : ''}>عقب‌تر ${icon('arrow-left')}</button></div></div>` : ''}
      ${hidden.length ? `<div class="pk-ce-l">ستون‌های حذف‌شده<div class="pk-ce-move">${hidden.map((h) => `<button type="button" class="btn btn-sm" data-restore="${h.k}">${icon('plus')} ${esc(h.label)}</button>`).join('')}</div></div>` : ''}</div>
      <div class="modal-f">${c || (fx && !LOCKED.includes(fx.k)) ? '<button type="button" class="btn btn-sm pk-ce-del" id="pk-ce-del">حذفِ ستون</button>' : ''}<span style="flex:1"></span>
      <button type="button" class="btn" data-x>انصراف</button><button type="button" class="btn btn-p" id="pk-ce-save">${col ? 'ذخیره' : 'ساختن'}</button></div>`);
    const m = document.getElementById('modal-root');
    let color = cur;
    const inp = m.querySelector('#pk-ce-title'); setTimeout(() => inp.focus(), 30);
    m.querySelectorAll('[data-x]').forEach((b) => (b.onclick = () => App.closeModal()));
    m.querySelectorAll('[data-sw]').forEach((b) => (b.onclick = () => { color = b.dataset.sw; m.querySelectorAll('[data-sw]').forEach((x) => x.classList.toggle('on', x === b)); }));
    const fixedPatch = (k, o) => ({ ...data.layout, fixed: { ...(data.layout.fixed || {}), [k]: { ...((data.layout.fixed || {})[k] || {}), ...o } } });
    m.querySelectorAll('[data-mv]').forEach((b) => (b.onclick = async () => { App.closeModal(); await moveCol(col.k, +b.dataset.mv); }));
    m.querySelectorAll('[data-restore]').forEach((b) => (b.onclick = async () => { App.closeModal(); await saveLayout(fixedPatch(b.dataset.restore, { hidden: false })); }));
    const save = async () => {
      const title = inp.value.trim(); if (!title) { inp.focus(); return; }
      try {
        if (fx) { App.closeModal(); await saveLayout(fixedPatch(fx.k, { title, color })); return; }
        const r = await App.fetchJSON('/personal/api/columns/', { method: c ? 'PATCH' : 'POST', body: c ? { id: c.id, title, color } : { title, color } });
        if (c) Object.assign(c, r); else { data.columns.push(r); active = r.lane; }
        App.closeModal(); render();
      } catch (_) {}
    };
    m.querySelector('#pk-ce-save').onclick = save;
    inp.onkeydown = (e) => { if (e.key === 'Enter') { e.preventDefault(); save(); } };
    const del = m.querySelector('#pk-ce-del');
    if (del) del.onclick = async () => {
      if (!(await App.confirm(`ستونِ «${col.label}» حذف شود؟ کارهایش به «برای انجام» می‌روند.${fx ? ' (از «ستون جدید» قابلِ بازگرداندن است)' : ''}`))) return;
      try {
        if (fx) { App.closeModal(); await saveLayout(fixedPatch(fx.k, { hidden: true })); return; }
        await App.fetchJSON('/personal/api/columns/', { method: 'DELETE', body: { id: c.id } }); App.closeModal(); await load();
      } catch (_) {}
    };
  }


  // ── رویدادها ──
  const filter = $('[data-pk-project]'), search = $('[data-pk-search]');
  filter.onchange = render; search.oninput = render;
  root.addEventListener('submit', (e) => { const f = e.target.closest('[data-addf]'); if (f) { e.preventDefault(); submitAdd(f); } });
  root.addEventListener('input', (e) => { if (e.target.matches('[data-addtext]')) { addText = e.target.value; const h = e.target.form && e.target.form.querySelector('[data-addhint]'); if (h) h.innerHTML = hintHtml(addText); e.target.style.height = 'auto'; e.target.style.height = Math.min(e.target.scrollHeight, 160) + 'px'; } });
  root.addEventListener('keydown', (e) => {
    if (!e.target.matches('[data-addtext]')) return;
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); submitAdd(e.target.form); }
    if (e.key === 'Escape') { e.preventDefault(); closeAdd(); }
  });
  root.addEventListener('click', (e) => {
    const el = e.target;
    const tab = el.closest('[data-tab]'); if (tab) { setActive(tab.dataset.tab); return; }
    if (el.closest('[data-col-new]')) { editColumn(null); return; }
    const ce = el.closest('[data-col-edit]'); if (ce) { e.stopPropagation(); editColumn(allCols().find((c) => c.k === ce.dataset.colEdit)); return; }
    const st = el.closest('[data-step]'); if (st) { day = +st.dataset.step ? addDays(day, +st.dataset.step) : T(); scrolled = false; render(); return; }
    const ad = el.closest('[data-add]'); if (ad) { openAdd(ad.dataset.add); return; }
    if (el.closest('[data-add-cancel]')) { closeAdd(); return; }
    if (el.closest('[data-add-more]')) {
      const f = el.closest('[data-addf]'), l = parseLine((f.querySelector('[data-addtext]').value.split('\n')[0] || '').trim());
      const pid = l.project ? l.project[0] : defaultProject();
      const pre = { title: l.title, project_id: pid };
      if (pid === data.personal && root.dataset.personalType) pre.type_def = +root.dataset.personalType;
      if (f.dataset.addf === 'day') pre.planned_date_fa = jalaliNum(day);
      if (l.minutes) pre.estimate_minutes = l.minutes;
      closeAdd(); if (window.openTask) window.openTask(null, pre);
      return;
    }
    if (el.closest('.pk-rs')) return;
    if (el.closest('.st-check')) {   // ذخیره با هندلرِ سراسریِ tasks.js؛ اگر سرور رد کرد، کارت برمی‌گردد
      const c = el.closest('.pk-card, .pk-blk'); if (c) { c.classList.add('is-checking'); setTimeout(() => c.isConnected && c.classList.remove('is-checking'), 2500); }
      return;
    }
    const item = el.closest('.pk-card, .pk-blk'); if (item) { if (window.openTask) window.openTask(+item.dataset.id); return; }
    const hr = el.closest('.pk-hr');   // کلیک روی ساعتِ خالی = افزودن در همان ساعت (نیمهٔ پایین = :۳۰)
    if (hr) openAdd('day', +hr.dataset.hour * 60 + (HH[+hr.dataset.hour] === HOUR && e.offsetY >= HOUR / 2 && e.target === hr ? 30 : 0));
  });

  // ── درگ‌ودراپ ──
  let ghost = null;
  root.addEventListener('dragstart', (e) => {
    const c = e.target.closest('.pk-card, .pk-blk'); if (!c) return;
    drag = data.tasks.find((x) => x.id === +c.dataset.id); if (!drag) return;
    grabY = c.classList.contains('pk-blk') ? e.clientY - c.getBoundingClientRect().top : 0;
    e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', drag.title);
    requestAnimationFrame(() => { c.classList.add('is-drag'); root.classList.add('is-dragging'); });
  });
  // خطِ جای‌گذاری برای ترتیبِ دستی (ستون‌های عادی + «بدون ساعت»ِ امروز)
  let line = null;
  const dropLine = (lst, y) => {
    if (!line) { line = document.createElement('div'); line.className = 'pk-drop-line'; }
    const cards = [...lst.children].filter((x) => x.matches('.pk-card') && +x.dataset.id !== drag.id);
    const before = cards.find((c) => { const r = c.getBoundingClientRect(); return r.top + r.height / 2 > y; });
    if (before) { if (line.nextSibling !== before) lst.insertBefore(line, before); }
    else if (line.parentNode !== lst || line.nextSibling) lst.appendChild(line);
  };
  const hideLine = () => { if (line) { line.remove(); } };
  const endDrag = () => { drag = null; hideLine(); root.classList.remove('is-dragging'); root.querySelectorAll('.is-drag,.is-over').forEach((x) => x.classList.remove('is-drag', 'is-over')); if (ghost) { ghost.remove(); ghost = null; } };
  function saveOrder(ids) {   // ترتیبِ جدیدِ یک ستون: فوراً در داده، بعد سرور (version عوض نمی‌شود)
    ids.forEach((id, n) => { const t = data.tasks.find((x) => x.id === id); if (t) t.order = n; });
    render();
    chain = chain.then(() => App.fetchJSON('/personal/api/board/order/', { method: 'POST', body: { ids } }).catch(() => load()));
  }
  root.addEventListener('dragend', endDrag);
  const slotAt = (e) => {
    const top = $('.pk-tl').getBoundingClientRect().top;
    return Math.max(0, Math.min(1440 - SNAP, Math.floor(minAt(e.clientY - grabY - top) / SNAP) * SNAP));
  };
  root.addEventListener('toggle', (e) => { if (e.target.matches('[data-past]')) pastOpen = e.target.open; }, true);
  root.addEventListener('dragover', (e) => {
    if (!drag) return;
    const col = e.target.closest('[data-col]'); if (!col) return;
    e.preventDefault();
    root.querySelectorAll('.pk-col.is-over').forEach((x) => x !== col && x.classList.remove('is-over'));
    col.classList.add('is-over');
    const lst = e.target.closest('.pk-loose') || (col.dataset.col !== 'day' && col.dataset.col !== 'done' && col.querySelector('.pk-list'));
    if (lst) dropLine(lst, e.clientY); else hideLine();
    if (col.dataset.col === 'day' && !e.target.closest('.pk-loose')) {
      const m = fitAt(slotAt(e), dur(drag), drag.id), tl = $('.pk-tl');
      if (!ghost) { ghost = document.createElement('div'); ghost.className = 'pk-ghost'; }
      if (ghost.parentNode !== tl) tl.appendChild(ghost);
      ghost.classList.toggle('is-bad', m == null);
      if (m == null) { ghost.textContent = 'جای خالی نیست'; return; }
      ghost.style.top = yAt(m) + 'px'; ghost.style.height = span(m, dur(drag)) + 'px';
      ghost.textContent = `${fa(clock(m))} تا ${fa(clock(Math.min(1440, m + dur(drag))))} · ${est(dur(drag))}`;
    } else if (ghost) { ghost.remove(); ghost = null; }
  });
  root.addEventListener('drop', (e) => {
    if (!drag) return;
    const col = e.target.closest('[data-col]'); if (!col) return;
    e.preventDefault();
    const loose = !!e.target.closest('.pk-loose');
    const t = drag, k = col.dataset.col, m = k === 'day' && !loose ? fitAt(slotAt(e), dur(t), t.id) : 0;
    const lst = line && line.parentNode;
    const ids = lst ? [...lst.children].filter((x) => x === line || (x.matches('.pk-card') && +x.dataset.id !== t.id)).map((x) => (x === line ? t.id : +x.dataset.id)) : null;
    endDrag();
    if (loose) {   // «بدون ساعتِ» امروز: آوردن (بی‌ساعت) + ترتیب
      if (!(t.date === day && unscheduled(t))) {
        const f = { date: day, unschedule: true };
        if (t.status !== 'doing' && laneOf(t) !== 'todo') f.lane = 'todo';
        patch(t, f);
      }
      if (ids) saveOrder(ids);
      return;
    }
    if (k === 'day') {
      if (m == null) return noRoom();
      const f = { date: day, time: clock(m), minutes: dur(t) };
      if (t.status !== 'doing' && laneOf(t) !== 'todo') f.lane = 'todo';
      patch(t, f);
    } else if (k === 'done') markDone(t);
    else {
      dropOnLane(t, k);
      if (ids) saveOrder(ids);
    }
  });

  // تغییرِ مدت با کشیدنِ لبهٔ پایینِ بلوک (موس و لمس)
  root.addEventListener('pointerdown', (e) => {
    const h = e.target.closest('.pk-rs'); if (!h) return;
    e.preventDefault(); e.stopPropagation();
    const blk = h.parentNode, t = data.tasks.find((x) => x.id === +blk.dataset.id), y0 = e.clientY, m0 = dur(t), s0 = toMin(t.time), end = s0 + m0;
    const top = h.classList.contains('pk-rs-top');
    const cap = Math.max(m0, maxLen(s0, t.id));
    const floor = Math.max(0, ...busyOf(t.id).filter(([, b]) => b <= s0).map(([, b]) => b));   // شروعِ زودتر تا پایانِ کارِ قبلی
    let s = s0, m = m0;
    blk.draggable = false; blk.classList.add('is-resize'); h.setPointerCapture(e.pointerId);
    h.onpointermove = (ev) => {
      if (top) {
        s = Math.max(floor, Math.min(end - SNAP, Math.round(minAt(yAt(s0) + ev.clientY - y0) / SNAP) * SNAP));
        m = end - s;
        blk.style.top = yAt(s) + 1 + 'px';
      } else m = Math.max(SNAP, Math.min(cap, Math.round((minAt(yAt(s0 + m0) + ev.clientY - y0) - s0) / SNAP) * SNAP));
      blk.style.height = span(s, m) + 'px';
      const sm = blk.querySelector('small'); if (sm) sm.textContent = `${fa(clock(s))} تا ${fa(clock(s + m))} · ${est(m)}`;
    };
    h.onpointerup = () => { h.onpointermove = h.onpointerup = null; if (s !== s0) patch(t, { time: clock(s), minutes: m }); else if (m !== m0) patch(t, { minutes: m }); else render(); };
    h.onpointercancel = () => { h.onpointermove = h.onpointerup = null; render(); };
  });

  // کلیدِ N یا / = افزودن به «برای انجام»
  document.addEventListener('keydown', (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey || document.querySelector('#modal-root.open') || !data) return;
    const a = document.activeElement;
    if (a && (/^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName) || a.isContentEditable)) return;
    if (e.key === 'n' || e.key === 'N' || e.key === '/' || e.key === 'د') { e.preventDefault(); openAdd('todo'); }
  });

  window.addEventListener('personal:refresh', load);
  document.addEventListener('visibilitychange', () => { if (!document.hidden && !addCol) load(); });
  setInterval(() => { const n = $('.pk-now'); if (n) n.style.top = yAt(nowMin()) + 'px'; }, 60000);
  load();
})();
