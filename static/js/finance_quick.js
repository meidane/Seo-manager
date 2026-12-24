/* رفتارِ مشترکِ صفحه‌های حسابداری (از finance/_nav.html بار می‌شود):
   - `[data-tx-edit=id]` → پنجرهٔ ویرایشِ سریعِ تراکنش (پروژه/بابت/توضیح/تفکیک) بدونِ ترکِ صفحه
   - `.fx-row[data-exp=url]` → بازکردنِ جزئیات زیرِ همان ردیف
   - فرمِ حقوقِ ماه، ثبتِ یک‌جای حقوق، جستجو/فیلترِ حساب پروژه‌ها
   بعد از هر ذخیره فقط `[data-fin-live]` از سرور تازه می‌شود؛ ردیف‌های باز و فیلترها می‌مانند. */
(function () {
  'use strict';
  if (window.__finQuick) return; window.__finQuick = 1;
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const num = v => parseInt(String(v || '').replace(/[۰-۹]/g, d => '۰۱۲۳۴۵۶۷۸۹'.indexOf(d)).replace(/[^\d-]/g, ''), 10) || 0;
  const fmt = n => Math.round(n).toLocaleString('en-US');

  // ── تازه‌سازیِ درجا ──
  async function refresh(from) {
    // ویرایش از داخلِ «گزارشِ مالیِ پروژه»: فقط همان ویجت (فرمِ فاکتورِ ذخیره‌نشده دست نخورد)
    if (from && from.isConnected && window.ProjectLedger) return window.ProjectLedger.reload(from);
    const live = document.querySelector('[data-fin-live]');
    if (!live) {
      rpOpen = [...document.querySelectorAll('[data-rp].open')].map(r => r.dataset.rp);
      if (document.querySelector('[data-range-scope]') && App.rangeReload) return App.rangeReload(location.href);
      return location.reload();
    }
    const open = [...live.querySelectorAll('.fx-row.open')].map(r => r.dataset.key);
    const q = live.querySelector('[data-fx-search]'), st = live.querySelector('[data-fx-state].on');
    const keep = { q: q && q.value, st: st && st.dataset.fxState };
    const html = await fetch(location.href, { credentials: 'same-origin' }).then(r => r.text());
    const next = new DOMParser().parseFromString(html, 'text/html').querySelector('[data-fin-live]');
    if (!next) return location.reload();
    live.innerHTML = next.innerHTML;
    ready(live);
    const q2 = live.querySelector('[data-fx-search]');
    if (q2) { q2.value = keep.q || ''; setState(live, keep.st || ''); }
    open.forEach(k => { const r = live.querySelector('.fx-row[data-key="' + k + '"]'); if (r) expand(r); });
  }

  // ── جزئیاتِ زیرِ ردیف ──
  async function expand(row) {
    const btn = row.querySelector('[data-exp-btn]');
    const nx = row.nextElementSibling;
    if (nx && nx.classList.contains('fx-exp')) {
      nx.remove(); row.classList.remove('open'); btn.setAttribute('aria-expanded', 'false'); btn.textContent = 'جزئیات'; return;
    }
    row.classList.add('open'); btn.setAttribute('aria-expanded', 'true'); btn.textContent = 'بستن';
    const tr = document.createElement('tr'); tr.className = 'fx-exp';
    tr.innerHTML = '<td colspan="' + row.cells.length + '"><div class="fx-empty">در حال بارگذاری…</div></td>';
    row.after(tr);
    const u = row.dataset.exp;
    try {
      const r = await fetch(u + (u.includes('?') ? '&' : '?') + 'partial=1', { credentials: 'same-origin' });
      if (!r.ok) throw 0;
      tr.firstElementChild.innerHTML = await r.text(); ready(tr);
    } catch (_) { tr.firstElementChild.innerHTML = '<div class="fx-empty">بارگذاری نشد. دوباره امتحان کن.</div>'; }
  }

  // ── گزارش: هر `[data-rp=url]` (ماه، ردیفِ بابت/پروژه، گروهِ بیرون از سود) جزئیاتش را درست زیرِ خودش باز می‌کند ──
  const rpNext = r => (r.nextElementSibling && r.nextElementSibling.classList.contains('rp-exp') ? r.nextElementSibling : null);
  async function rpToggle(row) {
    const open = rpNext(row);
    if (open) { open.remove(); row.classList.remove('open'); row.setAttribute('aria-expanded', 'false'); return; }
    const isTr = row.tagName === 'TR', box = document.createElement(isTr ? 'tr' : 'div');
    box.className = 'rp-exp';
    if (isTr) box.innerHTML = '<td colspan="' + row.cells.length + '"></td>';
    const body = isTr ? box.firstElementChild : box;
    body.innerHTML = '<div class="fx-empty">در حال بارگذاری…</div>';
    row.after(box); row.classList.add('open'); row.setAttribute('aria-expanded', 'true');
    await rpLoad(body, row.dataset.rp);
  }
  async function rpLoad(body, url) {
    try {
      const r = await fetch(url, { credentials: 'same-origin' });
      if (!r.ok) throw 0;
      body.innerHTML = await r.text();
    } catch (_) { body.innerHTML = '<div class="fx-empty">بارگذاری نشد. دوباره امتحان کن.</div>'; }
  }
  // بعد از ویرایشِ یک تراکنش کلِ گزارش تازه می‌شود؛ ردیف‌های باز دوباره باز شوند
  let rpOpen = null;
  document.addEventListener('range:swapped', async () => {
    const urls = rpOpen; rpOpen = null;
    for (const u of urls || []) {
      const r = [...document.querySelectorAll('[data-rp]')].find(x => x.dataset.rp === u && !x.classList.contains('open'));
      if (r) { const m = r.closest('details'); if (m) m.open = true; await rpToggle(r); }
    }
  });

  // ── دراپ‌داونِ چندانتخابیِ فیلترها: خودِ دکمه نامِ انتخاب‌ها را نشان می‌دهد ──
  function msLabel(ms) {
    const btn = ms.querySelector('[data-ms]'); if (!btn) return;
    const names = [...ms.querySelectorAll('.ms-opt input:checked')].map(i => i.closest('.ms-opt').textContent.trim());
    btn.querySelector('.ms-lb').textContent = !names.length ? btn.dataset.ms : names.length < 3 ? names.join('، ') : names[0] + ' +' + (names.length - 1).toLocaleString('fa');
    btn.title = names.join('، '); btn.classList.toggle('on', names.length > 0);
  }
  const msAll = () => document.querySelectorAll('.ms').forEach(msLabel);
  document.addEventListener('change', e => { const m = e.target.closest('.ms'); if (m) msLabel(m); });
  document.addEventListener('click', e => { if (e.target.closest('.ms-foot')) setTimeout(msAll); });
  msAll();

  // ── فیلترِ سمتِ مرورگر ──
  function filter(live) {
    const q = (live.querySelector('[data-fx-search]') || {}).value || '', on = live.querySelector('[data-fx-state].on');
    const st = on ? on.dataset.fxState : '', s = q.trim().toLowerCase();
    live.querySelectorAll('.fx-row').forEach(r => {
      const hide = (st && r.dataset.state !== st) || (s && !(r.dataset.name || '').toLowerCase().includes(s));
      r.hidden = hide;
      const nx = r.nextElementSibling; if (nx && nx.classList.contains('fx-exp')) nx.hidden = hide;
    });
  }
  function setState(live, st) { live.querySelectorAll('[data-fx-state]').forEach(b => b.classList.toggle('on', b.dataset.fxState === st)); filter(live); }

  // ── فرمِ حقوق ──
  function paySum(f) { let s = 0; f.querySelectorAll('[data-a]').forEach(i => { s += num(i.value); }); f.querySelector('[data-pay-sum]').textContent = fmt(s); }
  function ready(root) {
    if (App.initMoney) App.initMoney(root);
    root.querySelectorAll('[data-pay-form]').forEach(paySum);
  }

  // ── پنجرهٔ ویرایشِ تراکنش ──
  async function editTx(id, from, o) {
    o = o || {};   // {next: بازکردنِ تراکنشِ بعدی، saved: تازه‌سازیِ دلخواه} — صفحهٔ تراکنش‌ها روی موبایل
    const t = await App.fetchJSON('/finance/api/tx/' + id + '/info/');
    const options = (list, sel, empty) => '<option value="">' + empty + '</option>' +
      list.map(o => '<option value="' + o.id + '"' + (o.id === sel ? ' selected' : '') + (o.color ? ' data-color="' + esc(o.color) + '"' : '') + (o.domain ? ' data-search="' + esc(o.domain) + '"' : '') + '>' + esc(o.name) + '</option>').join('');
    let cats = t.categories.slice();
    const inn = t.dir === 'in';
    const root = App.openModal(
      '<div class="modal-h"><h3>ویرایشِ تراکنش</h3><button type="button" class="x" data-x aria-label="بستن">×</button></div>' +
      '<div class="modal-b fx-tx"><div class="sheet-wrap"><table class="sheet fx-etb"><thead><tr><th>تاریخ</th><th>بانک</th><th>شرح سند</th><th>واریز</th><th>برداشت</th><th>مانده</th><th>پروژه</th><th>بابت</th><th>توضیحات</th></tr></thead>' +
      '<tbody><tr><td class="i">' + esc(t.date) + '</td><td class="i"><span class="tag t-mute">' + esc(t.bank) + '</span></td><td class="ds">' + esc(t.description) + '</td>' +
      '<td class="num dep' + (inn ? '' : ' na') + '" data-l="واریز">' + (inn ? fmt(t.amount) : '—') + '</td><td class="num wd' + (inn ? ' na' : '') + '" data-l="برداشت">' + (inn ? '—' : fmt(t.amount)) + '</td>' +
      '<td class="num na">' + (t.balance === null ? '—' : fmt(t.balance)) + '</td>' +
      '<td class="edit" data-l="پروژه"><div data-single><select class="rich-select" data-p>' + options(t.opts.projects, t.project, '—') + '</select><div class="fx-rec" data-rec="p"></div></div><span class="tag t-mute" data-spl>تفکیک‌شده ⑂</span></td>' +
      '<td class="edit" data-l="بابت"><div data-single><div class="fx-cats" data-cats></div><select class="rich-select" data-c>' + options(t.opts.categories, null, '＋ بابت') + '</select><div class="fx-rec" data-rec="c"></div></div><span class="tag t-mute" data-spl>تفکیک‌شده ⑂</span></td>' +
      '<td class="edit" data-l="توضیحات"><input class="input" data-n maxlength="255" placeholder="—" aria-label="توضیحات"></td></tr></tbody><tbody data-splits></tbody></table></div>' +
      '<div class="fx-act start"><button type="button" class="btn btn-sm" data-add-split></button><span data-rest></span></div>' + logsHtml(t) + '</div>' +
      '<div class="modal-f"><a class="btn" href="/finance/transactions/?ids=' + t.id + '">در صفحه‌ی تراکنش‌ها</a><button type="button" class="btn btn-p" data-save>ذخیره</button>' + (o.next ? '<button type="button" class="btn btn-p" data-save="next">ذخیره و بعدی</button>' : '') + '</div>', { wide: true });
    root.querySelector('.modal-wide, .modal')?.classList.add('fx-txm');
    const $ = s => root.querySelector(s), box = $('[data-splits]');
    $('[data-n]').value = t.note || '';
    // آخرین پروژه/بابت‌های استفاده‌شده در همین دستگاه → یک لمس
    root.querySelectorAll('[data-rec]').forEach(b => {
      const list = b.dataset.rec === 'p' ? t.opts.projects : t.opts.categories;
      b.innerHTML = recent(b.dataset.rec).map(i => list.find(x => x.id === i)).filter(Boolean).slice(0, 4)
        .map(x => '<button type="button" class="chip" data-v="' + x.id + '">' + esc(x.name) + '</button>').join('');
      b.onclick = e => {
        const c = e.target.closest('[data-v]'); if (!c) return;
        const s = $(b.dataset.rec === 'p' ? '[data-p]' : '[data-c]');
        s.value = c.dataset.v; s.dispatchEvent(new Event('change')); s.dispatchEvent(new Event('rs-refresh'));
      };
    });
    const had = t.splits.length > 0;
    function drawCats() {
      $('[data-cats]').innerHTML = cats.map(c => { const o = t.opts.categories.find(x => x.id === c); return '<button type="button" class="tag" data-rm="' + c + '" title="حذفِ بابت"' + (o && o.color ? ' style="background:color-mix(in srgb,' + esc(o.color) + ' 18%,transparent);color:' + esc(o.color) + '"' : '') + '>' + esc(o ? o.name : c) + ' ×</button>'; }).join('');
    }
    const amount = r => Math.abs(num(r.querySelector('[data-sa]').value));
    function rest() {
      const rows = [...box.children], left = t.amount - rows.reduce((s, r) => s + amount(r), 0);
      root.querySelectorAll('[data-single]').forEach(x => { x.hidden = rows.length > 0; });
      root.querySelectorAll('[data-spl]').forEach(x => { x.hidden = !rows.length; });
      $('[data-add-split]').textContent = rows.length ? '＋ بخشِ دیگر' : '＋ تقسیم بینِ چند پروژه یا بابت';
      $('[data-rest]').innerHTML = !rows.length ? '' : left === 0 ? '<span class="tag t-ok">جمع درست است</span>' :
        left > 0 ? '<span class="tag t-warn">' + fmt(left) + ' هنوز تقسیم نشده</span>' : '<span class="tag t-bad">' + fmt(-left) + ' بیشتر از مبلغِ تراکنش</span>';
      return left;
    }
    function addSplit(s) {
      const d = document.createElement('tr'), amt = '<td class="edit" data-l="مبلغ"><input class="input money" data-sa dir="ltr" inputmode="numeric" placeholder="مبلغ" aria-label="مبلغِ بخش"></td>', no = '<td class="na">—</td>';
      d.className = 'fx-split split-child';
      d.innerHTML = '<td class="na" colspan="2"></td><td class="ds"><span class="split-mark">└</span> بخشی از همین تراکنش <button type="button" class="mini" data-del title="حذفِ این بخش" aria-label="حذفِ این بخش">×</button></td>' + (inn ? amt + no : no + amt) + '<td class="na"></td>' +
        '<td class="edit" data-l="پروژه"><select class="rich-select" data-sp aria-label="پروژه">' + options(t.opts.projects, s.project, '—') + '</select></td><td class="edit" data-l="بابت"><select class="rich-select" data-sc aria-label="بابت">' + options(t.opts.categories, s.category, '—') +
        '</select></td><td class="edit" data-l="توضیحات"><input class="input" data-sn placeholder="توضیحِ این بخش" maxlength="255" aria-label="توضیحِ بخش"></td>';
      box.append(d);
      d.querySelector('[data-sa]').value = s.amount ? fmt(Math.abs(s.amount)) : ''; d.querySelector('[data-sn]').value = s.note || '';
      if (window.RichSelect) RichSelect.init(d);
      rest();
    }
    t.splits.forEach(addSplit); drawCats(); rest();
    if (window.RichSelect) RichSelect.init(root);
    $('[data-c]').onchange = e => { const v = +e.target.value; if (v && !cats.includes(v)) cats.push(v); e.target.value = ''; e.target.dispatchEvent(new Event('rs-refresh')); drawCats(); };
    $('[data-cats]').onclick = e => { const b = e.target.closest('[data-rm]'); if (b) { cats = cats.filter(c => c !== +b.dataset.rm); drawCats(); } };
    $('[data-add-split]').onclick = () => {
      // اولین تقسیم: تخصیصِ فعلی می‌شود بخشِ اول، باقی برای بخشِ دوم
      if (!box.children.length) addSplit({ project: +$('[data-p]').value || null, category: cats[0] || null });
      else { const left = rest(); addSplit({ amount: left > 0 ? left : 0 }); return; }
      addSplit({});
    };
    box.addEventListener('input', rest);
    box.addEventListener('click', e => { const b = e.target.closest('[data-del]'); if (b) { b.closest('.fx-split').remove(); rest(); } });
    $('[data-x]').onclick = () => App.closeModal();
    root.querySelectorAll('[data-save]').forEach(s => { s.onclick = async e => {
      const btn = e.currentTarget, rows = [...box.children];
      if (rows.length && rest() < 0) return App.toast('جمعِ بخش‌ها از مبلغِ تراکنش بیشتر است', 'warn');
      if (rows.some(r => !amount(r))) return App.toast('مبلغِ همه‌ی بخش‌ها را بنویس', 'warn');
      btn.disabled = true;
      const goNext = btn.dataset.save === 'next';
      try {
        const body = { note: $('[data-n]').value.trim() };
        if (!rows.length) { body.project = $('[data-p]').value || null; body.categories = cats; }
        const res = await App.fetchJSON('/finance/api/tx/' + t.id + '/', { method: 'PATCH', body });
        if (rows.length || had) {
          await App.fetchJSON('/finance/api/tx/' + t.id + '/split/', { method: 'POST', body: { splits: rows.map(r => ({
            amount: amount(r), project: r.querySelector('[data-sp]').value || null, category: r.querySelector('[data-sc]').value || null, note: r.querySelector('[data-sn]').value })) } });
        }
        remember('p', rows.length ? rows.map(r => +r.querySelector('[data-sp]').value) : [+$('[data-p]').value]);
        remember('c', rows.length ? rows.map(r => +r.querySelector('[data-sc]').value) : cats);
        if (!goNext) App.closeModal();
        App.toast(res.warning && !rows.length ? res.warning : 'ذخیره شد', res.warning && !rows.length ? 'warn' : 'ok');
        if (goNext) { if (o.saved) o.saved(); return o.next(); }
        setTimeout(() => o.saved ? o.saved() : refresh(from), 60);   // بعد از history.back()ِ بستنِ مودال
      } catch (_) { btn.disabled = false; }
    }; });
  }
  function logsHtml(t) {
    if (!(t.logs || []).length) return '';
    return '<details class="fx-logs"><summary>تاریخچه (' + t.logs.length.toLocaleString('fa') + ')</summary>' + t.logs.map(l =>
      '<div><b>' + esc(l.action) + (l.detail ? ': ' + esc(l.detail) : '') + '</b> <small>' + esc(l.who) + ' · ' + esc(l.when) + '</small>' +
      l.changes.map(c => '<span>' + esc(c.label) + ': <s>' + esc(c.old) + '</s> ← ' + esc(c.new) + '</span>').join('') + '</div>').join('') + '</details>';
  }
  const recent = k => { try { return JSON.parse(localStorage.getItem('fin-rec-' + k)) || []; } catch (_) { return []; } };
  function remember(k, ids) { try { localStorage.setItem('fin-rec-' + k, JSON.stringify([...new Set([...ids.filter(Boolean), ...recent(k)])].slice(0, 8))); } catch (_) {} }
  window.FinQuick = { editTx };

  // تبِ فعالِ منوی حسابداری روی گوشی دیده شود
  const nav = document.querySelector('.fin-nav'), on = nav && nav.querySelector('.on');
  if (on) nav.scrollLeft += on.getBoundingClientRect().left + on.offsetWidth / 2 - nav.getBoundingClientRect().left - nav.clientWidth / 2;

  // ── رویدادها ──
  document.addEventListener('click', async e => {
    const T = s => e.target.closest(s); let b;
    if ((b = T('[data-tx-edit]'))) {
      if (e.ctrlKey || e.metaKey || e.shiftKey) return;   // لینکِ واقعی → تبِ جدید
      e.preventDefault(); e.stopPropagation(); return editTx(b.dataset.txEdit, b.closest('.pledger')).catch(() => {});
    }
    if ((b = T('[data-rp-all]'))) return rpLoad(b.parentNode, b.dataset.rpAll);
    if ((b = T('[data-rp-by]'))) {
      const u = new URL(location.href);
      if (b.dataset.rpBy === 'project') u.searchParams.set('by', 'project'); else u.searchParams.delete('by');
      const url = u.pathname + u.search;
      return App.rangeReload ? App.rangeReload(url) : (location.href = url);
    }
    if ((b = T('[data-rp]')) && !T('a,button')) return rpToggle(b);
    if ((b = T('[data-tx-restore]'))) {
      if (!await App.confirm((+b.dataset.n).toLocaleString('fa') + ' تراکنش به حالتِ قبل از این تغییر برگردند؟', { okText: 'برگردان' })) return;
      const r = await App.fetchJSON('/finance/api/tx/restore/', { method: 'POST', body: { group: b.dataset.txRestore } });
      App.toast(r.done.toLocaleString('fa') + ' تراکنش برگشت' + (r.skipped ? '؛ ' + r.skipped.toLocaleString('fa') + ' تا بعداً دوباره عوض شده بود و دست نخورد' : '') +
        (r.gone.length ? '؛ این پروژه‌ها دیگر وجود ندارند: ' + r.gone.join('، ') : ''), r.done ? 'ok' : 'warn', 6000);
      return refresh();
    }
    if ((b = T('[data-tx-lost]'))) {
      const all = b.dataset.txLost === 'all';
      if (all && !await App.confirm('همهٔ تراکنش‌هایی که مقدارِ قبلی‌شان معلوم است برگردند؟', { okText: 'برگردان' })) return;
      const r = await App.fetchJSON('/finance/api/tx/restore/', { method: 'POST', body: { lost: all ? 'all' : [+b.dataset.txLost] } });
      App.toast(r.done.toLocaleString('fa') + ' تراکنش برگشت', r.done ? 'ok' : 'warn'); return refresh();
    }
    if ((b = T('[data-fx-state]'))) return setState(b.closest('[data-fin-live]'), b.dataset.fxState);
    if ((b = T('[data-pay-add]'))) {
      const list = b.closest('form').querySelector('[data-pay-items]'), d = list.lastElementChild.cloneNode(true);
      d.querySelectorAll('input').forEach(i => { i.value = ''; }); list.append(d); d.querySelector('input').focus(); return;
    }
    if ((b = T('[data-pay-del]'))) {
      const f = b.closest('form'), it = b.closest('.fx-item');
      if (f.querySelectorAll('.fx-item').length > 1) it.remove(); else it.querySelectorAll('input').forEach(i => { i.value = ''; });
      return paySum(f);
    }
    if ((b = T('[data-pay-remove]'))) {
      if (await App.confirm('حقوقِ این ماه حذف شود؟')) { await App.fetchJSON('/finance/api/payroll/' + b.dataset.payRemove + '/', { method: 'DELETE' }); refresh(); }
      return;
    }
    if ((b = T('[data-copy-month]'))) {
      if (!await App.confirm(b.dataset.msg, { okText: 'ثبت کن' })) return;
      const r = await App.fetchJSON('/finance/api/payroll/copy-month/', { method: 'POST', body: { m: b.dataset.copyMonth, colleagues: b.dataset.ids.split(',') } });
      App.toast('حقوقِ ' + r.made + ' نفر ثبت شد', 'ok'); return refresh();
    }
    if ((b = T('.fx-row')) && !T('a,input,select') && (T('[data-exp-btn]') || !T('button')) && !e.ctrlKey && !e.metaKey) expand(b);
  });
  document.addEventListener('keydown', e => { if ((e.key === 'Enter' || e.key === ' ') && e.target.matches && e.target.matches('[data-rp]')) { e.preventDefault(); rpToggle(e.target); } });
  document.addEventListener('input', e => {
    if (e.target.matches('[data-fx-search]')) filter(e.target.closest('[data-fin-live]'));
    const f = e.target.closest('[data-pay-form]'); if (f) paySum(f);
  });
  document.addEventListener('change', e => { if (e.target.matches('[data-go-month]')) location.href = e.target.value; });
  document.addEventListener('submit', async e => {
    const f = e.target.closest('[data-pay-form]'); if (!f) return;
    e.preventDefault();
    const rows = [...f.querySelectorAll('.fx-item')].map(r => ({ title: r.querySelector('[data-t]').value.trim(), amount: num(r.querySelector('[data-a]').value) }));
    const items = rows.filter(x => x.title || x.amount);
    if (!items.length || items.some(x => !x.title || !x.amount)) return App.toast('عنوان و مبلغِ هر ردیف را بنویس', 'warn');
    const btn = f.querySelector('[type=submit]'); btn.disabled = true;
    try {
      await App.fetchJSON('/finance/api/payroll/', { method: 'POST', body: { colleague: f.dataset.colleague, year: f.dataset.year, month: f.dataset.month, items } });
      App.toast('حقوق ذخیره شد', 'ok'); await refresh();
    } catch (_) { btn.disabled = false; }
  });
  ready(document);
})();
