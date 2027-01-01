"""Parts of the page that run in the browser: the graphs, the shot list with tags, the shot table, the Rejected tab, and the
suggested frames of step 3.

The browser handles hovering, moving, zooming, selecting and filtering by itself (graph.js, picker.js, tracks.js). Python hears only about
finished choices. outbox.js makes sure that none of them is lost while the page redraws.
"""
from __future__ import annotations

import html
from pathlib import Path

import numpy as np
import plotly
import streamlit as st
from streamlit.runtime import get_instance

import colors

FOLDER = Path(__file__).parent
# The colors are set once for the whole page (see colors.py).
TAG_CSS = """
.tag {display: inline-block; font-size: .78rem; font-weight: 600; line-height: 1.35; padding: .08rem .55rem; border-radius: 1rem; white-space: nowrap}
.tag.green {background: var(--green-back); color: var(--green-text); box-shadow: inset 0 0 0 1px var(--green-line)}
.tag.outline {background: transparent; color: var(--green-text); box-shadow: inset 0 0 0 1.5px var(--green-text)}
.tag.gray {background: var(--chip); color: var(--ink); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--ink) 18%, transparent)}
.tag.red {background: var(--red-back); color: var(--red-text); box-shadow: inset 0 0 0 1px var(--red-line)}
.tag.yellow {background: var(--yellow-back); color: var(--yellow-text); box-shadow: inset 0 0 0 1px var(--yellow-line)}
"""
PICKER_CSS = TAG_CSS + """
* {box-sizing: border-box}
button {width: 100%; min-height: 2.5rem; display: flex; align-items: center; gap: .5rem; padding: .3rem .75rem; font: inherit; color: var(--ink);
        text-align: left; cursor: pointer; background: var(--st-secondary-background-color); border: 1px solid var(--st-border-color); border-radius: var(--st-base-radius, .6rem)}
button:hover, button:focus-visible, button[aria-expanded="true"] {border-color: var(--st-primary-color); outline: none}
.line {display: flex; flex-wrap: wrap; align-items: center; gap: .25rem .4rem; flex: 1; min-width: 0}
.name {min-width: 4.3rem; font-variant-numeric: tabular-nums} .level {min-width: 7.6rem; display: flex}
.arrow {width: .5rem; height: .5rem; border: solid var(--muted); border-width: 0 2px 2px 0; transform: translateY(-2px) rotate(45deg); flex: none}
.list {position: fixed; inset: auto; margin: 0; padding: .3rem; overflow-y: auto; color: var(--ink); background: light-dark(#fff, #242019); font: inherit;
       border: 1px solid var(--st-border-color); border-radius: var(--st-base-radius, .6rem); box-shadow: 0 6px 24px rgba(0, 0, 0, .25)}
.list .line {padding: .4rem .6rem; border-radius: .4rem; cursor: pointer; outline: none}
.list .line.at {background: var(--quiet)}
.list .line[aria-selected="true"] .name {font-weight: 700}
"""
TRACKS_CSS = """
.rj {display: flex; flex-direction: column; gap: .7rem; color: var(--ink); font-size: .95rem}
.rj [hidden] {display: none !important}
.rj-bar {display: flex; flex-wrap: wrap; align-items: center; gap: .5rem 1rem}
.rj label {display: flex; align-items: center; gap: .45rem; font-size: .9rem; margin: 0}
.rj select, .rj input[type="number"] {font: inherit; color: var(--ink); background: var(--st-secondary-background-color); border: 1px solid var(--st-border-color);
        border-radius: .5rem; padding: .35rem .5rem; height: 2.3rem}
.rj input[type="number"] {width: 5.2rem}
.rj input[type="checkbox"] {accent-color: var(--yellow-solid); width: 1.05rem; height: 1.05rem; margin: 0; cursor: pointer}
.rj input.rj-only {appearance: none; width: 2.1rem; height: 1.15rem; border-radius: 1rem; background: var(--chip); border: 1px solid var(--st-border-color); position: relative}
.rj input.rj-only::before {content: ""; position: absolute; width: .85rem; height: .85rem; top: .08rem; left: .1rem; border-radius: 50%; background: var(--muted); transition: left .12s}
.rj input.rj-only:checked {background: var(--yellow-solid)} .rj input.rj-only:checked::before {left: 1.03rem; background: var(--dark)}
.rj button {font: inherit; font-size: .95rem; color: var(--ink); background: transparent; border: 1px solid var(--st-border-color); border-radius: .6rem; min-height: 2.4rem; padding: .3rem .85rem; cursor: pointer}
.rj button:enabled:hover {border-color: var(--st-primary-color)}
.rj button:disabled {opacity: .45; cursor: not-allowed}
.rj button.rj-back:enabled {background: var(--yellow-solid); border-color: var(--yellow-solid); color: var(--dark); font-weight: 650}
.rj :is(button, select, input):focus-visible {outline: 2px solid var(--yellow-solid); outline-offset: 1px}
.rj-count, .rj-none {color: var(--muted); font-size: .88rem}
.rj-chart {position: relative; width: 100%} .rj-chart.hit, .rj-chart.hit * {cursor: pointer !important}
.rj-over {position: absolute; left: 0; pointer-events: none; overflow: hidden} .rj-chart.faded .scatterlayer {opacity: .22}
.rj-tip {position: absolute; z-index: 5; pointer-events: none; max-width: 21rem; padding: .5rem .7rem; border-radius: .5rem; font-size: .87rem; line-height: 1.45;
         background: light-dark(#fff, #242019); border: 1px solid var(--st-border-color); box-shadow: 0 4px 16px rgba(0, 0, 0, .3)}
.rj-title {display: flex; flex-wrap: wrap; align-items: center; gap: .3rem} .rj-also {color: var(--muted)}
.rj-scroll {max-height: 30rem; overflow: auto; position: relative; border: 1px solid var(--st-border-color); border-radius: .6rem}
.rj table {width: 100%; border-collapse: collapse; margin: 0; font-size: .88rem}
.rj thead th {position: sticky; top: 0; z-index: 1; background: var(--quiet); text-align: left; font-weight: 600; padding: .45rem .55rem; border: none; white-space: nowrap}
.rj tbody td {padding: .35rem .55rem; border: none; border-top: 1px solid var(--st-border-color); vertical-align: middle}
.rj .num {text-align: right; font-variant-numeric: tabular-nums}
.rj tbody tr {cursor: pointer} .rj tbody tr.over {background: var(--quiet)} .rj tbody tr.on {background: color-mix(in srgb, var(--yellow-solid) 22%, transparent)}
.rj img {display: block; border-radius: .25rem; max-width: none}
.rj-shot {display: block; margin-top: .15rem; color: var(--muted); white-space: nowrap}
@media print {
  .rj-bar {display: none !important}
  .rj-scroll {max-height: none; overflow: visible; border: none} .rj thead th {position: static}
  .rj table {font-size: .68rem} .rj :is(td, th) {padding: .2rem .25rem !important; white-space: normal !important} .rj img {width: 71px; height: 40px}
  .rj td:first-child, .rj th:first-child {display: none} .rj-chart {break-inside: avoid} .rj tr {break-inside: avoid}
}
"""
TRACKS_HTML = """
<div class="rj">
  <div class="rj-bar">
    <label>Reason <select class="rj-reason"></select></label>
    <label>Time From <input class="rj-from" type="number" min="0" step="0.5" placeholder="Start" aria-label="Time from, in seconds"></label>
    <label>To <input class="rj-to" type="number" min="0" step="0.5" placeholder="End" aria-label="Time to, in seconds"> seconds</label>
    <label><input class="rj-only" type="checkbox" role="switch"> Show Selected Only</label>
  </div>
  <div class="rj-chart"><div class="rj-plot"></div><svg class="rj-over" aria-hidden="true"></svg><div class="rj-tip" role="tooltip" hidden></div></div>
  <div class="rj-none" hidden></div>
  <div class="rj-bar">
    <button class="rj-back" type="button">Add Back Selected</button>
    <button class="rj-again" type="button">Reject Again</button>
    <button class="rj-undo" type="button" title="Takes back the last Add Back or Reject Again.">Undo</button>
    <button class="rj-clear" type="button">Clear Selection</button>
    <span class="rj-count" role="status"></span>
  </div>
  <div class="rj-scroll" tabindex="0" role="region" aria-label="Rejections table"><table>
    <thead><tr><th></th><th>ID</th><th>Tags</th><th>Preview</th><th>Time (s)</th><th>Reason</th><th class="num">Traveled (in)</th>
      <th class="num">Speed</th><th class="num">Angle</th><th class="num">Points</th><th class="num">Frame</th></tr></thead>
    <tbody class="rj-body"></tbody></table></div>
</div>
"""


