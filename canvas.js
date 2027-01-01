// Draws on top of a video frame. Everything appears at once in the browser, and Python
// hears about it only when the mouse is released. Coordinates are frame pixels, not screen pixels.
const INK = "#2A251D", GRAB = 14, HANDLE = 9, STILL = 5;  // STILL: a click may move this much, in screen pixels

export default function ({ data, parentElement, setStateValue }) {
  let view = parentElement.launchlabView;
  if (!view) view = parentElement.launchlabView = new View(parentElement);
  view.send = (value) => setStateValue("edit", value);
  view.update(data);
  return () => {
    view.close();
    delete parentElement.launchlabView;
  };
}

// The full address of a file that the app serves. Online, the app is not at the top of its site.
const here = (url) => url && new URL(url.replace(/^\//, ""), (window.__streamlit?.BACKEND_BASE_URL || new URL("./", window.location.href).href).replace(/\/?$/, "/")).href;

class View {
  constructor(root) {
    this.box = root.querySelector(".frame");
    this.img = root.querySelector("img");
    this.canvas = root.querySelector("canvas");
    this.marks = null;      // what is shown: a list of points, or a box [x0, y0, x1, y1]
    this.pending = [];      // edits Python has not confirmed yet
    this.seq = 0;
    this.waited = 0;
    this.drag = null;
    this.flash = null;
    this.img.onload = () => { this.box.classList.add("ready"); this.draw(); };
    this.canvas.addEventListener("transitionend", () => this.draw());  // its color changes with the theme
    this.watch = new ResizeObserver(() => this.draw());
    this.watch.observe(this.box);
    const on = (name, f) => this.canvas.addEventListener(name, f);
    on("pointerdown", (e) => this.down(e));
    on("pointermove", (e) => this.move(e));
    on("pointerup", (e) => this.up(e));
    on("pointercancel", () => this.cancel());
    this.escape = (e) => { if (e.key === "Escape") this.cancel(); };
    window.addEventListener("keydown", this.escape);
  }

  close() {
    clearTimeout(this.again);
    this.watch.disconnect();
    window.removeEventListener("keydown", this.escape);
  }

  update(d) {
    const changed = !this.d || this.d.context !== d.context;
    this.d = d;
    this.seq = Math.max(this.seq, d.ack);
    this.pending = changed ? [] : this.pending.filter((e) => e.seq > d.ack);
    if (changed) this.drag = null;
    // A redraw of the whole page can swallow an edit that arrives while it starts, so send it again.
    this.retry(300);
    // Python's copy is taken only when it includes everything done here.
    if (!this.pending.length && !this.drag) this.marks = copy(d.marks);
    if (this.url !== d.url) { this.url = d.url; this.img.src = here(d.url); }
    this.box.style.aspectRatio = `${d.w} / ${d.h}`;
    this.box.style.maxWidth = d.w >= d.h ? "" : `${Math.round((d.maxHeight * d.w) / d.h)}px`;
    this.flash = null;
    this.canvas.style.cursor = d.disabled ? "not-allowed" : "crosshair";
    this.draw();
  }

  // ------------------------------------------------------------ mouse
  at(e) {
    const r = this.canvas.getBoundingClientRect(), { w, h } = this.d;
    return [clip(((e.clientX - r.left) / r.width) * w, w), clip(((e.clientY - r.top) / r.height) * h, h)];
  }

  scale() { return this.d.w / this.canvas.getBoundingClientRect().width; }  // frame pixels per screen pixel

  grab(p) {  // what the mouse is on: a point, a side or corner of the box, or its inside
    const reach = GRAB * this.scale(), m = this.marks;
    if (this.d.tool === "points") {
      const near = nearest(m || [], p);
      return near && near.dist <= reach ? { point: near.i } : null;
    }
    if (this.d.tool === "box" && m) {
      const [x, y] = p, [a, b, c, d] = m;
      if (x < a - reach || x > c + reach || y < b - reach || y > d + reach) return null;
      // Small boxes keep some inside to hold on to.
      const rx = Math.min(reach, (c - a) / 4 + 2), ry = Math.min(reach, (d - b) / 4 + 2);
      const sx = Math.abs(x - a) <= rx || x < a ? 0 : Math.abs(x - c) <= rx || x > c ? 2 : null;
      const sy = Math.abs(y - b) <= ry || y < b ? 1 : Math.abs(y - d) <= ry || y > d ? 3 : null;
      return { sides: [sx, sy] };
    }
    return null;
  }

  down(e) {
    if (this.d.disabled || e.button > 0) return;
    e.preventDefault();
    this.canvas.setPointerCapture(e.pointerId);
    const p = this.at(e), hit = this.grab(p), before = copy(this.marks);
    if (this.d.tool === "points") {
      let list = this.marks || [], i = hit ? hit.point : -1, fresh = i < 0;
      if (i < 0) {
        if (list.length < this.d.most) { list = [...list, p]; i = list.length - 1; }
        else if (this.d.closed) { i = nearest(list, p).i; fresh = false; list = list.map((q, k) => (k === i ? p : q)); }
        else return;  // all points are there. Click one to remove it, or drag it
      }
      this.marks = list;
      this.drag = { before, i, fresh, held: !!hit, start: [e.clientX, e.clientY], off: hit ? minus(list[i], p) : [0, 0] };
    } else if (this.d.tool === "box") {
      const inside = hit && hit.sides[0] === null && hit.sides[1] === null;
      this.drag = !hit ? { before, from: p, fresh: true } : inside ? { before, from: p, whole: true }
        : { before, from: p, sides: hit.sides };
      if (!hit) this.marks = [...p, ...p];
    } else {
      this.flash = p;
      this.drag = { before };
    }
    this.draw();
  }

  move(e) {
    const p = this.at(e), g = this.drag, { w, h } = this.d;
    if (!g) return this.hover(p);
    if (this.d.tool === "points") {
      if (g.held && Math.hypot(e.clientX - g.start[0], e.clientY - g.start[1]) <= STILL) return;  // still a click
      g.held = false;
      this.marks = this.marks.map((q, k) => (k === g.i ? [clip(p[0] + g.off[0], w), clip(p[1] + g.off[1], h)] : q));
    } else if (this.d.tool === "box") {
      if (g.fresh) this.marks = tidy([...g.from, ...p]);
      else {
        const b = [...g.before];
        let dx = p[0] - g.from[0], dy = p[1] - g.from[1];
        if (g.whole) {
          dx = Math.min(Math.max(dx, -b[0]), w - b[2]);
          dy = Math.min(Math.max(dy, -b[1]), h - b[3]);
          this.marks = [b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy];
        } else {
          if (g.sides[0] !== null) b[g.sides[0]] = clip(b[g.sides[0]] + dx, w);
          if (g.sides[1] !== null) b[g.sides[1]] = clip(b[g.sides[1]] + dy, h);
          this.marks = tidy(b);
        }
      }
    } else this.flash = p;
    this.draw();
  }

  up(e) {
    const g = this.drag;
    if (!g) return;
    this.move(e);
    this.drag = null;
    let value = this.marks;
    if (this.d.tool === "box") {
      const small = value[2] - value[0] < this.d.least || value[3] - value[1] < this.d.least;
      if (small) { this.marks = g.before; return this.draw(); }
      value = this.marks = value.map(Math.round);
    }
    if (this.d.tool === "points" && g.held) {  // a click on a point that was there
      if (!this.d.removable) return;
      this.marks = this.marks.filter((_, k) => k !== g.i);
      return this.change({ i: g.i, remove: true });
    }
    if (this.d.tool === "pick") value = this.at(e);
    if (JSON.stringify(value) === JSON.stringify(g.before)) return;
    // Points are sent as one change, not as the whole list, in case Python's list is newer than this one.
    if (this.d.tool === "points") value = { i: g.fresh ? null : g.i, p: value[g.i] };
    this.change(value);
  }

  change(value) {
    this.pending.push({ seq: ++this.seq, value });
    this.wait = 1000;
    this.submit();
    this.draw();
  }

  retry(after) {
    clearTimeout(this.again);
    if (!this.pending.length) return;
    this.again = setTimeout(() => {
      // Never during a redraw: the edit is probably being handled, and sending now would bring back old slider values.
      const busy = document.querySelector('[data-testid="stApp"]')?.getAttribute("data-test-script-state") !== "notRunning";
      if (busy && ++this.waited < 100) this.retry(300);
      else { this.waited = 0; this.submit(); }
    }, after);
  }

  submit() {  // `sent` makes every message different, as Streamlit ignores repeats. Python skips edits it already has.
    this.sent = (this.sent || 0) + 1;
    this.send({ context: this.d.context, edits: this.pending, sent: this.sent });
    this.retry(this.wait);
    this.wait = Math.min(this.wait * 2, 8000);
  }

  cancel() {
    if (!this.drag) return;
    this.marks = this.drag.before;
    this.drag = this.flash = null;
    this.draw();
  }

  hover(p) {
    if (this.d.disabled) return;
    const hit = this.grab(p);
    let c = "crosshair";
    if (hit && hit.sides) {
      const [x, y] = hit.sides;
      c = x === null ? (y === null ? "move" : "ns-resize") : y === null ? "ew-resize"
        : (x === 0) === (y === 1) ? "nwse-resize" : "nesw-resize";
    } else if (hit) c = "grab";
    else if (this.d.tool === "points" && !this.d.closed && (this.marks || []).length >= this.d.most) c = "default";
    this.canvas.style.cursor = c;
  }

  // ---------------------------------------------------------- drawing
  draw() {
    const r = this.box.getBoundingClientRect(), d = this.d, ratio = window.devicePixelRatio || 1;
    if (!d || !r.width) return;
    const W = Math.round(r.width * ratio), H = Math.round(r.height * ratio);
    if (this.canvas.width !== W || this.canvas.height !== H) { this.canvas.width = W; this.canvas.height = H; }
    const g = (this.g = this.canvas.getContext("2d"));
    this.yellow = getComputedStyle(this.canvas).color;  // from colors.py
    g.setTransform(ratio, 0, 0, ratio, 0, 0);
    g.clearRect(0, 0, r.width, r.height);
    this.size = [r.width, r.height];
    const f = r.width / d.w, s = (p) => [p[0] * f, p[1] * f];
    const box = d.tool === "box" ? this.marks : d.shade;
    if (box) {
      const [a, b, c, e] = box.map((v) => v * f);
      g.fillStyle = "rgba(20, 16, 8, .55)";
      g.beginPath();
      g.rect(0, 0, r.width, r.height);
      g.rect(a, b, c - a, e - b);
      g.fill("evenodd");
      this.stroke([[a, b], [c, b], [c, e], [a, e]], true);
      if (d.tool === "box" && !d.disabled) {
        const mx = (a + c) / 2, my = (b + e) / 2;
        for (const [x, y] of [[a, b], [c, b], [c, e], [a, e], [mx, b], [mx, e], [a, my], [c, my]]) {
          g.fillStyle = this.yellow; g.strokeStyle = INK; g.lineWidth = 1.5;
          g.fillRect(x - HANDLE / 2, y - HANDLE / 2, HANDLE, HANDLE);
          g.strokeRect(x - HANDLE / 2, y - HANDLE / 2, HANDLE, HANDLE);
        }
      }
    }
    for (const [x, y, radius] of d.circles || []) this.ring(s([x, y]), radius * f + 2, "#fff");
    if (d.hint) this.hint(s(d.hint), d.hint[2] * f + 8);
    this.tags = [];
    g.globalAlpha = 0.6;  // these cannot be moved now
    for (const line of d.fixed || []) this.points(line.points.map(s), false, [line.label]);
    g.globalAlpha = 1;
    if (d.tool === "points") this.points((this.marks || []).map(s), d.closed, d.labels);
    this.place([...(d.fixed || []).flatMap((line) => line.points), ...(d.tool === "points" ? this.marks || [] : [])].map(s));
    if (this.flash) this.ring(s(this.flash), 9, this.yellow);
  }

  points(list, closed, labels) {
    const n = list.length;
    if (n > 1) this.stroke(list, closed && n === 4);
    list.forEach(([x, y], i) => {
      this.stroke([[x - 9, y], [x + 9, y]]);
      this.stroke([[x, y - 9], [x, y + 9]]);
      // Corner tags go outside the rectangle.
      if (closed) this.tag(labels[i], x, y + (i < 2 ? -22 : 24), i === 0 || i === 3 ? "right" : "left");
    });
    if (!closed && n === 2) this.tags.push([labels[0], (list[0][0] + list[1][0]) / 2, (list[0][1] + list[1][1]) / 2]);
  }

  place(points) {  // the names of the lines, each where it covers no point and no other name
    const taken = points.map(([x, y]) => [x - 11, y - 11, x + 11, y + 11]), g = this.g, [W, H] = this.size;
    const covers = ([a, b, c, d], [e, f, h, i]) => Math.max(0, Math.min(c, h) - Math.max(a, e)) * Math.max(0, Math.min(d, i) - Math.max(b, f));
    g.font = FONT;
    for (const [text, x, y] of this.tags) {
      const w = g.measureText(text).width + 12, side = w / 2 + 14;
      const spots = [[0, -24], [0, 24], [side, 0], [-side, 0], [side, -28], [-side, -28], [side, 28], [-side, 28], [0, -52], [0, 52]].map(([dx, dy]) => {
        const cx = clip(x + dx - w / 2 - 2, Math.max(0, W - w - 4)) + 2, cy = Math.min(Math.max(y + dy, 13), H - 13);
        const box = [cx - 3, cy - 14, cx + w + 3, cy + 14];
        return { cx, cy, box, hidden: taken.reduce((sum, other) => sum + covers(box, other), 0) };
      });
      const best = spots.reduce((a, b) => (b.hidden < a.hidden - 1 ? b : a));
      taken.push(best.box);
      this.tag(text, best.cx, best.cy, "left");
    }
  }

  stroke(list, close) {
    const g = this.g;
    for (const [color, width] of [[INK, 5], [this.yellow, 2]]) {
      g.strokeStyle = color; g.lineWidth = width; g.lineCap = g.lineJoin = "round";
      g.beginPath();
      list.forEach((p, i) => (i ? g.lineTo(...p) : g.moveTo(...p)));
      if (close) g.closePath();
      g.stroke();
    }
  }

  ring([x, y], radius, color) {
    const g = this.g;
    for (const [c, width] of [[INK, 5], [color, 2]]) {
      g.strokeStyle = c; g.lineWidth = width;
      g.beginPath(); g.arc(x, y, radius, 0, 2 * Math.PI); g.stroke();
    }
  }

  hint([x, y], radius) {  // a light circle around something the app only suggests
    const g = this.g;
    g.setLineDash([5, 5]);
    for (const [color, shift] of [["rgba(29, 37, 42, .75)", 0], ["rgba(255, 255, 255, .85)", 5]]) {
      g.strokeStyle = color; g.lineWidth = 1.5; g.lineDashOffset = shift; g.lineCap = "butt";
      g.beginPath(); g.arc(x, y, radius, 0, 2 * Math.PI); g.stroke();
    }
    g.setLineDash([]);
  }

  tag(text, x, y, side) {
    const g = this.g;
    g.font = FONT;
    const w = g.measureText(text).width + 12, [W, H] = this.size;
    x = Math.min(Math.max(side === "right" ? x - w : side === "middle" ? x - w / 2 : x, 2), W - w - 2);
    y = Math.min(Math.max(y, 13), H - 13);
    g.fillStyle = this.yellow;
    g.beginPath(); g.roundRect(x, y - 11, w, 22, 4); g.fill();
    g.fillStyle = INK; g.textBaseline = "middle";
    g.fillText(text, x + 6, y + 1);
  }
}

const FONT = "600 13px system-ui, -apple-system, sans-serif";
const copy = (v) => (v ? JSON.parse(JSON.stringify(v)) : null);
const clip = (v, most) => Math.min(Math.max(v, 0), most);
const minus = (a, b) => [a[0] - b[0], a[1] - b[1]];
const tidy = ([a, b, c, d]) => [Math.min(a, c), Math.min(b, d), Math.max(a, c), Math.max(b, d)];
function nearest(list, p) {
  let best = null;
  list.forEach((q, i) => {
    const dist = Math.hypot(q[0] - p[0], q[1] - p[1]);
    if (!best || dist < best.dist) best = { i, dist };
  });
  return best;
}
