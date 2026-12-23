const HL = { salary: "rgba(52,211,153,.28)", remote: "rgba(34,211,238,.28)", stack: "rgba(139,92,246,.32)",
  title: "rgba(96,165,250,.25)", company: "rgba(251,191,36,.25)", regions: "rgba(251,113,133,.25)", seniority: "rgba(96,165,250,.25)" };

function money(r) {
  if (r.salary_min == null) return "";
  const f = (n) => (n >= 1000 ? `${Math.round(n / 1000)}k` : n);
  const sym = { USD: "$", EUR: "€", GBP: "£" }[r.currency] || esc(r.currency) + " ";
  const range = r.salary_max && r.salary_max !== r.salary_min ? `${sym}${f(r.salary_min)}–${f(r.salary_max)}` : `${sym}${f(r.salary_min)}`;
  return `${range}/${{ year: "yr", month: "mo", hour: "h" }[r.period] || "?"}`;
}

function highlight(text, evidence) {
  const spans = Object.entries(evidence).map(([f, q]) => ({ f, start: q ? text.indexOf(q) : -1, len: q.length }))
    .filter((s) => s.start >= 0).sort((a, b) => a.start - b.start);
  let out = "", at = 0;
  for (const s of spans) {
    if (s.start < at) continue;
    out += `${esc(text.slice(at, s.start))}<mark style="background:${HL[s.f] || HL.title}" title="${esc(s.f)}">${esc(text.slice(s.start, s.start + s.len))}</mark>`;
    at = s.start + s.len;
  }
  return out + esc(text.slice(at));
}

const srcDot = (source) => `<i class="sd" style="background:${SRC_COLORS[source] || "#fff"}"></i>`;

function card(c) {
  const r = c.record, merged = c.members.length > 1;
  return `<h4>${esc(r.title) || '<span class="dim">title not stated</span>'}</h4><div class="co">${esc(r.company) || "company not stated"}</div><div class="meta">
    <span class="tag ${merged ? "merged" : ""}"><span class="dotsrow">${c.members.map((m) => srcDot(m.source)).join("")}</span>${merged ? `${c.members.length} posts merged` : esc(c.members[0].source)}</span>
    ${money(r) ? `<span class="tag sal">${money(r)}</span>` : ""}
    ${r.remote !== "unknown" ? `<span class="tag">${r.remote}${r.regions.length ? ": " + esc(r.regions.join(", ")) : ""}</span>` : ""}
    ${r.seniority !== "unknown" ? `<span class="tag">${r.seniority}</span>` : ""}
    ${r.stack.slice(0, 6).map((s) => `<span class="tag">${esc(s)}</span>`).join("")}</div>`;
}

