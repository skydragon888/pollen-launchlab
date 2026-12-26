// The Rejected tab: a Plotly chart of every path over the video frame, and a table, sharing one selection. Hovering,
// selecting and filtering happen here. Python hears only about Add Back, Reject Again and Undo. outbox.js comes first.
const POLLEN = "#F2B400", INK = "rgba(20, 16, 8, .8)", GREEN = "#4ADE9C", WHITE = "#fff";
const BAR = 34;      // room above the picture for the zoom buttons
const REACH = 14;    // how near to a path the mouse must be, in screen pixels

export default function ({ data, parentElement, setStateValue }) {
  const view = (parentElement.launchlabTracks ||= new Tracks(parentElement));
  view.update(data, (value) => setStateValue("edit", value));
  return () => {
    view.close();
    delete parentElement.launchlabTracks;
  };
}

function loadPlotly(url) {  // once for the page. It comes from this computer, so it works without the internet
  return (window.launchlabPlotly ||= fetch(url).then((r) => (r.ok ? r.text() : Promise.reject(new Error(r.status)))).then((code) =>
    new Promise((done, failed) => {
      const script = document.createElement("script"), was = window.Plotly;
      script.src = URL.createObjectURL(new Blob([code], { type: "text/javascript" }));
      script.onload = () => { const mine = window.Plotly; if (was) window.Plotly = was; done(mine); };
      script.onerror = failed;
      document.head.appendChild(script);
    })).catch((e) => { window.launchlabPlotly = null; throw e; }));
}

class Tracks {
  constructor(root) {
    const get = (name) => root.querySelector(`.rj-${name}`);
    for (const n of ["reason", "from", "to", "only", "chart", "plot", "over", "tip", "note", "back", "again", "undo", "clear", "count", "scroll", "body", "none"]) this[n] = get(n);
    this.out = new Outbox();
    this.chosen = new Set();
    this.hovered = null;
    this.rows = new Map();
    for (const e of [this.reason, this.from, this.to, this.only]) e.oninput = () => this.refresh();
    this.back.onclick = () => this.act("add", (i) => !i.added);
    this.again.onclick = () => this.act("reject", (i) => i.added);
    this.undo.onclick = () => { this.out.add({ do: "undo" }); this.buttons(); };
    this.clear.onclick = () => { this.chosen.clear(); this.refresh(); };
    this.chart.addEventListener("pointermove", (e) => this.move(e));
    this.chart.addEventListener("pointerleave", () => this.hover(null));
    // Plotly covers the page while the mouse is down, so clicks are told from drags here.
    this.chart.addEventListener("pointerdown", (e) => { this.press = this.inPicture(e) && e.button === 0 ? [e.clientX, e.clientY] : null; }, true);
    this.release = (e) => {
      const p = this.press;
      this.press = null;
      if (!p || Math.hypot(e.clientX - p[0], e.clientY - p[1]) > 4) return;
      const hit = this.nearest(e);
      if (hit) this.toggle(hit.item, true);
    };
    window.addEventListener("pointerup", this.release, true);
    this.watch = new ResizeObserver(() => this.plan());
    this.watch.observe(this.chart);
    this.paper = () => { this.printing = 660; this.draw(); };
    this.screen = () => { this.printing = 0; this.draw(); };
    window.addEventListener("beforeprint", this.paper);
    window.addEventListener("afterprint", this.screen);
  }

  close() {
    this.closed = true;
    this.out.close();
    this.watch.disconnect();
    window.removeEventListener("pointerup", this.release, true);
    window.removeEventListener("beforeprint", this.paper);
    window.removeEventListener("afterprint", this.screen);
    if (this.plotted) this.Plotly.purge(this.plot);
  }

