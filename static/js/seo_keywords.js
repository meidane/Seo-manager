/* تبِ «کلمات کلیدی»ِ پروژه (templates/seo/_keywords_tab.html). با اولین بازشدنِ تب لود می‌شود: `SeoKw.open(projectId, el)`.
   نماها/جستجو/فیلترِ کارت‌ها فقط روی ردیف‌های همان جدول؛ جزئیات زیرِ ردیف باز می‌شود (بدونِ مودال و رفرش). */
(function () {
  'use strict';
  let root, pid, flt = '';
  const $ = (s, r) => (r || root).querySelector(s), $$ = (s, r) => [...(r || root).querySelectorAll(s)];
  const en = v => String(v || '').replace(/[۰-۹]/g, d => '۰۱۲۳۴۵۶۷۸۹'.indexOf(d)).trim();
  const box = () => $('.kwt');
  const api = (u, method, body) => App.fetchJSON('/seo/api/' + u, { method, body });

  async function load(period, keep) {
    const st = keep && box() ? { v: box().dataset.view, q: $('[data-kwt-q]').value } : null;
    const r = await fetch(`/seo/projects/${pid}/keywords/?kw_period=${period || 30}`, { credentials: 'same-origin' });
    if (!r.ok) { root.innerHTML = '<div class="kwt-empty">کلمات باز نشد؛ صفحه را تازه کن.</div>'; return; }
    root.innerHTML = await r.text();
    flt = '';
    if (st) { box().dataset.view = st.v; $('[data-kwt-q]').value = st.q; }
    paint();
  }
  const period = () => $('[data-kwt-period].on').dataset.kwtPeriod;
  const reload = () => load(period(), true);

  const TESTS = {
    top: r => +r.dataset.pos > 0 && +r.dataset.pos <= 3, page: r => +r.dataset.pos > 0 && +r.dataset.pos <= 10,
    up: r => +r.dataset.chg > 0, down: r => +r.dataset.chg < 0,
  };
  function paint() {
    const v = box().dataset.view, name = v === 'star' || v === 'all' ? 'kw' : v;
    const q = en($('[data-kwt-q]').value).toLowerCase();
    $$('[data-kwt-view]').forEach(b => b.classList.toggle('on', b.dataset.kwtView === v));
    $$('[data-kwt-table]').forEach(t => { t.hidden = t.dataset.kwtTable !== name; });
    const rows = $$(`[data-kwt-table="${name}"] .kwt-r`), base = rows.filter(r => v !== 'star' || r.dataset.star === '1');
    let shown = 0;
    rows.forEach(r => {
      const ok = base.includes(r) && (!q || (r.textContent + (r.dataset.url || '')).toLowerCase().includes(q)) && (name !== 'kw' || !flt || TESTS[flt](r));
      r.hidden = !ok; shown += ok;
      const x = r.nextElementSibling; if (x && x.classList.contains('kwt-xr')) x.hidden = !ok || r.getAttribute('aria-expanded') !== 'true';
    });
    $(`[data-kwt-table="${name}"] thead`).hidden = !shown;
    const e = $('[data-kwt-empty]'); e.hidden = !!shown;
    e.textContent = q || flt ? 'کلمه‌ای با این فیلتر نیست.' : { star: 'هنوز کلمهٔ مهمی نداری. در «همهٔ کلمات» ستارهٔ کنارِ هر کلمه را بزن.', all: 'هنوز کلمه‌ای ثبت نشده. با «افزودنِ کلمه» شروع کن یا افزونه را نصب کن.', page: 'هنوز صفحه‌ای ثبت نشده.', plan: 'تسکِ برنامه‌ریزی‌شده‌ای با کلمهٔ کلیدی نیست.' }[v];
    const s = $('[data-kwt-stats]'); s.hidden = name !== 'kw' || !base.length;
    s.innerHTML = [['', v === 'star' ? 'کلمهٔ مهم' : 'کلمه', base.length], ['top', 'در ۳ رتبهٔ اول'], ['page', 'در صفحهٔ اول'], ['up', 'بهتر شده'], ['down', 'افت کرده']]
      .map(([k, l, n]) => `<button type="button" data-kwt-f="${k}" class="k-${k || 'all'}${flt === k ? ' on' : ''}"><b>${n === undefined ? base.filter(TESTS[k]).length : n}</b><span>${l}</span></button>`).join('');
    bulk();
  }
  const picked = () => $$('[data-kwt-pick]:checked').map(c => c.closest('.kwt-r')).filter(r => !r.hidden);
  function bulk() {
    const n = picked().length; $('[data-kwt-bulk]').hidden = !n || $('[data-kwt-table="kw"]').hidden; $('[data-kwt-n]').textContent = n + ' کلمه انتخاب شد';
    const vis = $$('[data-kwt-pick]').filter(c => !c.closest('tr').hidden); const all = $('[data-kwt-all]');
    all.checked = !!vis.length && n === vis.length; all.indeterminate = n > 0 && n < vis.length;
  }
  async function toggle(tr) {
    const nx = tr.nextElementSibling, open = tr.getAttribute('aria-expanded') === 'true';
    tr.setAttribute('aria-expanded', !open);
    if (nx && nx.classList.contains('kwt-xr')) { nx.hidden = open; return; }
    const x = document.createElement('tr'); x.className = 'kwt-xr';
    x.innerHTML = `<td colspan="${tr.children.length}"><div class="kwt-x zero">در حال باز شدن…</div></td>`; tr.after(x);
    const r = await fetch(tr.dataset.exp, { credentials: 'same-origin' });
    x.firstElementChild.innerHTML = r.ok ? await r.text() : '<div class="kwt-x zero">باز نشد؛ دوباره بزن.</div>';
    if (!r.ok) { tr.setAttribute('aria-expanded', false); setTimeout(() => x.remove(), 1800); }
  }
  async function reopen(id) { await reload(); const tr = $(`.kwt-r[data-id="${id}"]`); if (tr && !tr.hidden) toggle(tr); }

  function addModal() {
    const row = `<div class="kw-add-row"><input class="input" data-kw placeholder="کلمه" aria-label="کلمه"><button type="button" class="kw-main-star on" title="کلمهٔ مهم" aria-label="کلمهٔ مهم">${App.icon('star-solid')}</button></div>`;
    App.openModal(`<div class="modal-h"><h3>افزودنِ کلمه</h3><button class="x" onclick="App.closeModal()">×</button></div>
      <div class="modal-b"><div class="field"><label>لینکِ صفحه</label><input class="input" id="ap-url" dir="ltr" placeholder="https://"></div>
      <label>کلمات <small class="zero">ستاره یعنی کلمهٔ مهم</small></label><div id="ap-list">${row}</div><button type="button" class="mini" id="ap-more">＋ کلمهٔ دیگر</button></div>
      <div class="modal-f"><button class="btn btn-p" id="ap-save">ثبت</button><button class="btn" onclick="App.closeModal()">انصراف</button></div>`);
    const list = document.getElementById('ap-list');
    const more = () => { list.insertAdjacentHTML('beforeend', row); list.lastElementChild.querySelector('input').focus(); };
    document.getElementById('ap-more').onclick = more;
    list.addEventListener('click', e => { const b = e.target.closest('.kw-main-star'); if (b) b.classList.toggle('on'); });
    list.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); more(); } });
    document.getElementById('ap-save').onclick = async () => {
      const page_url = document.getElementById('ap-url').value.trim();
      const keywords = $$('[data-kw]', list).map(i => ({ keyword: i.value.trim(), starred: !!i.parentNode.querySelector('.on') })).filter(k => k.keyword);
      if (!page_url || !keywords.length) return App.toast('لینکِ صفحه و حداقل یک کلمه لازم است', 'warn');
      try { await api('keywords/', 'POST', { project: pid, page_url, keywords }); } catch (_) { return; }
      App.closeModal(); App.toast('ثبت شد', 'ok'); reload();
    };
  }

  function wire() {
    root.addEventListener('input', e => { if (e.target.matches('[data-kwt-q]')) paint(); });
    root.addEventListener('change', async e => {
      const t = e.target;
      if (t.matches('[data-kwt-all]')) $$('[data-kwt-pick]').forEach(c => { if (!c.closest('tr').hidden) c.checked = t.checked; });
      if (t.matches('[data-kwt-all],[data-kwt-pick]')) return bulk();
      if (t.matches('[data-kwt-day]')) {
        const id = t.closest('.kwt-xr').previousElementSibling.dataset.id;
        try { await api(`keywords/${id}/history/`, 'POST', { date: t.dataset.kwtDay, position: +en(t.value) }); App.toast('ذخیره شد', 'ok'); reopen(id); } catch (_) { }
      }
    });
    root.addEventListener('keydown', e => { if ((e.key === 'Enter' || e.key === ' ') && e.target.matches('.kwt-r[data-exp]')) { e.preventDefault(); toggle(e.target); } });
    root.addEventListener('submit', async e => {
      const f = e.target; if (!f.matches('.kwt-ed')) return; e.preventDefault();
      const url = f.page_url.value.trim();
      try {
        if (f.dataset.kwtEdit) await api(`keywords/${f.dataset.kwtEdit}/`, 'PATCH', { keyword: f.keyword.value.trim(), page_url: url });
        else await api('pages/rename/', 'PATCH', { project: pid, old_url: f.dataset.kwtRename, new_url: url });
      } catch (_) { return; }
      App.toast('ذخیره شد', 'ok'); reload();
    });
    root.addEventListener('click', async e => {
      const t = e.target, b = s => t.closest(s); let x;
      if ((x = b('[data-kwt-view]'))) { box().dataset.view = x.dataset.kwtView; flt = ''; return paint(); }
      if ((x = b('[data-kwt-f]'))) { flt = flt === x.dataset.kwtF ? '' : x.dataset.kwtF; return paint(); }
      if ((x = b('[data-kwt-period]'))) return load(x.dataset.kwtPeriod, true).then(() => { });
      if (b('[data-kwt-add]')) return addModal();
      if ((x = b('[data-kwt-star]'))) {
        const tr = x.closest('tr'), on = tr.dataset.star !== '1';
        try { await api(`keywords/${tr.dataset.id}/`, 'PATCH', { is_starred: on }); } catch (_) { return; }
        tr.dataset.star = on ? '1' : '0'; x.classList.toggle('on', on); return paint();
      }
      if ((x = b('[data-kwt-star-page]'))) {
        const on = !x.classList.contains('on'), url = x.closest('tr').dataset.url;
        try { await api('pages/star/', 'PATCH', { project: pid, page_url: url, is_starred: on }); } catch (_) { return; }
        x.classList.toggle('on', on);
        $$('[data-kwt-table="kw"] .kwt-r').forEach(r => { if (r.dataset.url === url) { r.dataset.star = on ? '1' : '0'; $('.star', r).classList.toggle('on', on); } });
        return;
      }
      if ((x = b('[data-kwt-addday]'))) {
        const w = x.closest('.kwt-new'), id = x.dataset.kwtAddday;
        try { await api(`keywords/${id}/history/`, 'POST', { date: en($('[data-kwt-nd]', w).value), position: +en($('[data-kwt-np]', w).value) }); } catch (_) { return; }
        App.toast('ثبت شد', 'ok'); return reopen(id);
      }
      if ((x = b('[data-kwt-del]'))) {
        if (!await App.confirm('این کلمه با همهٔ سابقهٔ جایگاهش حذف شود؟')) return;
        try { await api(`keywords/${x.dataset.kwtDel}/`, 'DELETE'); } catch (_) { return; }
        App.toast('حذف شد', 'ok'); return reload();
      }
      if ((x = b('[data-kwt-do]'))) {
        const ids = picked().map(r => +r.dataset.id), a = x.dataset.kwtDo;
        if (a === 'report') {
          const s = $('[data-kwt-report]');
          let d; try { d = await App.fetchJSON(`/reports/api/${s.value}/keywords/pick/`, { method: 'POST', body: { ids } }); } catch (_) { return; }
          App.toast(d.added ? `${d.added} کلمه به «${s.selectedOptions[0].textContent.trim()}» اضافه شد` : 'این کلمات از قبل در گزارش هستند', d.added ? 'ok' : 'warn');
          $$('[data-kwt-pick]').forEach(c => { c.checked = false; }); return bulk();
        }
        if (a === 'delete' && !await App.confirm(`${ids.length} کلمه با سابقهٔ جایگاهشان حذف شوند؟`)) return;
        try { await api('keywords/bulk/', 'POST', { ids, action: a }); } catch (_) { return; }
        App.toast('انجام شد', 'ok'); return reload();
      }
      const tr = b('.kwt-r[data-exp]');
      if (tr && !b('input,a,button')) toggle(tr);
    });
  }
  window.SeoKw = { open(id, el) { if (root) return; root = el; pid = id; wire(); load(30); } };
})();
