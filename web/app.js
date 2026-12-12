const api = async (path, body) => {
  const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) { toast(typeof data.detail === "string" ? data.detail : `request failed (${r.status})`); return null; }
  return data;
};
const picked = new Set(["greenhouse", "remoteok", "hn"]);
let refreshTimer = null;

function toast(text) {
  const t = $("#toast");
  t.textContent = text;
  t.classList.add("show");
  clearTimeout(t._t);
  t._t = setTimeout(() => t.classList.remove("show"), 4200);
}

async function refresh() {
  const s = await api("/api/state");
  if (!s) return;
  const c = s.counts, posts = Object.values(c).reduce((a, b) => a + b, 0);
  Stats.render({
    posts, done: c.done || 0, waiting: (c.queued || 0) + (c.retry || 0), records: s.clusters.length,
    merged: s.clusters.reduce((a, k) => a + k.members.length - 1, 0) + s.exact_dups,
    retries: s.stats.retries, dead: c.dead || 0, usd: s.usd,
  });
  Pipe.set("dead", c.dead || 0);
  Pipe.set("dup", s.exact_dups);
  Pipe.set("retry", c.retry || 0);
  Pipe.set("queue", (c.queued || 0) + (c.retry || 0) + (c.running || 0));
  Pipe.setMs(s.avg_ms);
  Records.render(s.clusters);
  renderControls(s);
  Workers.sync(Object.keys(s.workers));
  $("#redrive").disabled = !c.dead;
  setDemo(s.demo);
}
const soon = () => { if (!refreshTimer) refreshTimer = setTimeout(() => { refreshTimer = null; refresh(); }, 250); };

function setDemo(on) {
  document.body.classList.toggle("demo-on", on);
  for (const id of ["#demo", "#fetch", "#fixtures", "#samples", "#reset"]) $(id).disabled = on;
  $("#demo").textContent = on ? "Demo playing…" : "▶ Play demo";
}

function caption(step, text) {
  const el = $("#caption");
  el.textContent = text;
  el.dataset.step = step;
  replay(el, "show");
}

function renderControls(s) {
  const all = { rules: "rules (free)", local: "local model (optional)", claude: "Claude Haiku (optional)" };
  const labels = s.public ? { rules: all.rules } : all;
  $("#extractor").innerHTML = Object.entries(labels).map(([k, l]) =>
    `<button data-ex="${k}" class="${s.settings.extractor === k ? "on" : ""}" ${s.modes.includes(k) ? "" : "disabled"}>${l}</button>`).join("");
  $("#exhint").textContent = {
    rules: "Default. Regex and word lists: instant and free, but misses anything phrased differently.",
    local: "A local model through Ollama. Free, a few seconds per post.",
    claude: "Claude Haiku with a forced tool call. A fraction of a cent per post.",
  }[s.settings.extractor] + (s.public ? " This public demo runs the rules extractor only."
    : s.modes.length < 3 ? " Greyed out: needs Ollama running, or ANTHROPIC_API_KEY." : "");
  $("#evalBtns").innerHTML = s.modes.map((m) => `<button class="btn" data-eval="${m}">Run eval: ${labels[m]}</button>`).join("");
  $("#workers").value = s.settings.workers; $("#wv").textContent = s.settings.workers;
}

function onStage(e) {
  const s = e.stage;
  if (s === "done") {
    const matches = (e.matches || []).map((m) => m.source);
    Flow.move(e.post, e.source, e.exact_dup_of ? "dup" : "store", { leaving: true, merge: matches });
    Workers.idle(e.worker);
    if (e.exact_dup_of) Log.add(`${e.worker} ${e.post} is an exact copy of ${e.exact_dup_of}, skipped`, "c");
    else { Pipe.bump("store"); Log.add(`${e.worker} done ${e.post}${matches.length ? `, matches ${e.matches.map((m) => m.with).join(", ")}` : ""}`, "g"); }
  } else if (s === "retry" || s === "dead") {
    Flow.move(e.post, e.source, s);
    Workers.idle(e.worker);
    replay(Pipe.node(s), "flash");
    Log.add(s === "retry" ? `${e.worker} ${e.post} failed: ${e.error}. try ${e.attempts}/3 again in ${e.delay}s`
      : `${e.worker} ${e.post} gave up: ${e.error}`, s === "retry" ? "r" : "x");
  } else {
    Flow.move(e.post, e.source, s);
    if (s !== "store") Pipe.bump(s);
    Workers.stage(e.worker, s, e.ms, e.title, e.source);
    if (s === "extract") Log.add(`${e.worker} extract ${e.post}`);
    return;
  }
  soon();
}