  update(d, send) {
    const fresh = this.d?.context !== d.context;
    this.out.update(send, d.context, d.ack);
    this.d = d;
    if (fresh) {
      this.chosen.clear();
      this.from.value = this.to.value = "";
      this.only.checked = false;
    }
    const keys = new Set(d.items.map((i) => i.key));
    for (const k of this.chosen) if (!keys.has(k)) this.chosen.delete(k);
    this.hover(null);
    const kinds = {};
    for (const i of d.items) kinds[i.kind] = (kinds[i.kind] || 0) + 1;
    const was = fresh ? "" : this.reason.value;
    this.reason.replaceChildren(...[["", `All Reasons (${d.items.length})`], ...Object.entries(kinds).sort().map(([k, n]) => [k, `${k} (${n})`])]
      .map(([value, text]) => Object.assign(make("option", "", text), { value })));
    this.reason.value = was in kinds ? was : "";
    const drawn = JSON.stringify(d.items.map(({ x, y, ...rest }) => rest));
    if (drawn !== this.drawn) { this.drawn = drawn; this.table(); }
    this.refresh();
    if (!this.Plotly) {
      loadPlotly(d.plotly).then((P) => { if (!this.closed) { this.Plotly = P; this.draw(); } },
        () => { this.none.textContent = "The chart could not be loaded. Reload the page to try again. The table still works."; this.none.hidden = false; });
    }
  }

  // --------------------------------------------------- choosing and filtering
  refresh() {
    const from = parseFloat(this.from.value), to = parseFloat(this.to.value);
    this.shown = this.d.items.filter((i) => (!this.reason.value || i.kind === this.reason.value) && !(i.time < from) && !(i.time > to)
      && (!this.only.checked || this.chosen.has(i.key)));
    const shown = new Set(this.shown);
    for (const i of this.d.items) {
      const row = this.rows.get(i.key), on = this.chosen.has(i.key);
      row.hidden = !shown.has(i);
      row.classList.toggle("on", on);
      row.querySelector("input").checked = on;
    }
    this.none.hidden = this.shown.length > 0;
    this.none.textContent = this.only.checked && !this.chosen.size ? "Nothing is selected yet." : "No path matches these filters.";
    if (this.hovered && !shown.has(this.hovered)) this.hover(null);
    this.buttons();
    this.plan();
  }

  toggle(item, scroll) {
    if (!this.chosen.delete(item.key)) this.chosen.add(item.key);
    this.refresh();
    const row = this.rows.get(item.key);
    if (scroll && !row.hidden) {  // only the table scrolls, never the page
      const top = row.offsetTop - this.body.parentElement.tHead.offsetHeight;
      if (top < this.scroll.scrollTop || row.offsetTop + row.offsetHeight > this.scroll.scrollTop + this.scroll.clientHeight) this.scroll.scrollTop = top;
    }
  }

  act(what, wanted) {
    const keys = this.d.items.filter((i) => this.chosen.has(i.key) && wanted(i)).map((i) => i.key);
    if (!keys.length) return;
    keys.forEach((k) => this.chosen.delete(k));
    this.out.add({ do: what, keys });
    this.refresh();
  }

  buttons() {
    const chosen = this.d.items.filter((i) => this.chosen.has(i.key)), added = chosen.filter((i) => i.added).length, busy = this.out.pending.length > 0;
    const fresh = chosen.length - added, hidden = chosen.filter((i) => !this.shown.includes(i)).length;
    this.back.textContent = `Add Back Selected${fresh ? ` (${fresh})` : ""}`;
    this.back.disabled = busy || !fresh;
    this.again.hidden = !this.d.items.some((i) => i.added);
    this.again.textContent = `Reject Again${added ? ` (${added})` : ""}`;
    this.again.disabled = busy || !added;
    this.undo.disabled = busy || !this.d.undo;
    this.clear.disabled = !chosen.length;
    this.count.textContent = busy ? "Updating…" : `${chosen.length} selected${hidden ? `, ${hidden} hidden by the filters` : ""}. Showing ${this.shown.length} of ${this.d.items.length}.`;
  }

