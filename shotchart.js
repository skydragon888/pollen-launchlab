// The charts of angle and speed by shot. Plotly draws them; this file picks the shot numbers to label, so that they stay
// horizontal and readable at any width and zoom. outbox.js comes before this file.
const STEPS = [1, 2, 5, 10, 20, 50, 100, 200, 500];
const ON_PAPER = 345;  // width when the page is printed, two charts side by side

export default function ({ data, parentElement }) {
  const view = (parentElement.launchlabShots ||= new ShotChart(parentElement));
  view.update(data);
  return () => {
    view.close();
    delete parentElement.launchlabShots;
  };
}

class ShotChart {
  constructor(root) {
    this.plot = root.querySelector(".shots-plot");
    this.watch = new ResizeObserver(() => this.draw());
    this.watch.observe(this.plot);
    this.paper = () => { this.printing = ON_PAPER; this.draw(); };
    this.screen = () => { this.printing = 0; this.draw(); };
    window.addEventListener("beforeprint", this.paper);
    window.addEventListener("afterprint", this.screen);
  }

  close() {
    this.closed = true;
    this.watch.disconnect();
    window.removeEventListener("beforeprint", this.paper);
    window.removeEventListener("afterprint", this.screen);
    if (this.plotted) this.Plotly.purge(this.plot);
  }

  update(d) {
    this.d = d;
    this.plot.setAttribute("aria-label", d.label);
    this.draw();
    if (this.Plotly) return;
    loadPlotly(d.plotly).then((P) => { if (!this.closed) { this.Plotly = P; this.draw(); } },
      () => { this.plot.textContent = "The chart could not be loaded. Reload the page to try again."; });
  }

  draw() {
    const width = this.printing || this.plot.clientWidth;
    if (!this.Plotly || this.closed || !width) return;  // a tab that is not open has no width
    const style = getComputedStyle(this.plot), look = JSON.stringify([this.d.figure, width, style.color, style.backgroundColor]);
    if (look === this.look) return;
    this.look = look;
    const { data, layout } = JSON.parse(this.d.figure);
    Object.assign(layout, { width, font: { ...layout.font, color: style.color },
      hoverlabel: { bgcolor: style.backgroundColor, bordercolor: "#B87A00", font: { color: style.color, size: 13 } } });
    this.Plotly.react(this.plot, data, layout, { displaylogo: false, modeBarButtons: [["zoom2d", "pan2d"], ["zoomIn2d", "zoomOut2d", "resetScale2d"]] });
    if (!this.plotted) {
      this.plotted = true;
      this.plot.on("plotly_relayout", () => this.label());
    }
    this.label();
  }

  label() {  // every shot if there is room, or else evenly spaced ones
    const axis = this.plot._fullLayout.xaxis, [low, high] = axis.range, room = axis._length / (high - low);
    const least = String(Math.round(high)).length * 8 + 12;
    const step = STEPS.find((s) => s * room >= least) || 1000;
    if (axis.dtick !== step) this.Plotly.relayout(this.plot, { "xaxis.dtick": step });
  }
}
