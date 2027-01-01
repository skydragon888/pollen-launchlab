// The controls that every graph shares: drag to move, pinch to zoom, click and then scroll to zoom, the + − Reset buttons,
// and double-click to reset. Plotly only draws. Its own dragging and zooming are off, because they need keyboard keys, stretch
// the picture, or take over scrolling the page. outbox.js comes before this file.
const HINT = "Drag to move. Pinch, or click and scroll, to zoom. Double-click to reset.";
const STILL = 4;        // screen pixels. A press that moves less is a click
const MOST_ZOOM = 60;   // times
const FIXED = { displayModeBar: false, displaylogo: false, showTips: false, scrollZoom: false, doubleClick: false };

class Graph {
  // `extra(view)` may give more changes for Plotly after the view changed. `moved()` is called when it did.
  // `pick(event)` handles a click on something in the graph and returns true, or returns false for an empty place.
  constructor(plot, { before = plot, extra = () => ({}), moved = () => {}, pick = () => false } = {}) {
    Object.assign(this, { plot, extra, moved, pick });
    this.bar = make("div", "graph-bar");
    const buttons = make("div", "graph-buttons");
    for (const [text, label, act] of [["+", "Zoom In", () => this.zoom(1 / 1.5)], ["−", "Zoom Out", () => this.zoom(1.5)], ["Reset", "Reset the Graph", () => this.reset()]]) {
      const b = Object.assign(make("button", "", text), { type: "button", title: label, onclick: act });
      b.setAttribute("aria-label", label);
      buttons.append(b);
    }
    this.state = make("span", "graph-state", "Scroll Zoom On");
    this.state.hidden = true;
    this.bar.append(make("span", "graph-hint", HINT), this.state, buttons);
    before.before(this.bar);
    plot.classList.add("graph");
    this.stop = new AbortController();
    const on = (target, name, f, options = {}) => target.addEventListener(name, f, { signal: this.stop.signal, ...options });
    on(plot, "pointerdown", (e) => this.down(e), { capture: true });
    on(window, "pointermove", (e) => this.drag(e), { capture: true });
    on(window, "pointerup", (e) => this.up(e), { capture: true });
    on(window, "pointercancel", () => this.end(), { capture: true });
    on(plot, "pointerleave", () => { if (!this.press) this.scrolling(false); });
    on(plot, "wheel", (e) => this.wheel(e), { passive: false, capture: true });
    // Safari reports a trackpad pinch with events of its own. Other browsers send a wheel event with the Control key set.
    on(plot, "gesturestart", (e) => { e.preventDefault(); this.pinch = e.scale || 1; }, { passive: false });
    on(plot, "gesturechange", (e) => {
      e.preventDefault();
      if (!(e.scale > 0)) return;
      this.zoom((this.pinch || 1) / e.scale, [e.clientX, e.clientY]);
      this.pinch = e.scale;
    }, { passive: false });
    on(plot, "gestureend", (e) => { e.preventDefault(); this.pinch = null; }, { passive: false });
  }

  close() {
    this.stop.abort();
    cancelAnimationFrame(this.soon);
    this.bar.remove();
    document.documentElement.classList.remove("graph-moving");
  }

  // `limits` is [x0, x1, y0, y1], as far as one can move or zoom out. `equal`: both scales are the same, so nothing is
  // stretched. `flip`: y grows downward, as in a picture. The view stays the same until `context` changes.
  // [w, h] is the size of the plotting area in screen pixels.
  fit({ limits, equal, flip, context, size: [w, h] }) {
    let [x0, x1, y0, y1] = limits;
    if (equal) {  // room is added where the data is too narrow or too flat for the picture, below zero only if the data is there
      const wide = ((y1 - y0) * w) / h, tall = ((x1 - x0) * h) / w;
      if (wide > x1 - x0) [x0, x1] = widen(x0, x1, wide);
      else [y0, y1] = widen(y0, y1, tall);
    }
    const old = this.view, was = this.home;
    this.home = [x0, x1, y0, y1];
    this.equal = equal;
    this.flip = flip;
    if (!old || this.context !== context || JSON.stringify(old) === JSON.stringify(was)) this.view = [...this.home];
    else if (equal) {  // the same middle and width, for a graph of another shape
      const half = ((old[1] - old[0]) * h) / w / 2, mid = (old[2] + old[3]) / 2;
      this.view = this.inside([old[0], old[1], mid - half, mid + half]);
    } else this.view = this.inside(old);
    this.context = context;
    return this.ranges();
  }

  ranges() {
    const [x0, x1, y0, y1] = this.view;
    return { x: [x0, x1], y: this.flip ? [y1, y0] : [y0, y1] };
  }

  inside(v) {  // never past the limits
    const out = [...v], h = this.home;
    for (const a of [0, 2]) {
      const span = Math.min(v[a + 1] - v[a], h[a + 1] - h[a]);
      const low = Math.min(Math.max(v[a], h[a]), h[a + 1] - span);
      out[a] = low;
      out[a + 1] = low + span;
    }
    return out;
  }