  table() {
    this.rows.clear();
    this.body.replaceChildren(...this.d.items.map((i) => {
      const row = make("tr"), box = Object.assign(make("input"), { type: "checkbox" }), cell = (...what) => { const c = make("td"); c.append(...what); row.append(c); return c; };
      box.setAttribute("aria-label", `Select ${i.id}`);
      box.onclick = (e) => { e.stopPropagation(); this.toggle(i); };
      cell(box);
      cell(make("b", "", i.id));
      cell(...pills(i.tags), ...(i.shot ? [make("span", "rj-shot", i.shot)] : []));
      const picture = cell();
      if (i.preview) picture.append(Object.assign(make("img"), { src: i.preview, alt: `Path of ${i.id}`, width: 107, height: 60 }));
      cell(i.time.toFixed(2));
      cell(i.reason);
      for (const v of [i.travel, i.speed, i.angle, i.points, i.frame]) cell(String(v)).className = "num";
      row.onclick = () => this.toggle(i);
      row.onpointerenter = () => this.hover(i);
      row.onpointerleave = () => this.hover(null);
      this.rows.set(i.key, row);
      return row;
    }));
  }

  // ---------------------------------------------------------------- hovering
  inPicture(e) {
    const r = this.plot.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top - BAR;
    return x >= 0 && y >= 0 && x <= r.width && y <= r.height - BAR ? [x, y] : null;
  }

  view() {  // which part of the frame is shown, and its scale. The y axis points down, so its range ends at the top
    const { xaxis, yaxis } = this.plot._fullLayout, [x0, x1] = xaxis.range, [y1, y0] = yaxis.range;
    return { x0, y0, kx: this.plot.clientWidth / (x1 - x0), ky: (this.plot.clientHeight - BAR) / (y1 - y0) };
  }

  nearest(e) {  // the nearest path, measured to its lines and not only to its points
    const at = this.inPicture(e);
    if (!at || !this.plotted) return null;
    const { x0, y0, kx, ky } = this.view();
    let best = null;
    const near = [];
    for (const item of this.shown) {
      let least = Infinity, px, py;
      for (let i = 0; i < item.x.length; i++) {
        const x = (item.x[i] - x0) * kx - at[0], y = (item.y[i] - y0) * ky - at[1];
        let d = x * x + y * y;
        if (i) {
          const dx = x - px, dy = y - py, n = dx * dx + dy * dy, f = n ? Math.min(1, Math.max(0, -(px * dx + py * dy) / n)) : 0;
          d = Math.min(d, (px + f * dx) ** 2 + (py + f * dy) ** 2);
        }
        if (d < least) least = d;
        px = x; py = y;
      }
      least = Math.sqrt(least);
      if (least <= REACH) near.push([item, least]);
      if (least <= REACH && (!best || least < best.distance)) best = { item, distance: least };
    }
    // Paths that cannot be told apart at this spot are named, so that they can be found in the table.
    if (best) best.others = near.filter(([i, d]) => i !== best.item && d <= best.distance + 2).map(([i]) => i.id);
    return best;
  }

  move(e) {
    if (e.buttons || (e.target.closest && e.target.closest(".modebar"))) return this.hover(null);
    const hit = this.nearest(e);
    this.hover(hit && hit.item, hit, e);
  }

  hover(item, hit, e) {
    if (item !== this.hovered) {
      if (this.hovered) this.rows.get(this.hovered.key)?.classList.remove("over");
      this.hovered = item;
      if (item) { this.rows.get(item.key)?.classList.add("over"); this.chart.dataset.hover = item.id; }
      else delete this.chart.dataset.hover;
      this.chart.classList.toggle("hit", !!hit);
      if (this.plotted) this.highlight();
    }
    this.tip.hidden = !hit;
    if (!hit) return;
    const lines = [make("div", "rj-title"), make("div", "", `${item.time.toFixed(2)} s · ${item.points} points`), make("div", "", item.reason),
      make("div", "", `Traveled ${item.travel} in · ${item.speed} ft/s`)];
    lines[0].append(make("b", "", item.id), ...pills(item.tags));
    if (hit.others.length) lines.push(make("div", "rj-also", `Also here: ${hit.others.slice(0, 6).join(", ")}${hit.others.length > 6 ? "…" : ""}`));
    this.tip.replaceChildren(...lines);
    const r = this.chart.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, w = this.tip.offsetWidth, h = this.tip.offsetHeight;
    this.tip.style.left = `${x + 16 + w > r.width ? Math.max(0, x - w - 16) : x + 16}px`;
    this.tip.style.top = `${y + 16 + h > r.height ? Math.max(0, y - h - 12) : y + 16}px`;
  }

