"""Parts of the page that run in the browser for checking shots: the shot list with tags, and the Rejected tab.

The browser handles hovering, selecting and filtering by itself (picker.js, tracks.js). Python hears only about
finished choices. outbox.js makes sure that none of them is lost while the page redraws.
"""
from __future__ import annotations

import html
from pathlib import Path

import plotly
import streamlit as st
from streamlit.runtime import get_instance

FOLDER = Path(__file__).parent
# The colors are set in app.py, once for the whole page.
TAG_CSS = """
.tag {display: inline-block; font-size: .78rem; font-weight: 600; line-height: 1.35; padding: .08rem .55rem; border-radius: 1rem; white-space: nowrap}
.tag.green {background: var(--done-back); color: var(--done-text); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--done-text) 35%, transparent)}
.tag.outline {background: transparent; color: var(--done-text); box-shadow: inset 0 0 0 1.5px var(--done-text)}
.tag.gray {background: var(--chip); color: var(--ink); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--ink) 18%, transparent)}
.tag.red {background: var(--bad-back); color: var(--bad-text); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--bad-text) 35%, transparent)}
.tag.yellow {background: var(--chosen); color: var(--ink); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--ink) 25%, transparent)}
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
.rj input[type="checkbox"] {accent-color: #F2B400; width: 1.05rem; height: 1.05rem; margin: 0; cursor: pointer}
.rj input.rj-only {appearance: none; width: 2.1rem; height: 1.15rem; border-radius: 1rem; background: var(--chip); border: 1px solid var(--st-border-color); position: relative}
.rj input.rj-only::before {content: ""; position: absolute; width: .85rem; height: .85rem; top: .08rem; left: .1rem; border-radius: 50%; background: var(--muted); transition: left .12s}
.rj input.rj-only:checked {background: #F2B400} .rj input.rj-only:checked::before {left: 1.03rem; background: var(--dark)}
.rj button {font: inherit; font-size: .95rem; color: var(--ink); background: transparent; border: 1px solid var(--st-border-color); border-radius: .6rem; min-height: 2.4rem; padding: .3rem .85rem; cursor: pointer}
.rj button:enabled:hover {border-color: var(--st-primary-color)}
.rj button:disabled {opacity: .45; cursor: not-allowed}
.rj button.rj-back:enabled {background: #F2B400; border-color: #F2B400; color: var(--dark); font-weight: 650}
.rj :is(button, select, input):focus-visible {outline: 2px solid #F2B400; outline-offset: 1px}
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
.rj tbody tr {cursor: pointer} .rj tbody tr.over {background: var(--quiet)} .rj tbody tr.on {background: color-mix(in srgb, #F2B400 22%, transparent)}
.rj img {display: block; border-radius: .25rem; max-width: none}
.rj-shot {display: block; margin-top: .15rem; color: var(--muted); white-space: nowrap}
@media print {
  .rj-bar {display: none !important} .rj .modebar-container {display: none}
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
      <th class="num">Speed (ft/s)</th><th class="num">Angle (°)</th><th class="num">Points</th><th class="num">Frame</th></tr></thead>
    <tbody class="rj-body"></tbody></table></div>
</div>
"""


SHOTS_CSS = """
.shots-plot {width: 100%; height: 360px; color: var(--ink); background-color: light-dark(#fff, #242019)}
"""


def _script(name):
    return "\n".join((FOLDER / f).read_text(encoding="utf-8") for f in ("outbox.js", name))


_picker = st.components.v2.component("launchlab_picker", css=PICKER_CSS, js=_script("picker.js"), html=(
    '<button type="button" aria-haspopup="listbox" aria-expanded="false"></button><div class="list" role="listbox" popover="manual"></div>'))
# Plotly puts its own styles in the page, so this one cannot be kept apart from it.
_tracks = st.components.v2.component("launchlab_tracks", html=TRACKS_HTML, css=TRACKS_CSS, js=_script("tracks.js"), isolate_styles=False)

_shots = st.components.v2.component("launchlab_shots", html='<div class="shots-plot" role="img"></div>', css=SHOTS_CSS, js=_script("shotchart.js"),
                                    isolate_styles=False)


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


def _plotly_url():
    return get_instance().media_file_mgr.add(_plotly_code(), "text/javascript", "plotly-code")


def shot_chart(key, figure, label):
    """A chart with shot numbers on its x-axis. The browser labels as many of them as fit."""
    _shots(key=key, data={"figure": figure.to_json(), "label": label, "plotly": _plotly_url()})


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