# These stand for a color in a figure, which is another one in each theme: the page's text, and the yellow of dots and of their edges.
INK, SOLID, EDGE = "#010203", "#010204", "#010205"
SWAP = {INK: ("#2A251D", "#F1EBDD"), SOLID: colors.PAIRS["yellow-solid"], EDGE: colors.PAIRS["yellow-text"]}
GRAPH_CSS = """
.theme-watch {transition: color 1ms}
.graph {cursor: grab; border-radius: .4rem} .graph :is(.draglayer, .draglayer *) {cursor: inherit !important}
.graph.scrolls {box-shadow: 0 0 0 2px var(--yellow-solid)} .graph.hit, .graph.hit * {cursor: pointer !important}
.graph-moving, .graph-moving * {cursor: grabbing !important; user-select: none !important; -webkit-user-select: none !important}
.graph-bar {display: flex; flex-wrap: wrap; align-items: center; gap: .3rem .7rem; margin: 0 0 .35rem; font-size: .82rem; color: var(--muted)}
.graph-hint {flex: 1 1 12rem} .graph-state {color: var(--ink); background: var(--yellow-back); border-radius: 1rem; padding: .05rem .6rem; font-weight: 600}
.graph-state[hidden] {display: none}
.graph-buttons {display: flex; gap: .3rem}
.graph-bar .graph-buttons button {font: inherit; font-size: .9rem; font-weight: 600; min-width: 2rem; min-height: 1.9rem; padding: .1rem .6rem; color: var(--ink); cursor: pointer;
        background: var(--st-secondary-background-color); border: 1px solid var(--st-border-color); border-radius: .5rem}
.graph-bar .graph-buttons button:hover {border-color: var(--st-primary-color)} .graph-bar .graph-buttons button:focus-visible {outline: 2px solid var(--yellow-solid); outline-offset: 1px}
.graph-legend {display: flex; flex-wrap: wrap; gap: .15rem 1rem; margin: 0 0 .3rem; font-size: .84rem; color: var(--ink)}
.graph-legend span {display: inline-flex; align-items: center; gap: .4rem} .graph-legend i {display: block; flex: none; box-sizing: border-box}
.graph-legend i.dot {width: .75rem; height: .75rem; border-radius: 50%; border: 2px solid} .graph-legend i.line {width: 1.5rem; border-top: 2.5px solid}
.graph-legend i.dash {width: 1.5rem; border-top: 2px dashed} .graph-legend i.band {width: 1.5rem; height: .75rem; border-radius: .15rem}
@media print {.graph-legend {print-color-adjust: exact; -webkit-print-color-adjust: exact; color: #2A251D} .graph-bar {display: none} .graph.scrolls {box-shadow: none}}
"""
CHART_CSS = GRAPH_CSS + """
.chart-plot {width: 100%; color: var(--ink); background-color: light-dark(#fff, #242019)}
@media screen {.chart-plot text {fill: var(--ink) !important}}
"""
MARKS_CSS = """
.strip {position: relative; height: 1.5rem; margin: 0 .38rem}
button {position: absolute; top: 0; width: 1.5rem; height: 1.5rem; margin-left: -.75rem; padding: 0; background: none; border: none; cursor: pointer; outline: none}
button::before {content: ""; position: absolute; left: 50%; top: 0; width: 2px; height: .5rem; margin-left: -1px; background: var(--muted)}
button::after {content: ""; position: absolute; left: 50%; top: .4rem; width: .75rem; height: .75rem; transform: translateX(-50%); border-radius: 50%; box-sizing: border-box;
        background: light-dark(#fff, #242019); border: 2px solid var(--muted)}
button:is(.over, :focus-visible)::after {border-color: var(--yellow-text); box-shadow: 0 0 0 3px color-mix(in srgb, var(--yellow-solid) 35%, transparent)}
button.on {z-index: 1} button.on::before {background: var(--yellow-text)}
button.on::after {width: 1rem; height: 1rem; background: var(--yellow-solid); border-color: var(--yellow-text)}
"""


