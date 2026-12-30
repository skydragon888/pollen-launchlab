"""Makes the files of "Try an Example": a drawn video and its finished project. Run this only to change the example.

Nothing here comes from a real video. The scene, the reference object and the six launches are all computed.
"""
from __future__ import annotations

import datetime
import subprocess
from pathlib import Path

import cv2
import numpy as np

import project
import suggest
import synth
import tracker as tr
import video as vid

FOLDER = Path(__file__).resolve().parent / "example"
NAME, FPS, SIZE, PPI = "Example (drawn by computer).mp4", 120, (1280, 720), 6.0
REFERENCE_UNTIL = 2.2  # seconds that the reference object is in view
FLOOR, RELEASE, THROWN = 0.45, (1.9, 3.0), (0.7, 9.0)
LAUNCHES = [(21.6, 57.2), (22.4, 58.1), (21.9, 56.6), (22.7, 57.5), (22.0, 58.6), (22.2, 57.0)]  # ft/s, degrees


def balls():
    k = synth.WIFFLE_K
    out = [synth.Ball(2.8 + 1.25 * i, v, a, *RELEASE, 1, k, floor=FLOOR, life=1.35) for i, (v, a) in enumerate(LAUNCHES)]
    # One ball is tossed back from the right. It is not a launch, so the app should reject it.
    return out, synth.Ball(2.8 + 1.25 * len(LAUNCHES) + 0.2, 11, 50, 16.6, 1.6, -1, k, floor=FLOOR, life=1.1)


def background(scene, rng):
    w, h = SIZE
    floor = int(scene.to_px((0, FLOOR - 0.12))[1])
    back = np.zeros((h, w, 3), np.uint8)
    back[:floor] = np.linspace((150, 146, 138), (172, 168, 160), floor)[:, None]
    back[floor:] = (92, 98, 108)
    for x in range(0, w, 160):  # panels and shelves on the wall, so that a moved camera would show
        cv2.line(back, (x, 0), (x, floor), (138, 134, 127), 2)
    for x, y, a, b, shade in ((980, 90, 170, 110, 120), (690, 60, 110, 80, 186), (1090, 330, 120, 60, 128), (430, 110, 90, 130, 126)):
        cv2.rectangle(back, (x, y), (x + a, y + b), (shade, shade - 4, shade - 10), -1)
        cv2.rectangle(back, (x, y), (x + a, y + b), (90, 88, 84), 2)
    return np.clip(back + rng.normal(0, 1.2, (*back.shape[:2], 1)), 0, 255).astype(np.uint8)


def reference(scene):
    """The two ends of a yardstick, held where the balls fly."""
    return scene.to_px((6.0, 4.0)), scene.to_px((9.0, 4.0))


def draw_reference(img, scene):
    (x0, y), (x1, _) = (np.round(p).astype(int) for p in reference(scene))
    cv2.rectangle(img, (x0, y - 9), (x1, y + 9), (235, 238, 240), -1)
    cv2.rectangle(img, (x0, y - 9), (x1, y + 9), (60, 60, 60), 1)
    for i in range(37):
        x = round(x0 + (x1 - x0) * i / 36)
        cv2.line(img, (x, y - 9), (x, y - (0 if i % 12 == 0 else 4)), (60, 60, 60), 1)


def draw_launcher(img, scene):
    x, y = np.round(scene.to_px(RELEASE)).astype(int)
    floor = int(scene.to_px((0, FLOOR - 0.12))[1])
    cv2.rectangle(img, (x - 88, y + 26), (x + 14, floor - 18), (74, 62, 52), -1)
    cv2.rectangle(img, (x - 100, floor - 34), (x + 34, floor - 10), (54, 46, 40), -1)
    for wheel in (x - 76, x - 33, x + 10):
        cv2.circle(img, (wheel, floor - 11), 13, (34, 34, 36), -1, cv2.LINE_AA)
    barrel = np.array([[-62, 52], [-34, 72], [20, -8], [-10, -28]]) + [x, y]
    cv2.fillPoly(img, [barrel.astype(np.int32)], (66, 60, 150), cv2.LINE_AA)


