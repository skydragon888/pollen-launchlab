import dataclasses
import io
import json
import zipfile

import numpy as np
import pytest
from reportlab.lib.pagesizes import letter

import project
import report
import tracker as tr
import video as vid


def state(**own):
    rng = np.random.default_rng(1)
    blobs = [np.where(rng.random((n, 9)) < 0.1, np.nan, rng.random((n, 9))) for n in (0, 3, 1, 0, 2)]
    stills = vid.Stills(5)
    stills.offer(0, np.zeros((72, 128, 3), np.uint8))
    video = vid.Video("/Users/someone/secret/clip.mov", 1280, 720, np.arange(5) / 60, 60.0, notes=["n"])
    return {"now": "Launch Analyzer", "separate": {}, "previews": {}, "extra": {"window": 0.15, "model": "early", "n_launched": 3},
            "settings": {"shared": {"h": (20, 40), "points": [(1.0, 2.0), (30.0, 40.0)], "cal_ref": np.eye(4, dtype=np.uint8),
                                    "undo": {"Side View": [{"points": [], "vertical": []}]}}},
            "own": {"Launch Analyzer": {
                "video": video, "video_name": "clip.mov", "file_id": "5-ab", "mark": "5-ab", "detections": blobs, "stills": stills,
                "detect_key": ("5-ab", (20, 90, 90), (40, 255, 255), 9, None), "split": frozenset({"1:2:3"}),
                "edits": {"1:2:3": {"deleted": {np.int64(4), 2}, "release": None}}, "excluded": ["a"],
                "marked": {"size": {"basis": "0f3a", "shots": ["1:2:3"]}}, "found": {"of": "1b", "list": [
                    {"title": "T", "words": "W.", "affects": "speed", "marked": True}]},
                "suggested": {"fps": 60.0, "spots": [(3, 10.5, 20.0, 8.0)]},
                "size_last": (("5-ab", tr.Geometry(6.0, 1.5)), tr.SizeCheck(2.8, 17.0, 6.0, 9, False)), **own}}}


def test_a_project_comes_back_the_same():
    before = state()
    raw = project.save(before, "2026-12-25T10:00", "2.1")
    assert b"someone" not in zipfile.ZipFile(io.BytesIO(raw)).read("project.json")
    got = project.load(raw)["state"]
    a, b = before["own"]["Launch Analyzer"], got["own"]["Launch Analyzer"]
    assert all(np.array_equal(x, y, equal_nan=True) and x.dtype == y.dtype for x, y in zip(a["detections"], b["detections"]))
    assert len(a["detections"]) == len(b["detections"])
    assert b["edits"] == {"1:2:3": {"deleted": {2, 4}, "release": None}}
    for k in ("detect_key", "split", "excluded", "size_last", "suggested", "marked", "found"):
        assert a[k] == b[k] and type(a[k]) is type(b[k])
    assert b["video"].path == "" and np.array_equal(a["video"].pts, b["video"].pts) and b["video"].notes == ["n"]
    assert np.array_equal(a["stills"].images[0], b["stills"].images[0]) and b["stills"].frames == [0]
    assert got["settings"]["shared"]["points"] == [(1.0, 2.0), (30.0, 40.0)]
    assert got["extra"] == before["extra"]


@pytest.mark.parametrize("own", [{"cal_frame": 99}, {"detections": [np.zeros((1, 4))] * 5}, {"zone": (5, 5, 1, 1)},
                                 {"detections": [np.zeros((1, 9))]}, {"edits": []}, {"marked": []}, {"marked": {"size": "yes"}}, {"found": {"of": "1", "list": [{}]}},
                                 {"suggested": {"fps": 60.0, "spots": [(9, 1.0, 1.0, 1.0)]}}])
def test_a_project_the_page_could_not_show_is_refused(own):
    with pytest.raises(project.ProjectError, match="damaged"):
        project.load(project.save(state(**own), "2026-12-25T10:00", "2.1"))


def test_a_video_path_never_blocks_or_enters_a_project():
    """A page that is open while the app updates holds videos of the old class. Their path once got into the file."""
    Old = dataclasses.make_dataclass("Video", [f.name for f in dataclasses.fields(vid.Video)])
    new = state()["own"]["Launch Analyzer"]["video"]
    raw = project.save(state(video=Old(**vars(new))), "2026-12-25T10:00", "2.1")
    assert b"someone" not in zipfile.ZipFile(io.BytesIO(raw)).read("project.json")
    assert project.load(raw)["state"]["own"]["Launch Analyzer"]["video"].path == ""
    doc = json.loads(zipfile.ZipFile(io.BytesIO(raw)).read("project.json"))
    text = json.dumps(doc).replace('["path", ""]', '["path", "/tmp/other.mov"]')
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("project.json", text)
        z.writestr("arrays.npz", zipfile.ZipFile(io.BytesIO(raw)).read("arrays.npz"))
    assert "/tmp/other.mov" in text
    assert project.load(out.getvalue())["state"]["own"]["Launch Analyzer"]["video"].path == ""