TABLE_CSS = TAG_CSS + """
* {box-sizing: border-box}
.scroll {max-height: 30rem; overflow: auto; border: 1px solid var(--st-border-color); border-radius: .6rem; color: var(--ink); font-size: .88rem}
table {width: 100%; border-collapse: collapse; font-size: inherit}
th {position: sticky; top: 0; z-index: 1; background: var(--quiet); text-align: left; font-weight: 600; padding: .45rem .55rem; white-space: nowrap}
td {padding: .4rem .55rem; border-top: 1px solid var(--st-border-color); white-space: nowrap}
.num {text-align: right; font-variant-numeric: tabular-nums} td.long {white-space: normal; min-width: 17rem}
.tags {display: flex; gap: .4rem}
button {font: inherit; color: inherit; background: none; border: none; padding: 0; cursor: pointer}
.help {display: inline-grid; place-items: center; width: 1rem; height: 1rem; margin-left: .35rem; border: 1px solid var(--muted); border-radius: 50%;
       font-size: .68rem; color: var(--muted); cursor: help}
:is(button, .help):focus-visible {outline: 2px solid var(--yellow-solid); outline-offset: 1px}
.tip {position: fixed; inset: auto; margin: 0; max-width: 22rem; padding: .5rem .7rem; border: 1px solid var(--muted); border-radius: .5rem; font-size: .87rem;
      line-height: 1.45; color: var(--ink); background: light-dark(#fff, #242019); box-shadow: 0 4px 16px rgba(0, 0, 0, .3)}
@media print {
  .scroll {max-height: none; overflow: visible; border: none; font-size: .66rem; print-color-adjust: exact; -webkit-print-color-adjust: exact}
  th {position: static} :is(th, td) {padding: .22rem .25rem; white-space: normal; vertical-align: top} td.long {min-width: 0}
  .tag {font-size: .62rem; padding: .05rem .35rem} .help, .arrow {display: none} tr {break-inside: avoid}
}
"""


