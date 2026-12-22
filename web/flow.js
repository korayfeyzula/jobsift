const SRC_COLORS = { greenhouse: "#34d399", lever: "#60a5fa", remoteok: "#fbbf24", hn: "#fb923c" };
const RAIL = ["fetch", "queue", "clean", "extract", "validate", "resolve", "store"];
const SIDES = [["extract", "retry", "#fbbf24"], ["retry", "queue", "#fbbf24"], ["extract", "dead", "#fb7185"], ["clean", "dup", "#98a1b8"]];
const still = window.matchMedia("(prefers-reduced-motion: reduce)");

const Flow = {
  dots: new Map(), rings: [], labels: [], heat: {}, anchors: {}, running: false, last: 0,

  init() {
    this.card = document.querySelector(".pipe-card");
    this.canvas = document.querySelector("#fx");
    this.ctx = this.canvas.getContext("2d");
    new ResizeObserver(() => this.layout()).observe(this.card);
    document.fonts?.ready.then(() => this.layout());
  },

  layout() {
    const box = this.card.getBoundingClientRect(), dpr = Math.min(2, window.devicePixelRatio || 1);
    this.canvas.width = box.width * dpr;
    this.canvas.height = box.height * dpr;
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.w = box.width;
    this.h = box.height;
    this.narrow = box.width < 600;
    for (const el of this.card.querySelectorAll("[data-stage]")) {
      const r = el.getBoundingClientRect(), lane = el.classList.contains("lane"), x = r.left - box.left, y = r.top - box.top;
      this.anchors[el.dataset.stage] = lane ? { x: x + r.width / 2, y: y + r.height - 11 }
        : this.narrow ? { x: x + r.width - 92, y: y + r.height / 2 } : { x: x + r.width / 2, y: y + r.height - 25 };
    }
    this.wake();
  },

  curve(a, b) {
    const dx = b.x - a.x, dy = b.y - a.y;
    return Math.abs(dx) > Math.abs(dy)
      ? [a, { x: a.x + dx / 2, y: a.y }, { x: a.x + dx / 2, y: b.y }, b]
      : [a, { x: a.x, y: a.y + dy / 2 }, { x: b.x, y: a.y + dy / 2 }, b];
  },

  at([a, b, c, d], t) {
    const u = 1 - t, k = [u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t];
    return { x: k[0] * a.x + k[1] * b.x + k[2] * c.x + k[3] * d.x, y: k[0] * a.y + k[1] * b.y + k[2] * c.y + k[3] * d.y };
  },

  slot(dot) {
    const peers = [...this.dots.values()].filter((d) => d.at === dot.at && !d.seg);
    const i = Math.max(0, peers.indexOf(dot)), cols = this.narrow ? 6 : 7, row = Math.floor(i / cols) % 3;
    const n = Math.min(cols, peers.length - Math.floor(i / cols) * cols), a = this.anchors[dot.at] || { x: 0, y: 0 };
    return { x: a.x + ((i % cols) - (n - 1) / 2) * 11, y: a.y + row * 9 - (row ? 2 : 0) };
  },

  move(id, source, stage, opts = {}) {
    let d = this.dots.get(id);
    if (!d) {
      d = { id, color: SRC_COLORS[source] || "#fff", at: "fetch", path: [], seg: null, trail: [], born: performance.now() };
      this.dots.set(id, d);
    }
    const tail = d.path.at(-1) || d.seg?.to || d.at;
    if (stage === "clean" && ["retry", "dead", "fetch"].includes(tail)) d.path.push("queue");
    if (tail !== stage) d.path.push(stage);
    d.held = false;
    Object.assign(d, opts);
    if (still.matches) {
      d.at = d.path.at(-1) || d.at;
      d.path = [];
      d.seg = null;
      if (d.leaving) this.dots.delete(id);
    }
    this.wake();
  },

  hold(id) { const d = this.dots.get(id); if (d) { d.held = true; this.wake(); } },

  ring(stage, color, label) {
    const a = this.anchors[stage];
    if (!a || still.matches) return;
    this.rings.push({ x: a.x, y: a.y, color, t: 0 });
    if (label) this.labels = this.labels.filter((l) => l.x !== a.x || l.y !== a.y - 14);
    if (label) this.labels.push({ x: a.x, y: a.y - 14, text: label, color, t: 0 });
    this.wake();
  },

  clear() { this.dots.clear(); this.rings = []; this.labels = []; this.wake(); },

  wake() {
    if (this.running) return;
    this.running = true;
    this.last = performance.now();
    requestAnimationFrame((t) => this.frame(t));
  },

  step(d, dt) {
    if (!d.seg && d.path.length) {
      const to = d.path.shift();
      d.seg = { from: d.at, to, t: 0, start: this.slot(d), dur: Math.max(150, 560 - d.path.length * 130) };
    }
    if (d.seg) {
      const s = d.seg;
      s.t = Math.min(1, s.t + dt / s.dur);
      const e = s.t < 0.5 ? 4 * s.t ** 3 : 1 - (-2 * s.t + 2) ** 3 / 2;
      d.pos = this.at(this.curve(s.start, this.anchors[s.to] || s.start), e);
      this.heat[`${s.from}>${s.to}`] = 1;
      if (s.t < 1) return;
      d.at = s.to;
      d.seg = null;
      if (d.path.length === 0 && d.leaving) this.arrive(d);
    } else {
      const goal = this.slot(d), p = d.pos || goal, k = Math.min(1, dt / 90);
      d.pos = { x: p.x + (goal.x - p.x) * k, y: p.y + (goal.y - p.y) * k };
    }
  },

  arrive(d) {
    this.dots.delete(d.id);
    if (d.merge?.length) {
      this.ring(d.at, "#22d3ee", `merged ${d.merge.length + 1} → 1`);
      const a = this.anchors[d.at];
      d.merge.forEach((source, i) => this.rings.push({ x: a.x, y: a.y, color: SRC_COLORS[source], t: -0.12 * i, orbit: (i / d.merge.length) * Math.PI * 2 }));
      this.rings.push({ x: a.x, y: a.y, color: d.color, t: 0, orbit: Math.PI });
    } else this.ring(d.at, d.color);
  },

  rail(a, b, key, color, dashed) {
    const p = this.anchors[a], q = this.anchors[b], c = this.ctx;
    if (!p || !q) return;
    const [s, c1, c2, e] = this.curve(p, q), heat = this.heat[key] || 0;
    c.beginPath();
    c.moveTo(s.x, s.y);
    c.bezierCurveTo(c1.x, c1.y, c2.x, c2.y, e.x, e.y);
    c.setLineDash(dashed ? [3, 6] : []);
    c.lineWidth = 1 + heat;
    c.strokeStyle = color || "#8b5cf6";
    c.globalAlpha = (dashed ? 0.22 : 0.18) + heat * 0.5;
    c.stroke();
    c.setLineDash([]);
  },

  orb(x, y, r, color, alpha = 1) {
    const c = this.ctx;
    c.fillStyle = color;
    for (const [scale, a] of [[2.6, 0.13], [1.7, 0.22], [1, 1]]) {
      c.globalAlpha = a * alpha;
      c.beginPath();
      c.arc(x, y, r * scale, 0, Math.PI * 2);
      c.fill();
    }
  },

  frame(now) {
    const dt = Math.max(0, Math.min(50, now - this.last)), c = this.ctx;
    this.last = now;
    c.clearRect(0, 0, this.w, this.h);
    for (let i = 1; i < RAIL.length; i++) this.rail(RAIL[i - 1], RAIL[i], `${RAIL[i - 1]}>${RAIL[i]}`);
    for (const [a, b, color] of SIDES) if (!this.narrow) this.rail(a, b, `${a}>${b}`, color, true);
    for (const k in this.heat) this.heat[k] = Math.max(0, this.heat[k] - dt / 700);
    let busy = Object.values(this.heat).some((v) => v > 0);
    for (const d of [...this.dots.values()]) {
      this.step(d, dt);
      if (!d.pos || !this.dots.has(d.id)) continue;
      const moving = d.seg || d.path.length;
      d.trail = still.matches || !moving ? d.trail.slice(2) : [...d.trail, d.pos].slice(-14);
      d.trail.forEach((p, i) => { c.globalAlpha = (i / d.trail.length) * 0.35; c.fillStyle = d.color; c.beginPath(); c.arc(p.x, p.y, 1 + (i / d.trail.length) * 3, 0, Math.PI * 2); c.fill(); });
      const grow = Math.max(0, Math.min(1, (now - d.born) / 250)), pulse = d.held && !still.matches ? 1 + Math.sin(now / 140) * 0.3 : 1;
      this.orb(d.pos.x, d.pos.y, 4.2 * grow * pulse, d.held ? "#fb7185" : d.color);
      if (d.held) { c.globalAlpha = 0.9; c.strokeStyle = "#fb7185"; c.lineWidth = 1.2; c.beginPath(); c.arc(d.pos.x, d.pos.y, 8 + pulse * 2, 0, Math.PI * 2); c.stroke(); }
      busy ||= moving || d.held || d.trail.length > 0 || grow < 1 || Math.abs(d.pos.x - this.slot(d).x) > 0.3;
    }
    this.rings = this.rings.filter((r) => (r.t += dt / 800) < 1);
    for (const r of this.rings) {
      if (r.t < 0) continue;
      if (r.orbit != null) {
        const dist = 30 * (1 - r.t) ** 1.5, angle = r.orbit + r.t * 4;
        this.orb(r.x + Math.cos(angle) * dist, r.y + Math.sin(angle) * dist, 4, r.color, Math.min(1, (1 - r.t) * 2));
      } else {
        c.globalAlpha = 1 - r.t; c.strokeStyle = r.color; c.lineWidth = 2 * (1 - r.t) + 0.5;
        c.beginPath(); c.arc(r.x, r.y, 6 + r.t * 24, 0, Math.PI * 2); c.stroke();
      }
    }
    this.labels = this.labels.filter((l) => (l.t += dt / 1500) < 1);
    c.font = '600 11px "Geist Mono", ui-monospace, monospace';
    c.textAlign = "center";
    for (const l of this.labels) { c.globalAlpha = Math.min(1, (1 - l.t) * 2.5); c.fillStyle = l.color; c.fillText(l.text, l.x, l.y - l.t * 16); }
    c.globalAlpha = 1;
    this.running = busy || this.rings.length > 0 || this.labels.length > 0;
    if (this.running) requestAnimationFrame((t) => this.frame(t));
  },
};
