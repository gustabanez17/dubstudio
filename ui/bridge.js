// Bridge for the Rust (Tauri) window: the page is served by the Python backend on 127.0.0.1 and reaches it over
// HTTP instead of pywebview. It recreates window.pywebview.api, so app.js works the same in both windows.
// Does nothing when opened by pywebview (file://) or in the demo (no token).
(function () {
  if (!location.protocol.startsWith("http")) return;
  const fromHash = new URLSearchParams(location.hash.slice(1)).get("t");
  if (fromHash) { sessionStorage.setItem("dub_token", fromHash); history.replaceState(null, "", location.pathname); }
  const token = sessionStorage.getItem("dub_token");
  if (!token) return;

  const callPy = async (name, args) => {
    const r = await fetch(`/api/${name}`, {
      method: "POST", headers: { "Content-Type": "application/json", "X-Dubstudio-Token": token }, body: JSON.stringify({ args }),
    });
    const out = await r.json().catch(() => ({ ok: false, error: `Erro ${r.status} ao falar com o app.` }));
    if (!out.ok) throw new Error(out.error);
    return out.result;
  };
  window.pywebview = { api: new Proxy({}, { get: (_, name) => (typeof name === "string" ? (...args) => callPy(name, args) : undefined) }) };

  // pushes from Python: progress of background tasks and live translations
  const events = new EventSource(`/events?t=${encodeURIComponent(token)}`);
  events.onmessage = (e) => {
    const m = JSON.parse(e.data);
    try {
      if (m.type === "task" && window.onTask) window.onTask(...m.args);
      else if (m.type === "event" && window.onEvent) window.onEvent(...m.args);
    } catch (err) { console.error(err); }
  };

  window.addEventListener("DOMContentLoaded", () => window.dispatchEvent(new Event("pywebviewready")));
})();