def _script(*names):
    return "\n".join((FOLDER / f).read_text(encoding="utf-8") for f in ("outbox.js", *names))


_picker = st.components.v2.component("launchlab_picker", css=PICKER_CSS, js=_script("picker.js"), html=(
    '<button type="button" aria-haspopup="listbox" aria-expanded="false"></button><div class="list" role="listbox" popover="manual"></div>'))
# Plotly puts its own styles in the page, so this one cannot be kept apart from it.
_tracks = st.components.v2.component("launchlab_tracks", html=TRACKS_HTML, css=GRAPH_CSS + TRACKS_CSS, js=_script("graph.js", "tracks.js"),
                                     isolate_styles=False)

_chart = st.components.v2.component("launchlab_chart", html='<div class="chart-plot" role="img"></div>', css=CHART_CSS,
                                    js=_script("graph.js", "chart.js"), isolate_styles=False)
# Streamlit takes drawings out of st.html, so they are put in the page here. They use the page's own styles.
_drawing = st.components.v2.component("launchlab_drawing", html="<div></div>", isolate_styles=False, js="""
export default function ({ data, parentElement }) {
  const box = parentElement.querySelector("div");
  if (box.launchlabHtml !== data.html) box.innerHTML = box.launchlabHtml = data.html;
}""")
_scroll = st.components.v2.component("launchlab_scroll", html="<div></div>", js="""
export default function ({ data }) {
  if (!data.turn || window.launchlabTurn === data.turn) return;
  window.launchlabTurn = data.turn;
  const { at, opens, flash } = data.aim;
  const look = (left) => {  // the step may appear a moment later
    const card = document.querySelector(`.st-key-card_${data.step}`);
    const box = opens && document.querySelector(opens);
    if (box && !box.open) box.querySelector("summary").click();
    const place = at && document.querySelector(at);
    if ((!card?.offsetHeight || (at && !place?.offsetHeight)) && left) return setTimeout(look, 60, left - 1);
    if (place?.offsetHeight) {
      if (place.getAttribute("role") === "tab") place.click();
      const tall = place.offsetHeight > window.innerHeight * 0.6;
      place.scrollIntoView({ block: flash && !tall ? "center" : "start" });
      if (flash) {
        place.classList.add("aimed");
        setTimeout(() => place.classList.remove("aimed"), 2700);
        place.querySelector("input, button, canvas")?.focus({ preventScroll: true });
      }
    } else if (data.step === 1) document.querySelector('[data-testid="stMain"]').scrollTo({ top: 0 });
    else card?.scrollIntoView({ block: "start" });
  };
  requestAnimationFrame(() => look(30));
}""")
_uploading = st.components.v2.component("launchlab_uploading", js=(FOLDER / "uploading.js").read_text(encoding="utf-8"), css="""
.up-words {font-size: .875rem; margin-bottom: .35rem}
.up-bar {height: .5rem; border-radius: .25rem; background: var(--chip); overflow: hidden}
.up-fill {height: 100%; width: 0; border-radius: .25rem; background: var(--yellow-solid); transition: width .2s}
.up-large {padding: .75rem 1rem; border-radius: .5rem; background: var(--yellow-back); color: var(--yellow-text)}
[hidden] {display: none}
""", html='<div class="up-box" hidden><div class="up-words"></div><div class="up-bar" role="progressbar" aria-label="Uploading" aria-valuemin="0" aria-valuemax="100">'
          '<div class="up-fill"></div></div></div><div class="up-large" role="alert" hidden></div>')