def test_other_files_are_refused():
    def zipped(doc):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("project.json", json.dumps(doc))
        return out.getvalue()

    raw = project.save(state(), "2026-12-25T10:00", "2.1")
    for bad, words in ((b"", "not a Pollen"), (b"hello", "not a Pollen"), (raw[:500], "not a Pollen"), (zipped({"a": 1}), "not a Pollen"),
                       (zipped({"app": "Pollen LaunchLab", "format": 99}), "newer version")):
        with pytest.raises(project.ProjectError, match=words):
            project.load(bad)


def report_data(n, drop=True):
    rng, shots = np.random.default_rng(n), []
    for i in range(1, n + 1):
        label = tr.NEEDS_REVIEW if i % 11 == 0 else tr.LOW if i % 5 == 0 else tr.GOOD
        x = np.linspace(0, 8, 30)
        seen = label != tr.NEEDS_REVIEW
        shots.append({"shot": i, "label": label, "included": "Yes" if seen else "No", "angle": rng.normal(20, 3) if seen else None,
                      "speed": rng.normal(40, 4) if seen else None, "angle_err": 0.5, "speed_err": 0.9, "points": 30, "error": 0.05 if seen else None, "frame": i * 40,
                      "notes": "" if label == tr.GOOD else "The ball was seen in only a few frames; Check that this is a real shot",
                      "curve": np.column_stack([x, x * 0.4 - x ** 2 * 0.05]), "path": np.column_stack([x, x * 0.4])})
    used = [s for s in shots if s["included"] == "Yes"]
    ang, spd = (np.array([s[k] for s in used]) for k in ("angle", "speed"))
    sd = lambda v: v.std(ddof=1) if len(v) > 1 else float("nan")
    t = np.linspace(0, 0.5, 20)
    return {"date": "December 25, 2026", "line": "December 25, 2026  ·  Video: 测试 <clip> & co 🎾.mov",
            "launch": {"shots": shots, "n_used": len(used), "count": n, "angle": (ang.mean(), sd(ang)), "speed": (spd.mean(), sd(spd)),
                       "notes": ["You launched 30 balls."], "rule": "Low Confidence shots are included.", "curve_note": "Lines: fit."},
            "setup": [("Method", "Side View"), ("Scale", "6.00 pixels per inch"), ("Ball Size, Measured", "2.84 in")],
            "drop": {"g": 32.3, "off": 0.004, "name": "drop.mov", "words": "", "t": t, "fall": 16 * t ** 2, "model": 16 * t ** 2} if drop else None}


@pytest.mark.parametrize("n", [1, 2, 25, 120])
def test_report_is_letter_size_with_page_numbers(n):
    raw = report.build(report_data(n, drop=n != 2))
    pages = raw.count(b"/Type /Page\n")
    assert raw.startswith(b"%PDF") and 1 <= pages <= 3 + n // 20
    assert raw.count(f"/MediaBox [ 0 0 {letter[0]:.0f} {letter[1]:.0f} ]".encode()) == pages


@pytest.mark.parametrize("n,labels", [(5, [1, 2, 3, 4, 5]), (25, list(range(1, 26))), (60, list(range(5, 61, 5))), (93, list(range(5, 94, 5)))])
def test_report_charts_label_evenly_spaced_shots(n, labels):
    from reportlab.pdfgen.canvas import Canvas
    drawn = []

    class Spy(Canvas):
        def drawCentredString(self, x, y, text, *args, **kw):
            drawn.append((x, y, text))

    numbers = list(range(1, n + 1))
    chart = report.shot_chart(numbers, np.linspace(20, 30, n), [False] * n, "°", "Launch Angle", "degrees", 144)
    chart.canv = Spy(io.BytesIO())
    chart.draw()
    shown = [(x, t) for x, y, t in drawn if y == 20]
    assert [int(t) for _, t in shown] == labels
    assert np.allclose(np.diff([x for x, _ in shown], 2), 0) and "Shot Number" in [t for _, _, t in drawn]
