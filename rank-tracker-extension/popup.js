const $ = (id) => document.getElementById(id);
const fa = (n) => String(n).replace(/\d/g, (d) => "۰۱۲۳۴۵۶۷۸۹"[d]);
const ask = (type, extra) => chrome.runtime.sendMessage({ type, ...extra });
const ERR = {
  config: "این نسخه از پنل دانلود نشده؛ فایل را از پنل بگیر.",
  key: "اتصالِ این نسخه قطع شده؛ فایلِ تازه را از پنل بگیر.",
  network: "پنل در دسترس نیست؛ اینترنت را بررسی کن.",
  server: "پنل جواب نداد؛ کمی بعد دوباره باز کن.",
};
const newer = (a, b) => { const x = a.split("."), y = b.split("."); for (let i = 0; i < 3; i++) if (+x[i] !== +y[i]) return +x[i] > +y[i]; return false; };
const note = (t) => { const p = document.createElement("p"); p.textContent = t; $("list").replaceChildren(p); };

async function go(items, i) {
  await chrome.storage.local.set({ run: { items, i } });
  chrome.tabs.create({ url: "https://www.google.com/search?q=" + encodeURIComponent(items[i].keyword) });
}

(async () => {
  const [info, dom, queue] = await Promise.all([ask("INFO"), ask("DOMAINS", { force: true }), ask("QUEUE")]);
  if (!dom.ok || !queue.ok) {
    $("state").textContent = "وصل نیست"; $("state").className = "err";
    return note(ERR[dom.error || queue.error]);
  }
  $("state").textContent = `وصل به ${info.data.org}`;
  if (newer(dom.data.version, info.data.version)) { $("update").href = info.data.panel + "/seo/extension/"; $("update").hidden = false; }
  const items = queue.data.items, todo = items.filter((x) => !x.today);
  if (!items.length) return note("هنوز کلمهٔ مهمی نیست. در پنل، تبِ «کلمات کلیدی»ِ پروژه، ستارهٔ کلمه را بزن.");
  if (todo.length) {
    $("start").textContent = `بررسیِ ${fa(todo.length)} کلمهٔ امروز`;
    $("start").hidden = false;
    $("start").onclick = () => go(todo, 0);
  }
  const out = [], groups = new Map();
  items.forEach((x) => groups.set(x.project, [...(groups.get(x.project) || []), x]));
  groups.forEach((list, name) => {
    const h = document.createElement("h2"); h.textContent = name; out.push(h);
    list.forEach((x) => {
      const b = document.createElement("button"), s = document.createElement("small");
      b.className = "it"; b.append(x.keyword, s);
      s.textContent = x.today ? "امروز بررسی شد" : x.days === null ? "بررسی نشده" : `${fa(x.days)} روز پیش`;
      if (x.today) s.className = "ok";
      b.onclick = () => go([x], 0);
      out.push(b);
    });
  });
  $("list").replaceChildren(...out);
})();