def uploading(key, most, too_large):
    """How much of a video was sent, and a message if it has more than `most` bytes (see uploading.js)."""
    _uploading(key=key, data={"most": most, "too_large": too_large})


_marks = st.components.v2.component("launchlab_marks", html='<div class="strip" role="group" aria-label="Suggested frames"></div>', css=MARKS_CSS,
                                    js=_script("marks.js"))

_table = st.components.v2.component("launchlab_table", css=TABLE_CSS, js=_script("shottable.js"), html=(
    '<div class="scroll" tabindex="0" role="region" aria-label="Shot table"><table><thead><tr></tr></thead><tbody></tbody></table></div>'
    '<div class="tip" role="tooltip" popover="manual"></div>'))


@st.cache_resource
def _plotly_code() -> bytes:
    """The browser half of Plotly, which comes with the Python package."""
    return (Path(plotly.__file__).parent / "package_data" / "plotly.min.js").read_bytes()


def tag_html(tags, why="") -> str:
    """Tags for the page. `why` shows when the mouse is over the first one, or when it has the keyboard."""
    out = [f'<span class="tag {color}">{html.escape(text)}</span>' for text, color in tags]
    if why:
        out[0] = f'<span class="why" tabindex="0">{out[0]}<span class="tip" role="tooltip">{html.escape(why)}</span></span>'
    return "".join(out)


def _listener(key, context, on_value):
    """(callback, last click that was handled). Each click is handled once, and only in the context it was made in."""
    ss = st.session_state
    done = ss.setdefault("canvas_done", {})
    done.setdefault(key, 0)

    def changed():
        got = (ss.get(key) or {}).get("edit")
        for e in (got or {}).get("edits", ()):
            if e["seq"] > done[key]:
                done[key] = e["seq"]
                if got["context"] == context:
                    on_value(e["value"])

    return changed, done[key]


def shot_picker(key, label, options, value, on_pick, context):
    """A list to pick from. `options` are {"value", "name", "tags"}, and tags are (text, color) pairs."""
    changed, ack = _listener(key, context, on_pick)
    _picker(key=key, on_edit_change=changed, data={"label": label, "options": options, "value": value, "context": context, "ack": ack})


def shot_table(key, columns, rows):
    """A table that can be sorted by clicking a title. A column is {"name", "help", "kind"}, where kind is "num", "long"
    or "". A cell is {"text", "sort"}, or {"tags", "sort"} with (text, color) pairs."""
    _table(key=key, data={"columns": columns, "rows": rows})


def _plotly_url():
    return get_instance().media_file_mgr.add(_plotly_code(), "text/javascript", "plotly-code")