  area() {  // the plotting area on the screen
    const r = this.plot.getBoundingClientRect(), s = this.plot._fullLayout?._size;
    return s && { left: r.left + s.l, top: r.top + s.t, width: s.w, height: s.h };
  }

  within(e) {
    const a = this.area();
    return !!a && e.clientX >= a.left && e.clientX <= a.left + a.width && e.clientY >= a.top && e.clientY <= a.top + a.height;
  }

  show(view) {
    this.view = this.inside(view);
    this.soon ??= requestAnimationFrame(() => {
      this.soon = null;
      const { x, y } = this.ranges();
      this.Plotly.relayout(this.plot, { "xaxis.range": x, "yaxis.range": y, ...this.extra(this.view) });
      this.moved();
    });
  }

  reset() { if (this.home && this.Plotly) this.show(this.home); }

  zoom(by, at) {  // `by` below 1 shows less. `at` is the place on the screen that stays where it is, or the middle
    const a = this.area();
    if (!a || !this.view || !this.Plotly) return;
    const h = this.home, v = this.view, spans = [v[1] - v[0], v[3] - v[2]], whole = [h[1] - h[0], h[3] - h[2]];
    const f = [0, 1].map((i) => Math.min(Math.max(by, whole[i] / MOST_ZOOM / spans[i]), whole[i] / spans[i]));
    if (this.equal) f[0] = f[1] = by < 1 ? Math.max(...f) : Math.min(...f);
    const px = at ? Math.min(Math.max((at[0] - a.left) / a.width, 0), 1) : 0.5;
    let py = at ? Math.min(Math.max((at[1] - a.top) / a.height, 0), 1) : 0.5;
    if (!this.flip) py = 1 - py;
    const x = v[0] + px * spans[0], y = v[2] + py * spans[1];
    this.show([x - px * spans[0] * f[0], x + (1 - px) * spans[0] * f[0], y - py * spans[1] * f[1], y + (1 - py) * spans[1] * f[1]]);
  }

  wheel(e) {
    if (!e.ctrlKey && !this.on) return;  // the page scrolls as usual
    e.preventDefault();
    e.stopPropagation();
    const lines = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 400 : 1, d = Math.min(Math.max(e.deltaY * lines, -120), 120);
    this.zoom(Math.exp(d * (e.ctrlKey ? 0.01 : 0.0025)), [e.clientX, e.clientY]);
  }

  scrolling(on) {
    this.on = on;
    this.state.hidden = !on;
    this.plot.classList.toggle("scrolls", on);
  }

  down(e) {
    if (e.button || !e.isPrimary || !this.view || !this.within(e)) return;
    this.press = { x: e.clientX, y: e.clientY, view: this.view, moved: false };
  }

  drag(e) {
    const p = this.press;
    if (!p || !e.isPrimary) return;
    if (!e.buttons) return this.end();  // the button was released outside the window
    const dx = e.clientX - p.x, dy = e.clientY - p.y;
    if (!p.moved && Math.hypot(dx, dy) <= STILL) return;
    if (!p.moved) document.documentElement.classList.add("graph-moving");
    p.moved = true;
    e.preventDefault();
    const a = this.area(), [x0, x1, y0, y1] = p.view;
    const sx = (-dx / a.width) * (x1 - x0), sy = (dy / a.height) * (y1 - y0) * (this.flip ? -1 : 1);
    this.show([x0 + sx, x1 + sx, y0 + sy, y1 + sy]);
  }

  up(e) {
    const p = this.press;
    if (!p) return;
    this.end();
    if (p.moved || this.pick(e)) return;
    const last = this.last;
    this.last = { x: e.clientX, y: e.clientY, when: e.timeStamp };
    if (last && e.timeStamp - last.when < 400 && Math.hypot(e.clientX - last.x, e.clientY - last.y) < 8) {
      this.last = null;
      this.reset();
    }
    this.scrolling(true);
  }

  end() {
    this.press = null;
    document.documentElement.classList.remove("graph-moving");
  }
}

function widen(a, b, span) {
  const more = span - (b - a);
  if (a >= 0 && a - more / 2 < 0) return [0, span];  // no empty part below zero
  return [a - more / 2, b + more / 2];
}

// Calls `f` as soon as the colors of the page change. `e` has the page's text color, and any change of it is a transition.
function shade(e, name) {  // a color of the page (see colors.py), as the theme has it now
  const probe = e.appendChild(document.createElement("i"));
  probe.style.color = `var(--${name})`;
  const color = getComputedStyle(probe).color;
  probe.remove();
  return color;
}

function onTheme(e, f) {
  e.classList.add("theme-watch");
  for (const name of ["transitionend", "transitioncancel"]) {
    e.addEventListener(name, (ev) => { if (ev.target === e && ev.propertyName === "color") f(); });
  }
}
