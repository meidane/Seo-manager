/* ═══════════════════════════════════════════════════════════
   app.js — ابزارهای پایه‌ی فرانت: CSRF، fetchJSON، مودال، توست، تأیید
   بدون هیچ کتابخانه‌ای؛ Vanilla JS.
   ═══════════════════════════════════════════════════════════ */
(function () {
  'use strict';

  /* ── CSRF ── یک‌بار خوانده می‌شود و به همه‌ی درخواست‌های AJAX می‌چسبد ── */
  function getCookie(name) {
    const m = document.cookie.match('(^|;)\\s*' + name + '\\s*=\\s*([^;]+)');
    return m ? decodeURIComponent(m.pop()) : '';
  }
  const CSRF = getCookie('csrftoken');

  /* ── جلوگیری از دابل‌کلیک ── دکمه‌ای که fetchJSON را آغاز می‌کند تا پایانِ درخواست
     غیرفعال + لودینگ می‌شود. چون disable هم‌زمان (sync) در ابتدای fetchJSON انجام
     می‌شود (پیش از اولین await، درونِ همان onclick)، کلیک‌های سریعِ بعدی روی همان دکمه
     اصلاً شلیک نمی‌شوند و رکوردِ تکراری ساخته نمی‌شود. ── */
  let _lastBtn = null, _lastBtnAt = 0;
  document.addEventListener('click', (e) => {
    const b = e.target.closest && e.target.closest('button, .btn');
    if (b) { _lastBtn = b; _lastBtnAt = Date.now(); }
  }, true);
  function claimButton() {
    const b = _lastBtn;
    _lastBtn = null;
    return (b && !b.disabled && Date.now() - _lastBtnAt < 2500) ? b : null;
  }

  /* ── fetchJSON ── لایه‌ی نازک روی fetch با مدیریت خطا و CSRF ── */
  async function fetchJSON(url, options = {}) {
    const btn = claimButton();
    if (btn) { btn.disabled = true; btn.classList.add('is-loading'); }
    try {
      const opts = Object.assign(
        {
          method: 'GET',
          headers: {},
          credentials: 'same-origin',
        },
        options
      );
      opts.headers = Object.assign(
        {
          'X-Requested-With': 'XMLHttpRequest',
          'X-CSRFToken': CSRF,
        },
        opts.headers
      );

      // بدنه‌ی آبجکت را به JSON تبدیل کن مگر FormData باشد
      if (opts.body && !(opts.body instanceof FormData) && typeof opts.body === 'object') {
        opts.headers['Content-Type'] = 'application/json';
        opts.body = JSON.stringify(opts.body);
      }

      const res = await fetch(url, opts);
      const ct = res.headers.get('content-type') || '';
      const data = ct.includes('application/json') ? await res.json() : await res.text();

      if (!res.ok) {
        const msg = (data && data.detail) || 'خطا در ارتباط با سرور';
        toast(msg, 'err');
        throw { status: res.status, data };
      }
      return data;
    } finally {
      if (btn) { btn.disabled = false; btn.classList.remove('is-loading'); }
    }
  }

  /* ── توست ── اعلان گوشه‌ی پایین-چپ ── */
  function ensureToastWrap() {
    let wrap = document.querySelector('.toast-wrap');
    if (!wrap) {
      wrap = document.createElement('div');
      wrap.className = 'toast-wrap';
      document.body.appendChild(wrap);
    }
    return wrap;
  }
  function toast(message, type = '', timeout = 3200) {
    const wrap = ensureToastWrap();
    const el = document.createElement('div');
    el.className = 'toast glass ' + type;
    el.textContent = message;
    wrap.appendChild(el);
    setTimeout(() => {
      el.style.opacity = '0';
      el.style.transform = 'translateY(12px)';
      setTimeout(() => el.remove(), 200);
    }, timeout);
  }

  /* ── مودال ── باز/بسته کردن مودال عمومی ── */
  function ensureModalRoot() {
    let root = document.getElementById('modal-root');
    if (!root) {
      root = document.createElement('div');
      root.id = 'modal-root';
      root.className = 'modal-backdrop';
      root.innerHTML = '<div class="modal glass"></div>';
      document.body.appendChild(root);
      // کلیکِ بیرونِ مودال فقط وقتی می‌بندد که چیزی توی مودال تغییر نکرده باشد
      // (`data-dirty`، با اولین input/change ست می‌شود)؛ اگر داده دستکاری شده، فقط
      // دکمه‌ی × یا انصراف می‌بندد تا چیزی یک‌دفعه از دست نرود.
      root.addEventListener('click', (e) => {
        if (e.target === root && root.dataset.dirty !== '1') closeModal();
      });
      root.addEventListener('input', () => { root.dataset.dirty = '1'; });
      root.addEventListener('change', () => { root.dataset.dirty = '1'; });
    }
    return root;
  }
  function openModal(html, opts) {
    const root = ensureModalRoot();
    const box = root.querySelector('.modal');
    // کلاسِ عرض هر بار ری‌ست می‌شود تا مودالِ عادیِ بعدی پهن نماند — ولی `glass`
    // (پس‌زمینه/بوردر/سایهٔ مودال) باید بماند، وگرنه مودال بی‌پس‌زمینه و شفاف می‌شود.
    box.className = 'modal glass' + (opts && opts.wide ? ' modal-wide' : '');
    box.innerHTML = html;
    root.dataset.dirty = '';
    root.classList.add('open');
    initMoney(root);  // ویرگول‌دارکردنِ مقادیرِ اولیه‌ی اینپوت‌های مبلغ درونِ مودال
    // یک state در history می‌گذاریم تا دکمه‌ی «بازگشت»ِ گوشی/مرورگر مودال را ببندد،
    // نه اینکه صفحه را عوض کند. (فقط اگر از قبل نگذاشته‌ایم)
    try { if (!(history.state && history.state.appModal)) history.pushState({ appModal: true }, ''); } catch (_) {}
    return root;
  }
  function closeModal() {
    const root = document.getElementById('modal-root');
    if (root) root.classList.remove('open');
    // اگر با × / انصراف بستیم و stateِ مودال هنوز روی history است، آن را pop کن
    try { if (history.state && history.state.appModal) history.back(); } catch (_) {}
  }
  // دکمه‌ی بازگشتِ گوشی/مرورگر: اگر مودال باز است فقط ببندش (صفحه عوض نشود)
  window.addEventListener('popstate', () => {
    const root = document.getElementById('modal-root');
    if (root && root.classList.contains('open')) root.classList.remove('open');
  });

  /* ── تأیید ── جایگزین confirm بومی با ظاهر شیشه‌ای ── */
  // تأیید روی یک لایه‌ی مستقل (نه modal-root مشترک) باز می‌شود تا اگر از داخلِ یک مودالِ
  // بازِ دیگر (مثلاً حذفِ گزارشِ کار در مودالِ تسک) صدا زده شد، مودالِ زیرین را نابود نکند
  // — قبلاً چون هر دو از یک `modal-root` استفاده می‌کردند، تأیید محتوای مودالِ تسک را
  // جایگزین می‌کرد و لیستِ گزارش‌ها از DOM می‌رفت (باگِ «دکمهٔ حذفِ گزارش کار نمی‌کند»).
  function confirmDialog(message, { okText = 'تأیید', cancelText = 'انصراف' } = {}) {
    return new Promise((resolve) => {
      const layer = document.createElement('div');
      layer.className = 'modal-backdrop open';
      layer.style.zIndex = '200';   // بالای modal-root (۱۰۰)
      layer.innerHTML =
        `<div class="modal glass" style="max-width:400px">
           <div class="modal-b" style="text-align:center">
             <p style="font-size:14px;margin:8px 0 18px">${message}</p>
             <div style="display:flex;gap:8px;justify-content:center">
               <button class="btn" data-act="cancel">${cancelText}</button>
               <button class="btn btn-p" data-act="ok">${okText}</button>
             </div>
           </div>
         </div>`;
      document.body.appendChild(layer);
      const done = (val) => { layer.remove(); resolve(val); };
      layer.querySelector('[data-act="ok"]').onclick = () => done(true);
      layer.querySelector('[data-act="cancel"]').onclick = () => done(false);
      layer.addEventListener('click', (e) => { if (e.target === layer) done(false); });
    });
  }

  /* ── اینپوت مبالغ ── نمایشِ سه‌تاسه‌تا با ویرگول موقعِ تایپ (کلاسِ `money`) ──
     گروه‌بندی مستقل از خط (لاتین/فارسی). بک‌اند (`parse_amount`) و فرمِ فاکتور
     (`toNum`) ویرگول را پاک می‌کنند؛ برای فرمِ نیتیوِ Django هم روی submit پاک می‌شود. */
  function groupDigits(s) {
    s = String(s);
    const neg = /-/.test(s) ? '-' : '';   // منفی مجاز است (مثلاً کسری/برداشت در ردیفِ حقوق)
    const d = (s.match(/[\d۰-۹]/g) || []).join('');
    let out = '';
    for (let i = 0; i < d.length; i++) {
      if (i > 0 && (d.length - i) % 3 === 0) out += ',';
      out += d[i];
    }
    return neg + out;   // «-» تنها (حینِ تایپ) هم نگه داشته می‌شود
  }
  function formatMoneyInput(el) {
    const before = (el.value.slice(0, el.selectionStart).match(/[\d۰-۹]/g) || []).length;
    el.value = groupDigits(el.value);
    let pos = 0, seen = 0;
    while (pos < el.value.length && seen < before) {
      if (/[\d۰-۹]/.test(el.value[pos])) seen++;
      pos++;
    }
    try { el.setSelectionRange(pos, pos); } catch (_) { /* اینپوت‌های بدونِ selection */ }
  }
  function initMoney(root) {
    (root || document).querySelectorAll('input.money').forEach((el) => {
      if (el.value) el.value = groupDigits(el.value);
    });
  }
  document.addEventListener('input', (e) => {
    if (e.target.matches && e.target.matches('input.money')) formatMoneyInput(e.target);
  });
  // فرمِ نیتیو (submit واقعی مثلِ فرمِ پروژه): ویرگول پاک و ارقام لاتین شود تا Django بخواند
  document.addEventListener('submit', (e) => {
    if (!e.target || !e.target.querySelectorAll) return;
    e.target.querySelectorAll('input.money').forEach((el) => {
      const v = el.value.replace(/[۰-۹]/g, (d) => '۰۱۲۳۴۵۶۷۸۹'.indexOf(d));
      const neg = /-/.test(v) ? '-' : '';   // منفی را حفظ کن (parse_amount هم منفی می‌پذیرد)
      el.value = neg + v.replace(/[^\d]/g, '');
    });
  }, true);
  document.addEventListener('DOMContentLoaded', () => initMoney(document));

  /* ── تمِ روشن/تیره ── منبعِ واحد؛ localStorage نگه می‌دارد، data-theme روی <html> ست می‌شود.
     پیش‌فرض «تیره» (بدونِ data-theme). فقط متغیرهای CSS عوض می‌شوند (style.css). */
  function currentTheme() { return document.documentElement.getAttribute('data-theme') || 'dark'; }
  function applyTheme(t) {
    if (t === 'light') document.documentElement.setAttribute('data-theme', 'light');
    else document.documentElement.removeAttribute('data-theme');
    try { localStorage.setItem('theme', t); } catch (e) { /* private mode */ }
    // برچسب/آیکنِ دکمه‌ها را هم‌گام کن (سایدبار + هر کنترلِ دیگر)
    const next = t === 'light' ? 'dark' : 'light';
    document.querySelectorAll('[data-theme-label]').forEach((el) => { el.textContent = next === 'light' ? 'تمِ روشن' : 'تمِ تیره'; });
    document.querySelectorAll('[data-theme-ico]').forEach((el) => { el.innerHTML = icon(t === 'light' ? 'sun' : 'moon'); });
    document.querySelectorAll('[data-theme-radio]').forEach((el) => { el.checked = el.value === t; });
  }
  function toggleTheme() { applyTheme(currentTheme() === 'light' ? 'dark' : 'light'); }
  document.addEventListener('click', (e) => {
    if (e.target.closest('#theme-toggle')) { e.preventDefault(); toggleTheme(); }
    const r = e.target.closest('[data-theme-radio]');
    if (r) applyTheme(r.value);
  });
  document.addEventListener('DOMContentLoaded', () => applyTheme(currentTheme()));

  // سلولِ جدولی که فقط «۰»/«—» دارد کم‌رنگ شود تا عددهای واقعی دیده شوند (جدول‌های آماری پر از صفرند).
  // فقط سلولِ متنیِ خالص (بدونِ input/select/button)؛ ردیف‌های لودِ تنبل/اجاکسی هم با observer.
  const ZERO = new Set(['0', '۰', '—', '-', '–', '0:00', '۰:۰۰', '0%', '۰٪']);
  function markZeros(rootEl) {
    if (!rootEl.querySelectorAll) return;
    rootEl.querySelectorAll('td').forEach((td) => {
      if (td.querySelector('input,select,button,textarea,svg,img')) return;
      td.classList.toggle('is-zero', ZERO.has(td.textContent.trim()));
    });
  }
  document.addEventListener('DOMContentLoaded', () => {
    markZeros(document);
    // فقط گره‌های تازه (نه کلِ صفحه) — تایمرِ ثانیه‌ای هم متن عوض می‌کند و نباید هر ثانیه کلِ جدول‌ها اسکن شوند
    new MutationObserver((ms) => ms.forEach((m) => m.addedNodes.forEach((n) => {
      if (n.nodeType !== 1) return;
      if (n.tagName === 'TD') markZeros(n.parentNode); else if (n.tagName === 'TR' || n.querySelector('td')) markZeros(n);
    }))).observe(document.body, { childList: true, subtree: true });
  });

  /* ── دعوت‌نامه‌ها ── بنرِ سراسری + صفحه‌ی /invites/ هر دو از این دلیگیت استفاده می‌کنند ── */
  document.addEventListener('click', (e) => {
    const btn = e.target.closest('.invite-accept, .invite-reject');
    if (!btn) return;
    fetchJSON(btn.dataset.url, { method: 'POST' })
      .then(() => window.location.reload())
      .catch(() => {});
  });

  /* ── تاریخِ نسبی (امروز/فردا/۳ روز بعد) — همسان با فیلترِ reldate در پایتون ── */
  // jalaali-js toGregorian (فشرده، آزموده) — jy/jm/jd یک‌مبنا → {gy,gm,gd}
  function jToG(jy, jm, jd) {
    jy += 1595;
    let days = -355668 + 365 * jy + ~~(jy / 33) * 8 + ~~(((jy % 33) + 3) / 4) + jd +
      (jm < 7 ? (jm - 1) * 31 : (jm - 7) * 30 + 186);
    let gy = 400 * ~~(days / 146097); days %= 146097;
    if (days > 36524) { gy += 100 * ~~(--days / 36524); days %= 36524; if (days >= 365) days++; }
    gy += 4 * ~~(days / 1461); days %= 1461;
    if (days > 365) { gy += ~~((days - 1) / 365); days = (days - 1) % 365; }
    let gd = days + 1;
    const leap = (gy % 4 === 0 && gy % 100 !== 0) || gy % 400 === 0;
    const sal = [0, 31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
    let gm = 0;
    for (gm = 1; gm <= 12 && gd > sal[gm]; gm++) gd -= sal[gm];
    return { gy, gm, gd };
  }
  function relDate(jalaliStr) {
    const s = String(jalaliStr || '').replace(/[۰-۹]/g, (d) => '۰۱۲۳۴۵۶۷۸۹'.indexOf(d));
    const m = s.match(/(\d{4})[\/\-](\d{1,2})[\/\-](\d{1,2})/);
    if (!m) return '';
    const g = jToG(+m[1], +m[2], +m[3]);
    const d = new Date(g.gy, g.gm - 1, g.gd); d.setHours(0, 0, 0, 0);
    const today = new Date(); today.setHours(0, 0, 0, 0);
    const diff = Math.round((d - today) / 86400000);
    if (diff === 0) return 'امروز';
    if (diff === 1) return 'فردا';
    if (diff === -1) return 'دیروز';
    if (diff > 0) return diff + ' روز بعد';       // همیشه نسبی، هر چقدر هم دور
    return (-diff) + ' روز قبل';                    // تاریخِ اصلی در هاور (title) است
  }

  /* ── بارگذاریِ اجاکسیِ ناحیهٔ وابسته به بازهٔ تاریخ (بدونِ رفرشِ صفحه) ──
     صفحه یک `[data-range-scope]` می‌گذارد دورِ ناحیه‌ای که به بازه وابسته است و ویو با
     `?partial=1` فقط همان ناحیه را رندر می‌کند. نوارِ تاریخ (`_daterange_bar.html`) این را
     صدا می‌زند. هندلرهای صفحه باید delegated روی یک جدِّ ثابتِ بیرونِ scope باشند تا بعد از
     swap زنده بمانند (وگرنه صفحه `window.rangeReload` سفارشیِ خودش را تعریف می‌کند). */
  // چیپِ فعال و متنِ نوارِ تاریخ را از مارکرِ `[data-range-key]`ِ داخلِ ناحیهٔ swapشده
  // به‌روز می‌کند (چون نوار بیرونِ ناحیه است و با swap عوض نمی‌شود).
  function syncRangeBar(scope) {
    const m = (scope || document).querySelector('[data-range-key]');
    if (!m) return;
    const key = m.getAttribute('data-range-key'), note = m.getAttribute('data-range-note') || '';
    document.querySelectorAll('.range-bar').forEach(function (bar) {
      bar.querySelectorAll('.range a').forEach(function (a) {
        a.classList.toggle('on', a.getAttribute('data-rkey') === key);
      });
      const noteEl = bar.querySelector('.range-note');
      if (noteEl) noteEl.textContent = note;
    });
  }

  let _rangeSeq = 0;
  async function rangeReload(url, opts) {
    const scope = document.querySelector('[data-range-scope]');
    if (!scope) { location.href = url; return; }
    if (!(opts && opts.push === false)) { try { history.pushState(null, '', url); } catch (_) {} }
    scope.classList.add('is-loading');
    const seq = ++_rangeSeq;
    try {
      const u = new URL(url, location.origin);
      u.searchParams.set('partial', '1');
      const html = await fetch(u.toString(), { headers: { 'X-Requested-With': 'XMLHttpRequest' }, credentials: 'same-origin' }).then(r => r.text());
      if (seq !== _rangeSeq) return;
      scope.innerHTML = html;
      if (window.RichSelect) RichSelect.init(scope);
      initMoney(scope);
      syncRangeBar(scope);
      document.dispatchEvent(new CustomEvent('range:swapped', { detail: { scope } }));
    } catch (_) { location.href = url; }
    finally { scope.classList.remove('is-loading'); }
  }
  // back/forward: اگر صفحه از `[data-range-scope]` استفاده می‌کند (نه هوکِ سفارشیِ خودش)،
  // ناحیه را با URLِ جدید دوباره swap کن (بدونِ pushِ دوباره).
  window.addEventListener('popstate', function () {
    if (typeof window.rangeReload === 'function') return;  // صفحه خودش مدیریت می‌کند
    if (document.querySelector('[data-range-scope]')) rangeReload(location.href, { push: false });
  });

  /* ── نمای عمومی ── */
  // آیکنِ SVG از اسپرایت (همان `{% icon %}`ِ تمپلیت؛ فهرست: core/icons.py) — به‌جای ایموجی
  function icon(name, cls) {
    return '<svg class="ic' + (cls ? ' ' + cls : '') + '" aria-hidden="true"><use href="' + (window.ICON_SPRITE || '/static/img/icons.svg') + '#' + name + '"/></svg>';
  }

  /* ── ردیف‌های کلیکی = لینکِ واقعی ──
     ردیفی که با `onclick="location.href='…'"` باز می‌شود (یا `[data-row-link]` که داخلش لینک دارد):
     Ctrl/⌘/کلیکِ وسط → تبِ جدید؛ و با رفتنِ ماوس روی هر خانه، متنش در یک <a> واقعی می‌نشیند تا
     کلیک‌راست → «باز کردن در تبِ جدید» هم کار کند. */
  const ROW_SEL = '[onclick*="location.href"],[data-row-link],tr[data-open-row],.cat-row,.fx-row,.bank-card';
  const BUSY = 'a[href],button,input,select,textarea,label,[contenteditable]';
  function rowUrl(row) {
    const m = (row.getAttribute('onclick') || '').match(/location\.href\s*=\s*['"]([^'"]+)['"]/);
    if (m) return m[1];
    const a = row.querySelector('.row-act') || row.querySelector('a[href]');
    return a ? a.getAttribute('href') : '';
  }
  function rowOf(e) {
    if (!e.target.closest || e.target.closest(BUSY)) return null;
    const row = e.target.closest(ROW_SEL);
    return row && !row.matches('button') ? row : null;
  }
  function newTab(e) {
    if (!(e.button === 1 || (e.button === 0 && (e.ctrlKey || e.metaKey)))) return;
    const row = rowOf(e), url = row && rowUrl(row);
    if (!url) return;
    e.preventDefault(); e.stopPropagation();
    window.open(url, '_blank', 'noopener');
  }
  document.addEventListener('click', newTab, true);
  document.addEventListener('auxclick', newTab, true);
  // کلِ ردیفِ `tr[data-open-row]` = همان آیکنِ `.row-act`ِ خودش (فاکتور/حقوق/تراکنش)
  document.addEventListener('click', (e) => {
    const row = e.target.closest && !e.target.closest(BUSY) && e.target.closest('tr[data-open-row]');
    const act = row && row.querySelector('.row-act');
    if (act && !String(getSelection())) act.click();
  });
  document.addEventListener('mousedown', (e) => { if (e.button === 1 && rowOf(e)) e.preventDefault(); });
  document.addEventListener('pointerover', (e) => {
    const td = e.pointerType !== 'touch' && e.target.closest && e.target.closest('td');
    if (!td || td.dataset.lk || td.querySelector(BUSY) || !td.textContent.trim()) return;
    const row = td.closest('tr[onclick*="location.href"]');
    if (!row) return;
    td.dataset.lk = '1';
    const a = document.createElement('a');
    a.href = rowUrl(row); a.className = 'row-a'; a.tabIndex = -1;
    a.addEventListener('click', (ev) => { if (!ev.ctrlKey && !ev.metaKey && !ev.shiftKey) ev.preventDefault(); else ev.stopPropagation(); });
    a.append(...td.childNodes); td.append(a);
  });

  window.App = {
    icon,
    csrf: CSRF,
    fetchJSON,
    toast,
    openModal,
    closeModal,
    confirm: confirmDialog,
    relDate,
    setTheme: applyTheme,
    toggleTheme,
    initMoney,
    rangeReload,
    syncRangeBar,
  };
})();