def drawing(key, content: str):
    """HTML with SVG drawings, made by the app itself and never from a file or anything typed."""
    _drawing(key=key, data={"html": content})


def scroll_to(key, step, turn, aim):
    """Bring a step into view, once for every new `turn`. `aim` has "at", a part of it to go to (a tab there is opened), "opens", a
    closed part to open first, and "flash", to mark the place for a moment."""
    _scroll(key=key, data={"step": step, "turn": turn, "aim": {"at": "", "opens": "", "flash": False, **aim}})


def limits_of(x, y, margin=0.06):
    """How far a graph may be moved: the area with data and a little more, below zero only if the data is there."""
    out = []
    for v in (x, y):
        v = np.asarray(v, float)
        low, high = float(np.nanmin(v)), float(np.nanmax(v))
        more = max((high - low) * margin, 1e-3 * max(abs(low), abs(high), 1))
        out += [max(0.0, low - more) if low >= 0 else low - more, min(0.0, high + more) if high < 0 else high + more]
    return out


def legend_of(figure):
    """What the marks of a chart mean. The page draws this above the chart, where it wraps and is never cut off."""
    out = []
    for d in figure.data:
        if d.name and d.showlegend is not False:
            dots = d.mode == "markers"
            out.append({"kind": "dot" if dots else "dash" if d.line.dash else "line", "name": d.name,
                        "color": d.marker.line.color if dots else d.line.color, "fill": d.marker.color if dots else ""})
    for d in figure.layout.shapes:
        if d.showlegend:
            band = d.type == "rect"
            out.append({"kind": "band" if band else "dash", "name": d.name, "color": d.line.color,
                        "fill": f"color-mix(in srgb, {d.fillcolor} {d.opacity * 100:.0f}%, transparent)" if band else ""})
    for i in out:
        for k in ("color", "fill"):
            for name, css in ((INK, "currentColor"), (SOLID, "var(--yellow-solid)"), (EDGE, "var(--yellow-text)")):
                i[k] = (i[k] or "").replace(name, css)
    return out


def graph(key, figure, label, limits, context, height, equal=False, numbers=False, paper=690, shots=(), on_pick=None):
    """A chart that can be moved and zoomed within `limits` (see graph.js). The view is kept until `context` changes.

    `equal`: both scales stay the same. `numbers`: the x-axis has shot numbers, and as many are labeled as fit. `paper` is the
    width when printing. `shots` are the keys of all shots: a click on one calls `on_pick(key)`. The colors in SWAP become the ones of the theme.
    """
    changed, ack = _listener(key, str(context), lambda n: on_pick(shots[n - 1]) if on_pick and isinstance(n, int) and 0 < n <= len(shots) else None)
    _chart(key=key, on_edit_change=changed, data={"ack": ack, "picks": on_pick is not None, "figure": figure.to_json(), "label": label, "limits": limits, "context": str(context), "height": height, "legend": legend_of(figure),
                          "equal": equal, "numbers": numbers, "paper": paper, "swap": SWAP, "plotly": _plotly_url()})


def frame_marks(key, frames, now, last, on_pick, context):
    """Marks under a slider from 1 to `last`. A click on one calls `on_pick(frame)`."""
    changed, ack = _listener(key, context, lambda f: on_pick(f) if f in frames else None)
    _marks(key=key, on_edit_change=changed, data={"frames": frames, "now": now, "last": last, "context": context, "ack": ack})


def track_review(key, items, size, picture, zone, can_undo, on_act, context):
    """The paths of the rejected tracks over a frame (JPEG bytes, or None), with a table. `on_act(what, keys)` is called
    with "add", "reject" or "undo"."""
    media = get_instance().media_file_mgr
    known = {i["key"] for i in items}
    changed, ack = _listener(key, context, lambda v: on_act(v["do"], [k for k in v.get("keys", ()) if k in known]))
    _tracks(key=key, on_edit_change=changed, data={
        "items": items, "w": size[0], "h": size[1], "zone": zone, "undo": can_undo, "context": context, "ack": ack,
        "url": media.add(picture, "image/jpeg", f"tracks-{key}") if picture else None,
        "plotly": _plotly_url()})
