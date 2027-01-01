// The charts by shot, the trajectories and the drop test. Python says what to draw (see graph() in review.py), Plotly draws
// it, and graph.js moves and zooms it. outbox.js and graph.js come before this file.
const STEPS = [1, 2, 5, 10, 20, 50, 100, 200, 500];

export default function ({ data, parentElement, setStateValue }) {
  const view = (parentElement.launchlabChart ||= new Chart(parentElement));
  view.update(data, (value) => setStateValue("edit", value));
  return () => {
    view.close();
    delete parentElement.launchlabChart;
  };
}

class Chart {
  constructor(root) {
    this.plot = root.querySelector(".chart-plot");
    this.graph = new Graph(this.plot, { extra: () => this.ticks(), pick: () => this.pick() });
    this.out = new Outbox();
    this.legend = make("div", "graph-legend");
    this.plot.before(this.legend);
    this.watch = new ResizeObserver(() => this.draw());
    this.watch.observe(this.plot);
    onTheme(this.plot, () => this.draw());
    this.paper = () => { this.printing = this.d.paper; this.draw(); };
    this.screen = () => { this.printing = 0; this.draw(); };
    window.addEventListener("beforeprint", this.paper);
    window.addEventListener("afterprint", this.screen);
  }

  close() {
    this.closed = true;
    this.watch.disconnect();
    this.graph.close();
    this.out.close();
    this.legend.remove();
    window.removeEventListener("beforeprint", this.paper);
    window.removeEventListener("afterprint", this.screen);
    if (this.plotted) this.Plotly.purge(this.plot);
  }

  // The shot in the message that Plotly shows, so that a click always opens the shot that the message names.
  over(e) {
    const p = this.d.picks && e?.points?.[0], meta = p && p.fullData.meta;
    this.shot = !p ? null : meta === "x" ? p.x : meta || null;
    this.plot.classList.toggle("hit", !!this.shot);
  }

  pick() {
    if (!this.shot) return false;
    const shot = this.shot;
    this.over(null);
    this.Plotly.Fx.unhover(this.plot);
    this.out.add(shot);
    return true;
  }

  update(d, send) {
    this.d = d;
    this.out.update(send, d.context, d.ack);
    this.plot.setAttribute("aria-label", d.label);
    this.plot.style.height = `${d.height}px`;
    this.legend.replaceChildren(...d.legend.map(({ kind, name, color, fill }) => {
      const item = make("span", ""), mark = make("i", kind);
      if (kind !== "band") mark.style.borderColor = color;
      if (fill) mark.style.background = fill;
      item.append(mark, name);
      return item;
    }));
    this.draw();
    if (this.Plotly) return;
    loadPlotly(d.plotly).then((P) => { if (!this.closed) { this.Plotly = this.graph.Plotly = P; this.draw(); } },
      () => { this.plot.textContent = "The chart could not be loaded. Reload the page to try again."; });
  }

  draw() {
    const d = this.d, width = this.printing || this.plot.clientWidth;
    if (!d || !this.Plotly || this.closed || !width) return;  // a tab that is not open has no width
    const style = getComputedStyle(this.plot), dark = !this.printing && parseInt(style.color.match(/\d+/)) > 128;
    const colors = Object.entries(d.swap).map(([name, pair]) => [name, pair[+dark]]), ink = colors[0][1];
    const look = JSON.stringify([d, width, ink, style.backgroundColor]);
    if (look === this.look) return;
    this.look = look;
    const { data, layout } = JSON.parse(colors.reduce((text, [name, color]) => text.replaceAll(name, color), d.figure));
    const fit = (size) => this.graph.fit({ limits: d.limits, equal: d.equal, context: d.context, size });
    const m = layout.margin, room = [width - m.l - m.r, d.height - m.t - m.b], range = fit(room);
    Object.assign(layout, { width, height: d.height, dragmode: false, hoverdistance: 12, font: { ...layout.font, color: ink },
      hoverlabel: { bgcolor: style.backgroundColor, bordercolor: colors[2][1], font: { color: ink, size: 13 } } });
    Object.assign(layout.xaxis, { range: range.x, autorange: false, fixedrange: true });
    Object.assign(layout.yaxis, { range: range.y, autorange: false, fixedrange: true });
    this.Plotly.react(this.plot, data, layout, FIXED);
    if (!this.plotted) {
      this.plot.on("plotly_hover", (e) => this.over(e));
      this.plot.on("plotly_unhover", () => this.over(null));
    }
    this.plotted = true;
    const more = this.ticks(), { w, h } = this.plot._fullLayout._size;
    if (more["xaxis.dtick"] === layout.xaxis.dtick) delete more["xaxis.dtick"];
    if (w !== room[0] || h !== room[1]) {  // Plotly made room for a long label or a second row of the legend
      const now = fit([w, h]);
      Object.assign(more, { "xaxis.range": now.x, "yaxis.range": now.y });
    }
    if (Object.keys(more).length) this.Plotly.relayout(this.plot, more);
  }

  ticks() {  // the label of every shot number if there is room, or else evenly spaced ones
    if (!this.d.numbers) return {};
    const [low, high] = this.graph.view, room = this.plot._fullLayout._size.w / (high - low);
    const least = String(Math.round(high)).length * 8 + 12;
    return { "xaxis.dtick": STEPS.find((s) => s * room >= least) || 1000 };
  }
}
