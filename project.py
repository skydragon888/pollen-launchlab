"""Project files: everything about both modes except the videos themselves.

A project is a zip file with a readable `project.json` and the number arrays in `arrays.npz`. Only plain
values and the few classes listed here can be stored, so opening a file from someone else never runs code.
"""
from __future__ import annotations

import dataclasses
import io
import json
import math
import zipfile

import numpy as np

import tracker as tr
import video as vid

FORMAT = 2  # 2: how much the picture changed at each blob is stored too
CLASSES = {c.__name__: c for c in (vid.Video, tr.Geometry, tr.SizeCheck, tr.Drop)}
MOST_BYTES = 2 << 30  # unpacked


class ProjectError(ValueError):
    pass


# ------------------------------------------------------------------ writing
def _pack(v, arrays):
    if isinstance(v, np.generic):
        v = v.item()
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, np.ndarray):
        arrays.append(v)
        return {"~": "array", "n": len(arrays) - 1}
    if isinstance(v, list):
        if v and all(isinstance(x, np.ndarray) and x.ndim == 2 and x.shape[1] == v[0].shape[1] and x.dtype == v[0].dtype
                     for x in v):  # thousands of small tables, kept as one
            arrays.append(np.concatenate(v))
            return {"~": "tables", "n": len(arrays) - 1, "rows": [len(x) for x in v]}
        return [_pack(x, arrays) for x in v]
    if isinstance(v, tuple):
        return {"~": "tuple", "v": [_pack(x, arrays) for x in v]}
    if isinstance(v, (set, frozenset)):
        return {"~": type(v).__name__, "v": [_pack(x, arrays) for x in sorted(v)]}
    if isinstance(v, dict):
        return {"~": "dict", "v": [[_pack(k, arrays), _pack(x, arrays)] for k, x in v.items()]}
    if type(v).__name__ == "Stills":
        return {"~": "Stills", "v": _pack({"every": v.every, "frames": v.frames, "images": v.images}, arrays)}
    if type(v).__name__ in CLASSES:
        return {"~": type(v).__name__, "v": _pack({f.name: getattr(v, f.name) for f in dataclasses.fields(v)}, arrays)}
    raise TypeError(f"{type(v).__name__} cannot be saved")


def save(state: dict, saved: str, version: str) -> bytes:
    """The bytes of a project file. Videos keep their details but not their location."""
    arrays, out = [], io.BytesIO()
    doc = {"app": "Pollen LaunchLab", "format": FORMAT, "version": version, "saved": saved, "state": _pack(_no_paths(state), arrays)}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as z:
        z.writestr("project.json", json.dumps(doc))
        numbers = io.BytesIO()
        np.savez(numbers, **{f"a{i}": a for i, a in enumerate(arrays)})
        z.writestr("arrays.npz", numbers.getvalue())
    return out.getvalue()


def _no_paths(v):
    if type(v).__name__ == "Video":  # by name: after an update of the app, a running page still holds the old class
        return vid.Video(**{f.name: getattr(v, f.name) for f in dataclasses.fields(v)} | {"path": "", "converted": False})
    return {k: _no_paths(x) for k, x in v.items()} if isinstance(v, dict) else v


# ------------------------------------------------------------------ reading
def _unpack(v, arrays):
    if isinstance(v, list):
        return [_unpack(x, arrays) for x in v]
    if not isinstance(v, dict):
        return v
    kind = v["~"]
    if kind == "array":
        return arrays[v["n"]]
    if kind == "tables":
        rows = v["rows"]
        if sum(rows) != len(arrays[v["n"]]):
            raise ValueError("tables do not add up")
        return [np.array(x) for x in np.split(arrays[v["n"]], np.cumsum(rows)[:-1])]
    if kind == "dict":
        return {_unpack(k, arrays): _unpack(x, arrays) for k, x in v["v"]}
    inner = _unpack(v["v"], arrays)
    if kind in ("tuple", "set", "frozenset"):
        return {"tuple": tuple, "set": set, "frozenset": frozenset}[kind](inner)
    if kind == "Stills":
        stills = vid.Stills(1)
        stills.every, stills.frames, stills.images = inner["every"], inner["frames"], inner["images"]
        return stills
    return CLASSES[kind](**inner)