function onEvent(e) {
  if (e.kind === "fetched") { Flow.move(e.post, e.source, "queue"); Pipe.bump("fetch"); soon(); }
  else if (e.kind === "stage") onStage(e);
  else if (e.kind === "worker") {
    if (e.state === "killed") {
      Workers.kill(e.worker, e.post, e.lease_s);
      if (e.post) Flow.hold(e.post);
      Log.add(`${e.worker} was killed${e.post ? ` holding ${e.post}` : ""}`, "x");
    } else { Workers.idle(e.worker); Log.add(`${e.worker} is up`, "g"); }
  } else if (e.kind === "recovered") {
    toast(`${e.worker} took over ${e.post}: ${e.dead_worker} died holding it, and its lease ran out`);
    Workers.recovered(e.worker);
    Flow.ring("clean", "#22d3ee", `${e.worker} recovered it`);
    Log.add(`${e.worker} recovered ${e.post} from dead ${e.dead_worker}`, "c");
  } else if (e.kind === "source") {
    if (e.state === "offline") toast(`${e.source} is unreachable, using ${e.count} bundled sample posts`);
    Log.add(`${e.source}: ${e.state === "offline" ? `unreachable (${e.error}), ${e.count} bundled samples` : `${e.state}${e.count != null ? `, ${e.count} posts` : ""}`}`, e.state === "offline" ? "r" : "c");
  } else if (e.kind === "demo") { caption(e.step, e.text); setDemo(e.step !== "done"); soon(); }
  else if (e.kind === "reset") { Pipe.reset(); Workers.reset(); $("#log").innerHTML = ""; $("#caption").classList.remove("show"); Records.close(); soon(); }
  else if (e.kind === "settings" || e.kind === "redrive") soon();
}

function bind() {
  $("#sources").innerHTML = ["greenhouse", "lever", "remoteok", "hn"].map((k) =>
    `<span class="chip ${picked.has(k) ? "on" : ""}" data-src="${k}" role="button" tabindex="0"><i style="background:${SRC_COLORS[k]}"></i>${k}</span>`).join("");
  document.addEventListener("click", async (ev) => {
    const t = ev.target.closest("button, [data-src]");
    if (!t) return;
    if (t.id === "demo") { if (await api("/api/demo", {})) $(".pipe-card").scrollIntoView({ behavior: still.matches ? "auto" : "smooth", block: "start" }); }
    else if (t.dataset.src) { picked.has(t.dataset.src) ? picked.delete(t.dataset.src) : picked.add(t.dataset.src); t.classList.toggle("on"); }
    else if (t.id === "fetch") { api("/api/run", { sources: [...picked], limit: 8 }); }
    else if (t.id === "fixtures") api("/api/fixtures", {});
    else if (t.id === "samples") api("/api/samples", {});
    else if (t.id === "reset") api("/api/reset", {});
    else if (t.id === "redrive") { await api("/api/redrive", {}); soon(); }
    else if (t.dataset.ex) { await api("/api/settings", { extractor: t.dataset.ex }); refresh(); }
    else if (t.dataset.kill) api(`/api/kill/${t.dataset.kill}`, {});
    else if (t.dataset.eval) Evals.run(t.dataset.eval);
    else if (t.dataset.c) Records.open(+t.dataset.c);
    else if (t.dataset.post) Records.post(t.dataset.post);
    else if (t.id === "dClose") Records.close();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") Records.close();
    if ((e.key === "Enter" || e.key === " ") && e.target.dataset?.src) { e.preventDefault(); e.target.click(); }
  });
  const slide = (id, out, fmt, key, scale) => $(id).addEventListener("input", (e) => {
    $(out).textContent = fmt(+e.target.value);
    clearTimeout(e.target._t);
    e.target._t = setTimeout(() => api("/api/settings", { [key]: +e.target.value / scale }), 200);
  });
  slide("#workers", "#wv", (v) => v, "workers", 1);
  slide("#chaos", "#cv", (v) => `${v}%`, "chaos", 100);
  slide("#pace", "#pv", (v) => `${(v / 100).toFixed(2)}s`, "pace", 100);
}

Pipe.render();
Flow.init();
bind();
refresh();
const es = new EventSource("/api/stream");
es.onmessage = (m) => onEvent(JSON.parse(m.data));
es.onopen = soon;