const Records = {
  clusters: [], cards: new Map(),
  render(clusters) {
    this.clusters = clusters;
    const box = $("#records");
    $(".empty", box)?.remove();
    const before = new Map([...box.children].map((el) => [el, el.getBoundingClientRect()]));
    const next = new Map(), used = new Set();
    clusters.forEach((c, i) => {
      const ids = c.members.map((m) => m.id);
      let el = ids.map((id) => this.cards.get(id)).find((e) => e && !used.has(e));
      const fresh = !el;
      if (fresh) { el = document.createElement("button"); el.className = "rec enter"; }
      used.add(el);
      el.dataset.c = i;
      const html = card(c);
      if (el._html !== html) {
        el.innerHTML = el._html = html;
        if (!fresh && ids.length > el._n) this.merge(el, ids.length - el._n);
      }
      el._n = ids.length;
      ids.forEach((id) => next.set(id, el));
      if (box.children[i] !== el) box.insertBefore(el, box.children[i] || null);
    });
    for (const el of [...box.children]) if (!used.has(el)) el.remove();
    this.cards = next;
    if (!clusters.length) box.innerHTML = '<div class="empty">Press Play demo, or load posts, to see records appear.</div>';
    if (still.matches) return;
    for (const [el, old] of before) {
      if (!el.isConnected) continue;
      const now = el.getBoundingClientRect(), dx = old.left - now.left, dy = old.top - now.top;
      if (dx || dy) el.animate([{ transform: `translate(${dx}px, ${dy}px)` }, { transform: "none" }], { duration: 450, easing: "cubic-bezier(0.22, 1, 0.36, 1)" });
    }
  },
  merge(el, added) {
    replay(el, "absorb");
    [...el.querySelectorAll(".sd")].slice(-added).forEach((d) => d.classList.add("fly"));
  },

  async open(i) {
    const c = this.clusters[i];
    $("#dTitle").textContent = `${c.record.title || "Title not stated"} · ${c.record.company || "company not stated"}`;
    const rows = Object.entries(c.record).map(([k, v]) => {
      const from = c.provenance[k];
      const val = Array.isArray(v) ? v.join(", ") : v ?? "";
      return `<tr><td>${k}</td><td class="mono">${esc(val) || '<span class="dim">not stated</span>'}</td><td class="mono dim">${from ? esc(from) : ""}</td></tr>`;
    }).join("");
    const pairs = c.pairs.length ? `<h5>Why these were (or weren't) merged</h5><table><tr><th>posts</th><th>score</th><th>reason</th></tr>${c.pairs.map((p) =>
      `<tr><td class="mono">${esc(p.a)} ↔ ${esc(p.b)}</td><td class="mono ${p.merged ? "ok" : "bad"}">${p.score.toFixed(2)} ${p.merged ? "merge" : "keep apart"}</td><td>${esc(p.why)}</td></tr>`).join("")}</table>
      <p class="dim small">Posts are only compared inside the same company (blocking), so the work grows with each company's posts, not with all posts. Merge at 0.75 or above.</p>` : "";
    $("#dBody").innerHTML = `<h5>Final record</h5><table><tr><th>field</th><th>value</th><th>taken from</th></tr>${rows}</table>
      <p class="dim small">Each field comes from the most trusted source that has it: company job board first, then Remote OK, then Hacker News. Stack and regions are the union of all posts (the same role is often posted once per country).</p>
      ${pairs}<h5>Source posts</h5><div class="tabs">${c.members.map((m) => `<button class="btn tiny" data-post="${esc(m.id)}">${esc(m.source)} · ${esc(m.id)}</button>${/^https?:\/\//.test(m.url) ? `<a class="small" href="${esc(m.url)}" target="_blank" rel="noopener noreferrer">original ↗</a>` : ""}`).join("")}</div><div id="postView"></div>`;
    $("#drawer").classList.add("open");
    $("#drawer").setAttribute("aria-hidden", "false");
    this.post(c.members[0].id);
  },

  async post(id) {
    const d = await (await fetch(`/api/post/${encodeURIComponent(id)}`)).json();
    const res = d.result || {}, job = res.job || {};
    const raw = highlight(d.post.text, job.evidence || {});
    const checks = (res.checks || []).map((c) => `<tr><td class="${c.ok ? "ok" : "bad"}">${c.ok ? "✓" : "✗"}</td><td>${esc(c.check)}</td><td class="mono dim">${esc(c.detail)}</td></tr>`).join("");
    const t = res.timings || {}, max = Math.max(1, ...Object.values(t));
    const wf = Object.entries(t).map(([k, v]) => `<div class="wf"><span>${k}</span><div class="b" style="width:${(v / max) * 100}%"></div><span class="mono dim">${v} ms</span></div>`).join("");
    const u = res.usage || {};
    $("#postView").innerHTML = `
      <h5>Raw post <span class="dim">(highlighted = the exact quote the extractor gave as evidence)</span></h5>
      <div class="row small">${Object.keys(job.evidence || {}).map((f) => `<span class="chip" style="background:${HL[f] || HL.title}">${esc(f)}</span>`).join("")}</div>
      <div class="raw">${raw}</div>
      ${d.task?.error ? `<p class="bad small">Last error: ${esc(d.task.error)} (tries: ${d.task.attempts})</p>` : ""}
      ${res.dup_of ? `<p class="small">Exact copy of <b>${esc(res.dup_of)}</b>, skipped before extraction.</p>` : ""}
      <h5>Checks</h5><table>${checks || '<tr><td class="dim">none</td></tr>'}</table>
      <h5>Time per stage · ${esc(res.extractor || "")}${u.in ? ` · ${u.in} in / ${u.out} out tokens · $${u.usd}` : ""}</h5>${wf}
      <h5>Extracted JSON</h5><pre class="raw mono">${esc(JSON.stringify(job, null, 2))}</pre>`;
  },
  close() { $("#drawer").classList.remove("open"); $("#drawer").setAttribute("aria-hidden", "true"); },
};

const Evals = {
  results: {},
  async run(mode) {
    $("#evalOut").innerHTML = `<p class="dim small">Running ${mode} on 14 posts${mode === "local" ? " (local model, a few seconds per post)" : ""}…</p>`;
    const r = await fetch(`/api/eval?mode=${mode}`);
    if (!r.ok) { $("#evalOut").innerHTML = `<p class="bad small">${esc((await r.json()).detail)}</p>`; return; }
    this.results[mode] = await r.json();
    this.render();
  },
  render() {
    const modes = Object.keys(this.results);
    if (!modes.length) return;
    const fields = Object.keys(this.results[modes[0]].fields);
    const cell = (v) => `<td><div class="barcell"><div style="width:${v * 80}px"></div><span class="mono">${Math.round(v * 100)}%</span></div></td>`;
    const rows = fields.map((f) => `<tr><td>${f}</td>${modes.map((m) => cell(this.results[m].fields[f] ?? 0)).join("")}</tr>`).join("");
    const merge = modes.map((m) => { const x = this.results[m].merge; return `<td class="mono">${Math.round(x.precision * 100)}% / ${Math.round(x.recall * 100)}%</td>`; }).join("");
    const misses = modes.flatMap((m) => this.results[m].posts_detail.filter((p) => p.error || Object.values(p.scores).some((v) => v < 1)).map((p) =>
      `<tr><td class="mono">${m}</td><td class="mono">${esc(p.id)}</td><td>${p.error ? esc(p.error) : Object.entries(p.scores).filter(([, v]) => v < 1).map(([k]) =>
        `${k}: got <b>${esc(JSON.stringify(p.got[k]))}</b>, want ${esc(JSON.stringify(p.want[k]))}`).join("<br>")}</td></tr>`)).join("");
    $("#evalOut").innerHTML = `<table class="ev-table"><tr><th>field</th>${modes.map((m) => `<th>${m}</th>`).join("")}</tr>${rows}
      <tr><td><b>overall</b></td>${modes.map((m) => cell(this.results[m].overall)).join("")}</tr>
      <tr><td>merge precision / recall</td>${merge}</tr>
      <tr><td>time per post</td>${modes.map((m) => `<td class="mono">${this.results[m].ms_per_post} ms</td>`).join("")}</tr>
      <tr><td>cost per post</td>${modes.map((m) => `<td class="mono">$${this.results[m].usd_per_post}</td>`).join("")}</tr></table>
      ${misses ? `<h5 style="margin:18px 0 6px;font-size:12px;color:var(--muted)">WHAT IT GOT WRONG</h5><table>${misses}</table>` : ""}`;
  },
};
