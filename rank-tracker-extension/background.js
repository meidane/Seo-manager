// تنها جایی که با پنل حرف می‌زند؛ کلید هیچ‌وقت به صفحهٔ گوگل (content.js) نمی‌رسد.
importScripts("config.js");

const CACHE_MS = 10 * 60 * 1000;

async function api(path, body) {
  if (!RT_CONFIG.panel || !RT_CONFIG.key) return { ok: false, error: "config" };
  try {
    const res = await fetch(RT_CONFIG.panel + "/seo/api/" + path, {
      method: body ? "POST" : "GET",
      headers: { Authorization: "Token " + RT_CONFIG.key, ...(body && { "Content-Type": "application/json" }) },
      body: body && JSON.stringify(body),
      credentials: "omit",
    });
    const data = await res.json().catch(() => null);
    if (res.status === 401) return { ok: false, error: "key" };
    return res.ok && data ? { ok: true, data } : { ok: false, error: "server" };
  } catch (e) {
    return { ok: false, error: "network" };
  }
}

// service worker مدام خاموش می‌شود؛ کش باید در storage باشد نه حافظه
async function domains(force) {
  const { dom } = await chrome.storage.local.get("dom");
  if (!force && dom && dom.key === RT_CONFIG.key && Date.now() - dom.at < CACHE_MS) return { ok: true, data: dom.data };
  const r = await api("tracked-domains/");
  if (r.ok) await chrome.storage.local.set({ dom: { at: Date.now(), key: RT_CONFIG.key, data: r.data } });
  return r;
}

const HANDLERS = {
  DOMAINS: (m) => domains(m.force),
  QUEUE: () => api("ext/queue/"),
  RANK: (m) => api("rank-ingest/", m.payload),
  INFO: async () => ({ ok: true, data: { org: RT_CONFIG.org, panel: RT_CONFIG.panel, version: chrome.runtime.getManifest().version } }),
};

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  const h = HANDLERS[msg.type];
  if (!h) return false;
  h(msg).then(reply);
  return true;
});