def load(raw: bytes, most=MOST_BYTES) -> dict:
    """{"state", "saved", "version"}. Raises ProjectError with a message for the user."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if sum(i.file_size for i in z.infolist()) > most:
                raise ProjectError("This project file is too large to open.")
            doc = json.loads(z.read("project.json"))
            if doc.get("app") != "Pollen LaunchLab":
                raise ProjectError("This is not a Pollen LaunchLab project.")
            if doc["format"] > FORMAT:
                raise ProjectError("This project was saved by a newer version of the app. Update the app to open it.")
            with np.load(io.BytesIO(z.read("arrays.npz")), allow_pickle=False) as f:
                arrays = [f[f"a{i}"] for i in range(len(f.files))]
        state = _no_paths(_unpack(doc["state"], arrays))  # a file must never point the app at a video by itself
        check(state)
        return {"state": state, "saved": str(doc["saved"]), "version": str(doc["version"])}
    except ProjectError:
        raise
    except zipfile.BadZipFile:
        raise ProjectError("This is not a Pollen LaunchLab project, or the file is damaged.") from None
    except Exception as e:  # anything else means that the contents are not what the app writes
        raise ProjectError(f"This project file is damaged and could not be opened ({type(e).__name__}: {e}).") from e


# ----------------------------------------------------------------- checking
def _require(ok, what):
    if not ok:
        raise ValueError(f"{what} is not valid")


def _number(v, low, high):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and low <= v <= high


RANGES = {"kernel": (1, 41), "inches": (0.1, 1200), "rect_w": (1, 1200), "rect_h": (1, 1200), "fps_custom": (1, 1000),
          "window": (0.03, 0.5), "min_travel": (3, 240), "min_speed": (0, 100),
          "good_speed": (0.5, 50), "good_angle": (0.1, 45), "fair_speed": (0.5, 50), "fair_angle": (0.1, 45),
          "differ_note": (1, 100), "differ_low": (1, 100)}
PAIRS = {"h": (0, 179), "s": (0, 255), "v": (0, 255), "size": (0.2, 3.0)}
CHOICES = {"fps_choice": (24, 25, 30, 60, 120, 240, "Custom"), "timing": ("auto", "timestamps", "constant"),
           "method": ("Side View", "Angled View"), "cal_tool": ("Set Distance", "Set Vertical"),
           "color_tool": ("Pick Color", "Draw Region"), "model": ("early", "drag"), "use_zone": (True, False),
           "include_low": (True, False), "ruler_ok": (True, False), "rectangle_ok": (True, False), "carried": (True, False), "color_ok": (True, False), "frame_used": (True, False), "analyzed": (True, False)}
POINTS = {"points": 2, "vertical": 2, "corners": 4}
KINDS = {"edits": dict, "undo": dict, "redo": dict, "suggested": dict, "split": frozenset, "added": list, "added_undo": list, "excluded": list,
         "file_id": str, "video_name": str, "mark": str, "stills": vid.Stills, "video": vid.Video, "detect_key": tuple, "marked": dict}


def _check_values(d):
    for k, v in d.items():
        if k in RANGES:
            _require(_number(v, *RANGES[k]) or (v is None and k in ("inches", "rect_w", "rect_h")), k)  # empty until typed
        elif k in PAIRS:
            _require(isinstance(v, tuple) and len(v) == 2 and all(_number(x, *PAIRS[k]) for x in v) and v[0] <= v[1], k)
        elif k in CHOICES:
            _require(any(type(v) is type(c) and v == c for c in CHOICES[k]), k)
        elif k in POINTS:
            _require(isinstance(v, list) and len(v) <= POINTS[k]
                     and all(len(p) == 2 and all(_number(x, -1e5, 1e5) for x in p) for p in v), k)
        elif k in ("roi", "zone"):
            _require(v is None or (isinstance(v, tuple) and len(v) == 4 and all(_number(x, 0, 1e5) for x in v)
                                   and v[0] < v[2] and v[1] < v[3]), k)
        elif k == "n_launched":
            _require(v is None or _number(v, 1, 500), k)
        elif k in KINDS:
            _require(isinstance(v, KINDS[k]), k)
        if k == "marked":
            _require(all(isinstance(n, str) and isinstance(m["basis"], str) and isinstance(m["shots"], list) for n, m in v.items()), k)
        elif k == "found":
            _require(v is None or (isinstance(v["of"], str) and all(isinstance(i["title"] + i["words"] + i["affects"], str) and isinstance(i["marked"], bool)
                                                                    for i in v["list"])), k)


def check(state):
    """Refuse a file that the page could not show, before anything of the current work is replaced."""
    _require(state["now"] in ("Launch Analyzer", "Drop Test"), "the mode")
    _check_values(state["extra"])
    for d in state["settings"].values():
        _check_values(d)
    for own in state["own"].values():
        _check_values(own)
        if "video" not in own:
            continue
        v = own["video"]
        _require(_number(v.width, 1, 1e5) and _number(v.height, 1, 1e5) and _number(v.fps, 0.01, 1e5) and v.path == "", "the video")
        _require(isinstance(v.pts, np.ndarray) and v.pts.ndim == 1 and v.frames >= 2 and np.all(np.diff(v.pts) > 0), "the video")
        _require(own.get("file_id") and own.get("video_name"), "the video")
        for k in ("cal_frame", "color_frame", "zone_frame"):
            _require(k not in own or _number(own[k], 1, v.frames), k)
        if "suggested" in own:
            _require(_number(own["suggested"]["fps"], 1, 1000) and all(
                len(p) == 4 and type(p[0]) is int and 0 <= p[0] < v.frames and all(_number(x, 0, 1e5) for x in p[1:])
                for p in own["suggested"]["spots"]), "the suggested frames")
        if "detections" in own:
            _require(len(own["detections"]) == v.frames and own["detect_key"][0] == own["file_id"]
                     and all(b.ndim == 2 and b.shape[1] in (9, tr.COLUMNS) for b in own["detections"]), "the tracking")
