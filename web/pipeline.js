const STAGES = [
  ["fetch", "Fetch", "public job APIs, cached 1h"],
  ["queue", "Queue", "SQLite table, workers claim with a lease"],
  ["clean", "Clean", "HTML to text, hash to catch exact copies"],
  ["extract", "Extract", "fill a strict schema, quoting the evidence"],
  ["validate", "Validate", "quotes must be in the post, salary must be sane"],
  ["resolve", "Resolve", "same company? compare title, region, salary"],
  ["store", "Store", "upsert by post id, safe to run twice"],
];
const STEPS = STAGES.slice(2).map((s) => s[0]);
const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const replay = (el, cls) => { el.classList.remove(cls); void el.offsetWidth; el.classList.add(cls); };

function tween(el, to, fmt = (v) => Math.round(v)) {
  const from = el._v ?? 0;
  if (to === el._to) return;
  el._to = to;
  if (still.matches) { el._v = to; el.textContent = fmt(to); return; }
  const start = performance.now();
  cancelAnimationFrame(el._raf);
  const tick = (now) => {
    const t = Math.min(1, (now - start) / 500);
    el._v = from + (to - from) * (1 - (1 - t) ** 3);
    el.textContent = fmt(el._v);
    if (t < 1) el._raf = requestAnimationFrame(tick);
  };
  el._raf = requestAnimationFrame(tick);
  if (to > from) replay(el, "bumped");
}

const Pipe = {
  counts: {},
  render() {
    $("#pipe").innerHTML = STAGES.map(([k, name, desc]) =>
      `<div class="stage" data-stage="${k}"><h4>${name}</h4><p>${desc}</p><span class="n">0</span><span class="ms"></span></div>`).join("");
    $("#legend").innerHTML = Object.entries(SRC_COLORS).map(([k, c]) => `<span class="chip"><i style="background:${c}"></i>${k}</span>`).join("");
  },
  node(stage) { return document.querySelector(`[data-stage="${stage}"]`); },
  bump(stage) {
    this.counts[stage] = (this.counts[stage] || 0) + 1;
    const n = this.node(stage);
    if (!n) return;
    tween($(".n", n), this.counts[stage]);
    n.classList.add("hot");
    clearTimeout(n._t);
    n._t = setTimeout(() => n.classList.remove("hot"), 600);
  },
  set(stage, value) { const n = this.node(stage); if (n) tween($(".n", n), value); },
  setMs(avg) {
    for (const [k, v] of Object.entries(avg || {})) { const n = this.node(k); if (n) $(".ms", n).textContent = v == null ? "" : v < 1 ? "<1 ms" : `${v} ms`; }
  },
  reset() {
    this.counts = {};
    Flow.clear();
    document.querySelectorAll("[data-stage] .n").forEach((el) => { el._v = el._to = 0; el.textContent = 0; });
  },
};

const Workers = {
  rows: new Map(),
  row(name) {
    let w = this.rows.get(name);
    if (w) return w;
    const el = document.createElement("div");
    el.className = "worker";
    el.innerHTML = `<span class="name">${esc(name)}</span><div class="body"><div class="what"><i class="src"></i><span class="pill"></span><span class="title dim">waiting for work</span></div>
      <div class="bar">${STEPS.map((s) => `<span data-step="${s}"><i></i></span>`).join("")}</div><div class="lease"><i></i></div></div>
      <button class="btn tiny" data-kill="${esc(name)}">kill</button>`;
    $("#workersList").appendChild(el);
    w = { el };
    this.rows.set(name, w);
    return w;
  },
  sync(names) {
    names.forEach((n) => this.row(n));
    for (const [n, w] of this.rows) if (!names.includes(n)) { w.el.remove(); this.rows.delete(n); }
  },
  stage(name, stage, ms, title, source) {
    const w = this.row(name), { el } = w, at = STEPS.indexOf(stage);
    if (at < 0) return;
    el.classList.remove("killed", "idle");
    el.classList.add("busy");
    $(".src", el).style.background = SRC_COLORS[source] || "transparent";
    $(".pill", el).textContent = stage;
    $(".title", el).textContent = title;
    $(".title", el).classList.remove("dim");
    el.querySelectorAll(".bar i").forEach((bar, i) => {
      bar.style.transition = i === at ? `width ${ms}ms linear` : "none";
      if (i === at) { bar.style.width = "0"; void bar.offsetWidth; }
      bar.style.width = i <= at ? "100%" : "0";
    });
  },
  idle(name) {
    const { el } = this.row(name);
    el.classList.remove("busy", "killed", "recovering");
    $(".src", el).style.background = "transparent";
    $(".pill", el).textContent = "";
    $(".title", el).textContent = "waiting for work";
    $(".title", el).classList.add("dim");
    el.querySelectorAll(".bar i").forEach((bar) => { bar.style.transition = "none"; bar.style.width = "0"; });
    $("[data-kill]", el).disabled = false;
  },
  kill(name, held, leaseS) {
    const w = this.row(name), { el } = w, lease = $(".lease i", el), title = $(".title", el).textContent;
    el.classList.remove("busy", "recovering");
    el.classList.add("killed");
    $("[data-kill]", el).disabled = true;
    $(".pill", el).textContent = "killed";
    $(".title", el).textContent = held ? `still holding: ${title}` : "was idle, restarting";
    lease.style.transition = "none";
    lease.style.width = held ? "100%" : "0";
    void lease.offsetWidth;
    if (held && !still.matches) { lease.style.transition = `width ${leaseS}s linear`; lease.style.width = "0"; }
  },
  recovered(name) { replay(this.row(name).el, "recovering"); },
  reset() { this.rows.forEach((w) => w.el.remove()); this.rows.clear(); },
};

const Stats = {
  defs: [["posts", "posts in"], ["done", "done"], ["waiting", "waiting in queue"], ["records", "records after merging"],
    ["merged", "duplicates merged"], ["retries", "retries"], ["dead", "dead letter"], ["usd", "LLM cost"]],
  render(values) {
    const box = $("#stats");
    if (!box.children.length) box.innerHTML = this.defs.map(([k, label]) => `<div class="stat"><b data-k="${k}">0</b><span>${label}</span></div>`).join("");
    for (const [k] of this.defs) tween($(`[data-k="${k}"]`, box), values[k], k === "usd" ? (v) => (v ? `$${v.toFixed(4)}` : "$0") : undefined);
  },
};

const Log = {
  add(text, cls = "") {
    const el = $("#log"), line = document.createElement("div");
    line.className = cls;
    line.textContent = `${new Date().toLocaleTimeString([], { hour12: false })}  ${text}`;
    el.prepend(line);
    while (el.children.length > 120) el.lastChild.remove();
  },
};
