/* calendar.js — ماژولِ واحدِ تقویم (صفحهٔ /calendar/ + فضای شخصی + امبدِ تب‌ها).
   روی هر `[data-cal]` سوار می‌شود. فیلتر/ناوبریِ اجاکسی، دکمهٔ +، درگ بین روزها،
   پنلِ «تسک‌های بدون تاریخ» + فیلدِ سریع + درگ از پنل روی روز.
   بعدِ ذخیرهٔ تسک در مودال، `Calendar.refreshAll()` همهٔ تقویم‌ها را بدونِ رفرشِ صفحه نو می‌کند. */
(function () {
  'use strict';
  const instances = [];
  const esc = (v) => (v == null ? '' : String(v)).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;');
  const faNum = (n) => String(n).replace(/[0-9]/g, (x) => '۰۱۲۳۴۵۶۷۸۹'[x]);
  const hrs = (mn) => Math.round(mn / 60 * 10) / 10;

  function av(t) {
    return t.avatar
      ? `<img class="tk-av" src="${t.avatar}" alt="">`
      : `<span class="tk-av" style="background:${t.a_color}">${esc(t.initials || '')}</span>`;
  }
  // آیکنِ ⚠ زردِ «در انتظار بازبینی»
  const WARN = '<svg class="tk-warn" viewBox="0 0 512 512" aria-hidden="true"><path fill="currentColor" d="M256 32c14.2 0 27.3 7.5 34.5 19.8l216 368c7.3 12.4 7.4 27.7 .2 40.1S486.3 480 472 480L40 480c-14.3 0-27.6-7.7-34.8-20.1s-7.1-27.8 .2-40.1l216-368C228.7 39.5 241.8 32 256 32zm0 128c-13.3 0-24 10.7-24 24l0 112c0 13.3 10.7 24 24 24s24-10.7 24-24l0-112c0-13.3-10.7-24-24-24zm32 224a32 32 0 1 0 -64 0 32 32 0 1 0 64 0z"/></svg>';
  // آیکنِ ⏰ قرمزِ «مهلت گذشت» (ساعتِ زنگ‌دار)
  const DLALARM = '<svg class="tk-dl" viewBox="0 0 512 512" aria-hidden="true"><path fill="currentColor" d="M256 0a256 256 0 1 1 0 512A256 256 0 1 1 256 0zM232 120l0 136c0 8 4 15.5 10.7 20l96 64c11 7.4 25.9 4.4 33.3-6.7s4.4-25.9-6.7-33.3L280 243.2 280 120c0-13.3-10.7-24-24-24s-24 10.7-24 24z"/></svg>';
  // چک‌باکسِ وضعیتِ هاور (همان ماژولِ ردیف/مودال؛ کلیک را هندلرِ delegatedِ tasks.js می‌گیرد)
  const ST_CHK_SVG = '<svg class="st-chk-ic" viewBox="0 0 448 512" aria-hidden="true"><path fill="currentColor" d="M438.6 105.4c12.5 12.5 12.5 32.8 0 45.3l-256 256c-12.5 12.5-32.8 12.5-45.3 0l-128-128c-12.5-12.5-12.5-32.8 0-45.3s32.8-12.5 45.3 0L160 338.7 393.4 105.4c12.5-12.5 32.8-12.5 45.3 0z"/></svg>';
  const ST_TEXT = { todo: 'در انتظار', doing: 'در حال انجام', pending: 'تکمیل — در انتظار بازبینی', done: 'انجام شده' };
  function stCheckHtml(t) {
    // فقط برای تسکِ واقعیِ غیرمجازی (مجازی/پیش‌نما id واقعی ندارند یا کلیک‌شان بی‌معناست)
    if (t.virtual || t.is_placeholder || !t.id) return '';
    const s = t.status || 'todo';
    return `<button type="button" class="st-check st-${s} tk-stcheck" data-id="${t.id}" data-status="${s}" title="${esc(ST_TEXT[s] || '')}" aria-label="وضعیت">${ST_CHK_SVG}</button>`;
  }
  function chip(t, extra) {
    const pc = t.project_color || t.color;
    // «تکمیل — در انتظار بازبینی» (pending) = کارش انجام شده → مثلِ done خط‌خورده، ولی آلارمِ زرد
    const review = t.status === 'pending';
    const doneLike = t.done || review;
    const style = `style="${doneLike ? '' : `background:rgba(${pc},.20);`}border-right:4px solid rgb(${pc})"`;
    // مجازی: کلیک‌پذیر برای بازکردنِ نمایندهٔ سری (ولی غیرقابل‌درگ)؛ واقعی: درگ‌پذیر
    const attrs = t.virtual
      ? (t.series_task_id ? ` data-open-task="${t.series_task_id}"` : '')
      : ` draggable="true" data-id="${t.id}" data-open-task="${t.id}"`;
    const title = `${t.type_label}: ${t.title}${t.project ? ' — ' + t.project : ''}${review ? ' (در انتظار بازبینی)' : ''}`;
    return `<span class="tk${extra ? ' tk-extra' : ''}${t.done ? ' done' : ''}${review ? ' review' : ''}${t.deadline_passed ? ' dl-passed' : ''}${t.is_placeholder ? ' placeholder' : ''}${t.virtual ? ' virtual' : ''}"${attrs} title="${esc(title)}${t.deadline_passed ? ' — مهلت گذشت!' : ''}" ${style}>` +
      `${stCheckHtml(t)}${review ? WARN : ''}${t.deadline_passed ? DLALARM : ''}${av(t)}<span class="tk-tx">${esc(t.type_label)}: ${esc(t.title)}</span></span>`;
  }
  function peopleRow(c) {
    if (!c.people || !c.people.length) return '';
    const one = (p) => {
      const a = p.avatar ? `<img class="cp-av" src="${p.avatar}" alt="">`
        : `<span class="cp-av" style="background:${p.a_color}">${esc(p.initials || '')}</span>`;
      const tt = `${esc(p.name)} — ${p.count} تسک${p.minutes ? ' · ' + hrs(p.minutes) + ' ساعت' : ''}`;
      return `<span class="cp" title="${tt}">${a}${p.minutes ? `<b class="cp-h">${hrs(p.minutes)}h</b>` : ''}</span>`;
    };
    return `<div class="cell-people">${c.people.map(one).join('')}</div>`;
  }
  function cellHtml(c, canCreate) {
    let h = `<div class="cell${c.is_holiday && !c.dim ? ' off' : ''}${c.dim ? ' dim' : ''}${c.is_today ? ' today' : ''}" data-date="${c.gdate}" data-jdate="${c.jdate}">` +
      `<div class="cell-h"><span class="dnum">${c.jday_fa}</span>` +
      `${c.holiday_title && !c.dim ? `<span class="hol">${esc(c.holiday_title)}</span>` : ''}` +
      `${c.tasks.length ? `<span class="cnt">${c.tasks.length.toLocaleString('en-US')}</span>` : ''}` +
      (() => { const mn = c.tasks.reduce((s, t) => s + (t.estimate_minutes || 0), 0); return mn ? `<span class="cnt-h" title="جمعِ زمانِ تخمینیِ این روز">${hrs(mn)}h</span>` : ''; })() + '</div>';
    h += peopleRow(c);
    if (!c.dim && canCreate) h += `<button type="button" class="cell-add" data-jdate="${c.jdate}" title="تسک جدید در این روز">＋</button>`;
    c.tasks.forEach((t, i) => (h += chip(t, i >= 5)));
    if (c.tasks.length > 5) h += `<button type="button" class="more" data-more>+${(c.tasks.length - 5).toLocaleString('en-US')} مورد دیگر</button>`;
    return h + '</div>';
  }
  function undatedItem(t) {
    const pc = t.project_color || t.color;
    return `<div class="calx-uitem" draggable="true" data-id="${t.id}" data-open-task="${t.id}" title="${esc(t.type_label)}: ${esc(t.title)}${t.project ? ' — ' + esc(t.project) : ''}" style="border-right:4px solid rgb(${pc})">` +
      `${av(t)}<span class="calx-uitem-tx">${esc(t.title)}</span>` +
      `${t.project ? `<span class="calx-uitem-pj" style="color:rgb(${pc})">${esc(t.project)}</span>` : ''}</div>`;
  }

  function mount(root) {
    const grid = root.querySelector('[data-cal-grid]');
    if (!grid) return;
    const canCreate = root.dataset.canCreate === '1';
    const fixedAssignee = root.dataset.fixedAssignee || '';
    const panel = root.querySelector('[data-undated-panel]');
    const undatedList = root.querySelector('[data-undated-list]');
    const uBadge = root.querySelector('[data-undated-count]');
    let year = +root.dataset.year, month = +root.dataset.month;
    let showUndated = root.dataset.undated === '1';
    // «مخفی‌کردنِ انجام‌شده‌ها»: پیش‌فرض در فضای شخصی خاموش، بقیه‌جا روشن؛ انتخابِ کاربر در localStorage می‌ماند
    const hdKey = 'calHideDone:' + (root.dataset.personal ? 'personal' : 'main');
    let hideDone = root.dataset.hideDone === '1';
    try { const v = localStorage.getItem(hdKey); if (v !== null) hideDone = v === '1'; } catch (_) {}
    let lastDays = null;

    const monthSel = root.querySelector('.calx-month');
    const yearSel = root.querySelector('.calx-year');

    // پیش‌فرض‌های تسکِ جدیدِ این تقویم (شخصی: پروژه/نوعِ شخصی از data-quick-*)
    function prefillNew(extra) {
      const p = Object.assign({}, extra);
      if (root.dataset.quickProject) p.project_id = +root.dataset.quickProject;
      if (root.dataset.quickType) p.type_def = +root.dataset.quickType;
      return p;
    }

    function q() {
      const p = new URLSearchParams({ year, month });
      if (fixedAssignee) p.set('assignee', fixedAssignee);
      root.querySelectorAll('[data-cf]').forEach((el) => { if (el.value) p.set(el.dataset.cf, el.value); });
      if (showUndated) p.set('undated', '1');
      return p.toString();
    }
    function syncNav() {
      if (monthSel) monthSel.value = String(month);
      if (yearSel) {
        if (![...yearSel.options].some((o) => +o.value === year)) {
          const o = document.createElement('option'); o.value = year; o.textContent = faNum(year); yearSel.appendChild(o);
          [...yearSel.options].sort((a, b) => +a.value - +b.value).forEach((op) => yearSel.appendChild(op));
        }
        yearSel.value = String(year);
      }
    }
    let undated = [];
    function renderUndated(list) {
      if (!panel) return;
      panel.hidden = !showUndated;
      const btn = root.querySelector('[data-cal-undated-toggle]');
      if (btn) btn.classList.toggle('on', showUndated);
      if (!showUndated) return;
      undated = list = list || [];
      if (uBadge) { uBadge.hidden = !list.length; uBadge.textContent = faNum(list.length); }
      undatedList.innerHTML = list.length ? list.map(undatedItem).join('')
        : '<div class="calx-undated-empty">تسکِ بدون تاریخی نیست</div>';
      bindUndatedDnd();
    }

    // موبایل: در اولین باز شدن، اسکرولِ افقیِ گرید را روی «امروز» ببر تا روزهای جاری دیده شوند
    let didScroll = false;
    function maybeScrollToToday() {
      if (didScroll) return;
      const wrap = root.querySelector('.calx-grid-wrap');
      const today = grid.querySelector('.cell.today');
      if (!wrap || !today) return;
      didScroll = true;
      if (wrap.scrollWidth <= wrap.clientWidth + 4) return;  // بدونِ اسکرولِ افقی (دسکتاپ)
      const wr = wrap.getBoundingClientRect(), tr = today.getBoundingClientRect();
      wrap.scrollLeft += (tr.left + tr.width / 2) - (wr.left + wr.width / 2);
    }

    function renderGrid() {
      if (!lastDays) return;
      const days = hideDone ? lastDays.map((c) => { const ts = c.tasks.filter((t) => !t.done); return Object.assign({}, c, { tasks: ts, people: ts.length ? c.people : [] }); }) : lastDays;
      const old = Array.from(grid.children);
      days.forEach((c,i)=>{
        const html=cellHtml(c,canCreate);
        if(old[i]?._cellHtml===html)return;
        const template=document.createElement('template');
        template.innerHTML=html;
        const node=template.content.firstElementChild;
        node._cellHtml=html;
        if(old[i])old[i].replaceWith(node);else grid.append(node);
        bindGridDnd(node);
      });
      old.slice(days.length).forEach(el=>el.remove());
      const b = root.querySelector('[data-cal-hidedone]');
      if (b) b.classList.toggle('on', hideDone);
    }

    let seq = 0;
    async function load() {
      const s = ++seq;
      try {
        // اولین بار: دادهٔ داخلِ HTML (calendarapp.views.initial_month) اگر با همین پارامترها ساخته شده
        let d = null;
        const pre = root.querySelector('script[type="application/json"]');
        if (pre) {
          const init = JSON.parse(pre.textContent); pre.remove();
          const want = Object.fromEntries(new URLSearchParams(q()));
          const same = Object.keys(want).length === Object.keys(init.q).length && Object.keys(want).every((k) => String(init.q[k]) === want[k]);
          if (same) d = init.data;
        }
        if (!d) d = await App.fetchJSON('/calendar/api/?' + q());
        if (s !== seq) return;
        year = d.year; month = d.month;
        lastDays = d.days;
        renderGrid();
        syncNav();
        if (showUndated) renderUndated(d.undated);
        maybeScrollToToday();
      } catch (_) {}
    }

    // ── ناوبری + فیلترها ──
    root.querySelector('[data-cal-prev]').onclick = () => { month--; if (month < 1) { month = 12; year--; } load(); };
    root.querySelector('[data-cal-next]').onclick = () => { month++; if (month > 12) { month = 1; year++; } load(); };
    root.querySelector('[data-cal-today]').onclick = () => { year = +root.dataset.year; month = +root.dataset.month; load(); };
    if (monthSel) monthSel.onchange = () => { month = +monthSel.value; load(); };
    if (yearSel) yearSel.onchange = () => { year = +yearSel.value; load(); };
    root.querySelectorAll('[data-cf]').forEach((el) => el.addEventListener('change', load));
    const hdBtn = root.querySelector('[data-cal-hidedone]');
    if (hdBtn) {
      hdBtn.classList.toggle('on', hideDone);
      hdBtn.onclick = () => { hideDone = !hideDone; try { localStorage.setItem(hdKey, hideDone ? '1' : '0'); } catch (_) {} renderGrid(); };
    }
    const uToggle = root.querySelector('[data-cal-undated-toggle]');
    if (uToggle) uToggle.onclick = () => {
      showUndated = !showUndated;
      uToggle.classList.toggle('on', showUndated);
      if (panel) panel.hidden = !showUndated;   // CSS: .calx-undated[hidden]{display:none}
      load();
    };

    // ── کلیکِ سلول: دکمهٔ + / باز-بستِ «N مورد دیگر» ──
    grid.addEventListener('click', (e) => {
      const add = e.target.closest('.cell-add');
      if (add && window.openTask) { e.stopPropagation(); window.openTask(null, prefillNew({ planned_date_fa: add.dataset.jdate })); return; }
      const more = e.target.closest('[data-more]');
      if (more) {
        e.stopPropagation();
        const cell = more.closest('.cell');
        if (!more.dataset.label) more.dataset.label = more.textContent;
        const open = cell.classList.toggle('expanded');
        more.textContent = open ? 'بستن' : more.dataset.label;
      }
    });

    // ── درگِ چیپِ روز / آیتمِ بدون‌تاریخ → سلولِ روز = تعیینِ تاریخ ──
    function bindGridDnd(node) {
      node.querySelectorAll('.tk[draggable]').forEach((tk) => {
        tk.addEventListener('dragstart', (e) => { e.dataTransfer.setData('id', tk.dataset.id); tk.style.opacity = '.4'; });
        tk.addEventListener('dragend', () => { tk.style.opacity = ''; });
      });
      {
        const cell=node;
        cell.addEventListener('dragover', (e) => { e.preventDefault(); cell.classList.add('drop-hover'); });
        cell.addEventListener('dragleave', () => cell.classList.remove('drop-hover'));
        cell.addEventListener('drop', async (e) => {
          e.preventDefault(); cell.classList.remove('drop-hover');
          const id = e.dataTransfer.getData('id');
          if (!id) return;
          try { await App.fetchJSON(`/tasks/api/${id}/`, { method: 'PATCH', body: { planned_date_iso: cell.dataset.date } }); load(); window.dispatchEvent(new Event('personal:refresh')); } catch (_) {}
        });
      }
    }
    function bindUndatedDnd() {
      if (!undatedList) return;
      undatedList.querySelectorAll('.calx-uitem[draggable]').forEach((it) => {
        it.addEventListener('dragstart', (e) => { e.dataTransfer.setData('id', it.dataset.id); it.style.opacity = '.4'; });
        it.addEventListener('dragend', () => { it.style.opacity = ''; });
      });
    }

    // ── کلیکِ آیتمِ بدون‌تاریخ → مودالِ تسک ──
    if (undatedList) undatedList.addEventListener('click', (e) => {
      const it = e.target.closest('[data-open-task]');
      if (it && window.openTask) window.openTask(+it.dataset.openTask);
    });

    // ── فیلدِ سریعِ افزودن (بدون تاریخ) ──
    const qaddForm = root.querySelector('[data-qadd-form]');
    if (qaddForm) qaddForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      const inp = qaddForm.querySelector('[data-qadd]');
      const title = inp.value.trim(); if (!title) return;
      const body = { title };
      if (root.dataset.personal) body.personal = 1;
      else {
        const pf = root.querySelector('[data-cf="project"]');
        body.project = (pf && pf.value) || root.dataset.quickProject || '';
        const af = root.querySelector('[data-cf="assignee"]');
        if (fixedAssignee) body.assignee = fixedAssignee; else if (af && af.value) body.assignee = af.value;
      }
      try {
        if(inp.readOnly)return;
        inp.readOnly=true;
        const {task}=await App.fetchJSON('/calendar/api/quick-add/', { method: 'POST', body });
        inp.value = ''; inp.focus();
        window.dispatchEvent(new Event('personal:refresh'));
        const filters=new URLSearchParams(q());
        if (showUndated && ['assignee','project','type_def'].every(k=>!filters.get(k)||+filters.get(k)===task[k+'_id'])) {
          renderUndated([task,...undated.filter(t=>t.id!==task.id)].slice(0,300));
        }
      } catch (err) {
        // اگر پروژه لازم بود → مودالِ کامل با عنوانِ پرشده
        if (window.openTask) { window.openTask(null, prefillNew({ title })); inp.value = ''; }
      } finally { inp.readOnly=false; }
    });

    load();
    instances.push({ load });
  }

  window.Calendar = {
    mountAll() { document.querySelectorAll('[data-cal]').forEach((el) => { if (!el.dataset.mounted) { el.dataset.mounted = '1'; mount(el); } }); },
    refreshAll() { instances.forEach((i) => i.load()); },
    any() { return instances.length > 0 || !!document.querySelector('#my-board'); },
  };
  document.addEventListener('DOMContentLoaded', () => window.Calendar.mountAll());
})();
