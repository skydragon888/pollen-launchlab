"""Drawing on a video frame in the browser (see canvas.js).

Points and boxes show up at once and can be dragged. Python gets the result when the
mouse is released, in the pixels of the picture passed in, whatever size it is shown at.
"""
from __future__ import annotations

from pathlib import Path

import cv2
import streamlit as st
from streamlit.runtime import get_instance

HTML = '<div class="frame"><img alt="Video frame" draggable="false"><canvas></canvas></div>'
CSS = """
.frame {position: relative; width: 100%; background: #8886; border-radius: .4rem; overflow: hidden}
.frame img {display: block; width: 100%; height: 100%; opacity: 0}
.frame.ready img {opacity: 1}
.frame canvas {color: var(--yellow-solid); transition: color 1ms; position: absolute; inset: 0; width: 100%; height: 100%; touch-action: none; user-select: none}
"""
_component = st.components.v2.component("launchlab_canvas", html=HTML, css=CSS,
                                        js=(Path(__file__).parent / "canvas.js").read_text(encoding="utf-8"))


# Starts a download once for every new token. It shows nothing itself.
_download = st.components.v2.component("launchlab_download", html="<i hidden></i>", js="""
const here = (url) => url && new URL(url.replace(/^\\//, ""), (window.__streamlit?.BACKEND_BASE_URL || new URL("./", window.location.href).href).replace(/\\/?$/, "/")).href;
const started = (window.launchlabStarted ??= new Set());
export default function ({ data }) {
  if (!data || !data.token || started.has(data.token)) return;
  started.add(data.token);
  const link = document.createElement("a");
  link.href = here(data.url);
  link.download = data.name;
  document.body.appendChild(link);
  link.click();
  link.remove();
}""")


def start_download(key, content: bytes, name: str, mime: str, token: str):
    """Hand a finished file to the browser, as if a link to it had been clicked."""
    url = get_instance().media_file_mgr.add(content, mime, f"download-{key}", file_name=name, is_for_static_download=True)
    _download(key=f"download_{key}", data={"url": url, "name": name, "token": token}, height=0)


def jpeg(frame) -> bytes:
    return cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()


def canvas(key, picture: bytes, size, tool, on_edit, context="", marks=None, **options):
    """Show a JPEG picture and let the user draw on it.

    `tool` is "points", "box" or "pick". `on_edit(value)` runs once for every finished
    edit, before the page is redrawn. The value is a box, a clicked place, or for points
    {"i": index of the point that moved, or None for a new one, "p": its place}. `context` names what is being drawn: edits made for
    another context are dropped. The browser keeps the picture as long as its bytes do not
    change, so drawing never reloads it.
    """
    ss = st.session_state
    done = ss.setdefault("canvas_done", {})
    done.setdefault(key, 0)

    def changed():
        got = (ss.get(key) or {}).get("edit")
        for e in (got or {}).get("edits", ()):
            if e["seq"] > done[key]:
                done[key] = e["seq"]
                if got["context"] == context and not options.get("disabled"):
                    on_edit(e["value"])

    url = get_instance().media_file_mgr.add(picture, "image/jpeg", f"canvas-{key}")
    w, h = size
    _component(key=key, on_edit_change=changed, data={
        "url": url, "w": w, "h": h, "tool": tool, "marks": marks, "context": context, "ack": done[key],
        "maxHeight": 900, "least": 10, "most": 2, "closed": False, "labels": [], **options})