def frames(scene, tossed):
    back = background(scene, np.random.default_rng(3))
    for t in scene.frame_times():
        img = back.copy()
        if t < REFERENCE_UNTIL:
            draw_reference(img, scene)
        for ball in (*scene.balls, tossed):
            if ball.visible(t):
                n = 1 + int(np.ceil(np.hypot(*ball.state(t)[2:]) * scene.exposure * 12 * PPI))
                shutter = t + (np.arange(n) - (n - 1) / 2) / n * scene.exposure
                synth._draw_ball(img, [scene.to_px(ball.state(s)[:2]) for s in shutter], 1.4 * PPI, 7 * t)
        draw_launcher(img, scene)
        yield img


def write_video(path, scene, tossed):
    encode = subprocess.Popen([vid.FFMPEG, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{SIZE[0]}x{SIZE[1]}", "-r", str(FPS),
                               "-i", "-", "-c:v", "libx264", "-crf", "21", "-preset", "slow", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                               str(path)], stdin=subprocess.PIPE)
    for img in frames(scene, tossed):
        encode.stdin.write(img.tobytes())
    encode.stdin.close()
    if encode.wait():
        raise RuntimeError("FFmpeg could not write the example video")


def write_project(path, scene, film):
    """The same steps that a person would take in the app."""
    video, mark = vid.open_video(str(film)), vid.fingerprint(film)
    color = {"h": (16, 36), "s": (90, 255), "v": (90, 255), "kernel": 9, "size": (0.6, 1.6)}
    lower, upper = zip(color["h"], color["s"], color["v"])
    key, stills = (mark, lower, upper, color["kernel"], None), vid.Stills(video.frames)
    found = tr.detect_video(video.path, *key[1:], None, stills)
    search = suggest.plan(video, FPS)
    for _ in suggest.run(video, search, FPS):
        pass
    zone = tuple(int(v) for v in (*scene.to_px((THROWN[0], 5.2)), *scene.to_px((4.6, 1.2))))
    points = [tuple(float(v) for v in p) for p in reference(scene)]
    clear = vid.read_frames(video, 60)[0]
    state = {
        "now": "Launch Analyzer", "separate": {}, "previews": {},
        "extra": {"use_zone": True, "n_launched": len(LAUNCHES), "model": "early", "include_low": True, "window": 0.15, "min_travel": 12.0, "min_speed": 8.0},
        "settings": {"shared": {**color, "fps_choice": FPS, "method": "Side View", "cal_tool": "Set Distance", "inches": 36.0, "points": points,
                                "vertical": [], "corners": [], "cal_ref": vid.small_gray(clear), "cal_size": SIZE, "ruler_ok": True}},
        "own": {"Launch Analyzer": {
            "video": video, "video_name": NAME, "file_id": mark, "mark": mark, "detections": found, "detect_key": key, "stills": stills,
            "cal_frame": 61, "zone_frame": 400, "timing": "auto", "zone": zone, "color_ok": True, "analyzed": True, "pick": 1, "edits": {}, "split": frozenset(), "added": [], "excluded": [],
            "suggested": {"fps": FPS, "spots": search.best()}}}}
    if state["own"]["Launch Analyzer"]["suggested"]["spots"]:
        state["own"]["Launch Analyzer"]["color_frame"] = search.best()[0][0] + 1
    path.write_bytes(project.save(state, datetime.datetime.now().isoformat(timespec="minutes"), "2.10"))


def main():
    FOLDER.mkdir(exist_ok=True)
    launched, tossed = balls()
    scene = synth.Scene(launched, FPS, tossed.t0 + 1.2, PPI, SIZE, exposure=1 / 1000)
    film = FOLDER / "example.mp4"
    write_video(film, scene, tossed)
    write_project(FOLDER / "example.launchlab", scene, film)
    for f in sorted(FOLDER.iterdir()):
        print(f.name, f"{f.stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
