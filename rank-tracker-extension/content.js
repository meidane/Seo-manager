// فقط روی صفحهٔ نتایجِ گوگل: جایگاهِ سایت‌های پروژه‌ها را کنارِ نتیجه می‌نویسد و یک درخواست برای هر صفحهٔ نتایج به پنل می‌دهد.
// اگر کاربر از پاپ‌آپ «بررسیِ کلمات مهم» را زده باشد (`run` در storage)، نوارِ پایینِ صفحه کلمهٔ بعدی را جلو می‌برد.
const params = () => new URL(location.href).searchParams;
const fa = (n) => String(n).replace(/\d/g, (d) => "۰۱۲۳۴۵۶۷۸۹"[d]);
const host = (u) => { try { return new URL(u).hostname.replace(/^www\./, "").toLowerCase(); } catch (e) { return ""; } };
const readable = (u) => { try { return decodeURI(u); } catch (e) { return u; } };
const el = (tag, cls, text) => { const x = document.createElement(tag); if (cls) x.className = cls; if (text) x.textContent = text; return x; };
const searchUrl = (q, start) => "https://www.google.com/search?q=" + encodeURIComponent(q) + (start ? "&start=" + start : "");

// هر نتیجهٔ واقعی یک <cite> دارد؛ «People also ask» و بلوک‌های دیگر h3 دارند ولی cite نه، پس شمارش را خراب نمی‌کنند.
function resultLinks() {
  const seen = new Set(), links = [];
  for (const cite of (document.getElementById("search") || document.body).querySelectorAll("cite")) {
    let a = null;
    for (let i = 0, b = cite; i < 8 && b && !a; i++, b = b.parentElement) {
      const h = b.querySelector("a h3");
      if (h) a = h.closest("a");
    }
    if (!a || !a.href || a.closest("#tads, #tadsb, #bottomads")) continue;
    const key = a.href.split("#")[0];
    if (!seen.has(key)) { seen.add(key); links.push(a); }
  }
  return links;
}

function badge(a, position) {
  const h = a.querySelector("h3") || a;
  let b = h.querySelector(".rt-badge");
  if (!b) { b = el("span", "rt-badge"); h.appendChild(b); }
  b.textContent = "جایگاه " + fa(position);
  return b;
}

const done = new Set();   // دامنه‌هایی که در همین صفحه گزارش شده‌اند
let found = [];

async function scan() {
  const q = (params().get("q") || "").trim();
  // site: و مانندش بررسیِ ایندکس است نه جستجوی کلمه؛ تب‌های تصویر/ویدیو/خبر هم جایگاهِ وب نیستند
  if (!q || /(^|\s)-?(site|inurl|intitle|intext|filetype|cache|related|link):/i.test(q)) return;
  if (params().get("tbm") || !["", "14"].includes(params().get("udm") || "")) return;
  const r = await chrome.runtime.sendMessage({ type: "DOMAINS" });
  if (!r || !r.ok) return bar(q, r && r.error);
  const offset = parseInt(params().get("start") || "0", 10) || 0, fresh = [];
  resultLinks().forEach((a, i) => {
    const h = host(a.href), d = r.data.domains.find((x) => h === x.domain || h.endsWith("." + x.domain));
    if (!d || done.has(d.domain)) return;
    done.add(d.domain);
    const position = offset + i + 1;
    fresh.push({ url: readable(a.href), position, domain: d.domain, b: badge(a, position) });
  });
  if (fresh.length) {
    found = found.concat(fresh);
    const s = await chrome.runtime.sendMessage({ type: "RANK", payload: { keyword: q, results: fresh.map(({ url, position }) => ({ url, position })) } });
    fresh.forEach((f, i) => {
      const x = s && s.ok && s.data.results[i];
      if (!x) { f.b.classList.add("rt-off"); f.b.title = "در پنل ثبت نشد"; return; }
      f.b.title = "در پنل ثبت شد";
      if (x.starred) f.b.prepend(el("i", "rt-star", "★ "));
      if (x.change) f.b.append(el("i", x.change > 0 ? "rt-up" : "rt-down", (x.change > 0 ? " ▲" : " ▼") + fa(Math.abs(x.change))));
    });
  }
  bar(q);
}

async function bar(q, error) {
  const { run } = await chrome.storage.local.get("run");
  const old = document.querySelector(".rt-bar"), item = run && run.items[run.i];
  if (old) old.remove();
  if (!item || item.keyword.trim() !== q) return;
  const hit = found.find((f) => f.domain === item.domain), start = parseInt(params().get("start") || "0", 10) || 0;
  const box = el("div", "rt-bar"), last = run.i + 1 >= run.items.length;
  const btn = (text, cls, fn) => { const b = el("button", cls, text); b.onclick = fn; box.append(b); };
  box.append(el("b", "", item.keyword), el("span", "", `${item.project}، ${fa(run.i + 1)} از ${fa(run.items.length)}`));
  box.append(el("span", hit ? "rt-ok" : "rt-no", error ? "به پنل وصل نشد" : hit ? "جایگاه " + fa(hit.position) + " ثبت شد" : "در این صفحه نبود"));
  if (!hit && start < 90) btn("صفحهٔ بعدِ گوگل", "", () => { location.href = searchUrl(q, start + 10); });
  btn(last ? "تمام" : "کلمهٔ بعدی", "rt-main", async () => {
    if (last) { await chrome.storage.local.remove("run"); return box.remove(); }
    await chrome.storage.local.set({ run: { ...run, i: run.i + 1 } });
    location.href = searchUrl(run.items[run.i + 1].keyword);
  });
  if (!last) btn("توقف", "", async () => { await chrome.storage.local.remove("run"); box.remove(); });
  document.body.append(box);
}

setTimeout(scan, 600);
let timer;
const area = document.getElementById("search");
// نشانِ خودمان هم تغییرِ DOM است؛ فقط وقتی نتیجهٔ تازه آمد دوباره بشمار
if (area) new MutationObserver((ms) => {
  if (ms.every((m) => [...m.addedNodes].every((n) => n.nodeType !== 1 || /\brt-/.test(n.className)))) return;
  clearTimeout(timer);
  timer = setTimeout(scan, 800);
}).observe(area, { childList: true, subtree: true });