  highlight() {  // drawn over the chart, because Plotly takes too long to redraw at every move of the mouse
    const i = this.hovered;
    this.chart.classList.toggle("faded", !!i);
    if (!i) return this.over.replaceChildren();
    const { x0, y0, kx, ky } = this.view(), color = i.added ? GREEN : POLLEN;
    const points = i.x.map((x, n) => `${((x - x0) * kx).toFixed(1)},${((i.y[n] - y0) * ky).toFixed(1)}`);
    if (points.length === 1) points.push(points[0]);
    this.over.replaceChildren(...[[INK, 10], [this.chosen.has(i.key) ? WHITE : INK, 8], [color, 5]].map(([stroke, width]) => {
      const line = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
      for (const [k, v] of Object.entries({ points: points.join(" "), stroke, "stroke-width": width, fill: "none", "stroke-linecap": "round", "stroke-linejoin": "round" })) line.setAttribute(k, v);
      return line;
    }));
  }

  // ----------------------------------------------------------------- drawing
  plan() {
    cancelAnimationFrame(this.soon);
    this.soon = requestAnimationFrame(() => this.draw());
  }

  draw() {
    const d = this.d, room = Math.min(this.printing || this.chart.clientWidth, (640 * d.w) / d.h);
    if (!this.Plotly || !room || this.closed) return;
    const width = Math.round(room), height = Math.round((room * d.h) / d.w) + BAR;
    this.plot.style.width = `${width}px`;
    this.plot.style.height = `${height}px`;
    const path = (items, color, size) => {  // many paths as one line with gaps, which stays fast
      const x = [], y = [];
      for (const i of items) { x.push(...i.x, null); y.push(...i.y, null); }
      return { type: "scatter", mode: "lines+markers", x, y, hoverinfo: "skip", line: { color, width: size }, marker: { color, size: size + 2, line: { width: 0 } } };
    };
    const on = this.shown.filter((i) => this.chosen.has(i.key)), off = this.shown.filter((i) => !this.chosen.has(i.key));
    const back = (i) => i.added, not = (i) => !i.added;
    const traces = [path(off, INK, 5), path(off.filter(not), POLLEN, 2), path(off.filter(back), GREEN, 2),
      path(on, INK, 11), path(on, WHITE, 8), path(on.filter(not), POLLEN, 4), path(on.filter(back), GREEN, 4)];
    const axis = (range) => ({ range, visible: false, minallowed: 0, maxallowed: Math.max(...range), autorange: false });
    const layout = {
      width, height, margin: { l: 0, r: 0, t: BAR, b: 0 }, showlegend: false, hovermode: false, dragmode: "zoom", uirevision: d.context,
      paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(140,130,112,.45)", modebar: { bgcolor: "rgba(0,0,0,0)", color: "#8C8270", activecolor: "#B87A00" },
      xaxis: axis([0, d.w]), yaxis: { ...axis([d.h, 0]), scaleanchor: "x", scaleratio: 1 },
      images: d.url ? [{ source: d.url, xref: "x", yref: "y", x: 0, y: 0, sizex: d.w, sizey: d.h, sizing: "stretch", layer: "below" }] : [],
      shapes: d.zone ? [{ type: "rect", x0: d.zone[0], y0: d.zone[1], x1: d.zone[2], y1: d.zone[3], line: { color: POLLEN, width: 1.5, dash: "dash" } }] : [],
    };
    this.Plotly.react(this.plot, traces, layout, { displaylogo: false, showTips: false, displayModeBar: true, doubleClick: "reset",
      modeBarButtons: [["zoom2d", "pan2d"], ["zoomIn2d", "zoomOut2d", "resetScale2d"]] });
    if (!this.plotted) this.plot.on("plotly_relayout", () => this.hover(null));
    this.plotted = true;
    Object.assign(this.over.style, { top: `${BAR}px`, width: `${width}px`, height: `${height - BAR}px` });
    if (this.hovered) this.highlight();
  }
}
