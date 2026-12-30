"""Full-pipeline accuracy check on synthetic videos.

Run all cases with `python verify.py`, or some with e.g. `python verify.py angled bounce`.
Add -v for the numbers of every shot.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np

import synth
import tracker as tr
import video as vid

HSV = ((18, 90, 90), (40, 255, 255))
LAUNCHES = [(45, 20, 1), (60, 10, 1), (30, 40, 1), (50, -5, -1)]
K = synth.WIFFLE_K


def launch_scene(fps, k, **kw):
    """Four shots, one after another."""
    balls = [synth.Ball(0.1 + 0.9 * i, s, a, 1.0 if d > 0 else 16.5, 4.0 if a < 0 else 2.5, d, k)
             for i, (s, a, d) in enumerate(LAUNCHES)]
    return synth.Scene(balls, fps, 3.7, **kw)


def volley_scene(fps, k):
    """Three balls in the air together, on crossing paths."""
    return synth.Scene([synth.Ball(0.10, 42, 25, 1.0, 2.0, 1, k), synth.Ball(0.18, 48, 15, 16.5, 3.0, -1, k),
                        synth.Ball(0.30, 38, 35, 1.0, 2.0, 1, k)], fps, 1.2)


def angled_scene(fps):
    """Four shots filmed from 30° to the side and 5° above, with perspective."""
    scene = launch_scene(fps, K, yaw=30.0, pitch=5.0)
    return scene


def lob_scene(fps):
    """Two high lobs that leave the top of the picture for over half a second."""
    return synth.Scene([synth.Ball(0.1, 32, 70, 1.5, 2.5, 1, K, life=2.2),
                        synth.Ball(1.0, 33, 68, 1.5, 2.5, 1, K, life=2.2)], fps, 3.2)


def bounce_scene(fps):
    """Two shots into the floor that bounce up again."""
    return synth.Scene([synth.Ball(0.1, 25, -15, 1.0, 3.5, 1, K), synth.Ball(1.8, 28, 5, 1.0, 2.0, 1, K)], fps, 3.3)


def hidden_scene(fps):
    """Two shots that pass behind a post."""
    return synth.Scene([synth.Ball(0.1, 30, 30, 1.0, 2.5, 1, K), synth.Ball(1.2, 40, 15, 1.0, 2.5, 1, K)], fps, 2.3,
                       posts=((7, 0, 10, 10),))


def light_scene(fps):
    """Four shots among flicker, a flashing and a gliding reflection."""
    lights = synth.Light("flicker"), synth.Light("blink", 8, 8.5), synth.Light("slide", 4, 6.5, 15, 1.4, 0.5)
    return launch_scene(fps, K, effects=lights)


CASES = {}
for _fps in (30, 60, 240):
    for _k, _name in ((0.0, "no drag"), (K, "drag")):
        CASES[f"{_fps} fps, {_name}"] = (launch_scene, (_fps, _k), {}, {})
for _fps in (60, 240):
    CASES[f"{_fps} fps, 3 balls in the air"] = (volley_scene, (_fps, K), {}, {})
CASES["60 fps, frames missing (VFR)"] = (launch_scene, (60, K), {}, {"vf": "select='not(eq(mod(n,9),4))'"})
CASES["60 fps, camera tilted 6°"] = (launch_scene, (60, K), {"tilt": 6.0}, {})
CASES["60 fps, heavy blur (1/120 s)"] = (launch_scene, (60, K), {"exposure": 1 / 120}, {})
CASES["240 fps played at 30, HEVC"] = (launch_scene, (240, K), {}, {"playback_fps": 30, "codec": "hevc"})
for _fps in (60, 240):
    CASES[f"{_fps} fps, angled view (30°)"] = (angled_scene, (_fps,), {}, {})
    CASES[f"{_fps} fps, leaves and re-enters"] = (lob_scene, (_fps,), {}, {})
    CASES[f"{_fps} fps, floor bounce"] = (bounce_scene, (_fps,), {}, {})
    CASES[f"{_fps} fps, flicker and glare"] = (light_scene, (_fps,), {}, {})
    CASES[f"{_fps} fps, hidden behind a post"] = (hidden_scene, (_fps,), {}, {})
for _fps in (30, 60, 240):
    CASES[f"drop test, {_fps} fps"] = ("drop", (_fps,), {}, {})


def calibrate(scene):
    """What the user's clicks would give: a 36 in reference object and a plumb line, or the
    corners of a 72 x 48 in rectangle clicked to the nearest pixel."""
    if scene.yaw or scene.pitch:
        corners = [np.round(scene.to_px(p)) for p in ((5, 6), (11, 6), (11, 2), (5, 2))]
        return tr.geometry_from_rectangle(corners, 72, 48)
    a, b = scene.to_px((5, 3)), scene.to_px((8, 3))
    return tr.Geometry(float(np.hypot(*(b - a)) / 36), tr.tilt_from_points(scene.to_px((5, 1)), scene.to_px((5, 5))))


def run_case(name):
    make, args, scene_kw, write_kw = CASES[name]
    if make == "drop":
        ball = synth.Ball(0.4, 0, 0, 8, 5.6, 1, K, waits=True)
        scene = synth.Scene([ball], args[0], 1.2, launcher=False)
    else:
        scene = make(*args, **scene_kw)
    with tempfile.TemporaryDirectory() as folder:
        v = vid.open_video(synth.write(Path(folder) / "clip.mov", scene, **write_kw))
        t = vid.frame_times(v, scene.capture_fps).t
        geom = calibrate(scene)
        tracks = tr.link_tracks(tr.detect_video(v.path, *HSV, 5), t, geom, bounds=(0, 0, *scene.size))
    if make == "drop":
        d = tr.drop_test(tracks, t, geom)
        return name, "drop", d and d.g, None
    shots = tr.find_shots(tracks, t, geom)
    rows = []
    for ball in scene.balls:
        # Match on the position at the shot's first clear point.
        def miss(s):
            return np.hypot(*(scene.to_px(ball.state(t[s.frames[0]])[:2]) - s.px[0]))
        near = [s for s in shots if t[s.frames[0]] >= ball.t0 and miss(s) < 12]
        if not near:
            rows.append((ball.speed, ball.angle, None))
            continue
        s = near[0]
        _, _, vx, vy = ball.state(t[s.frames[0]])
        speed, angle = np.hypot(vx, vy), np.degrees(np.arctan2(vy, abs(vx)))
        rows.append((ball.speed, ball.angle, dict(
            n=len(s.t), speed=speed, early=(s.early.speed / speed - 1, s.early.angle - angle),
            drag=(s.drag.speed / speed - 1, s.drag.angle - angle) if s.drag else None, warn=s.warnings)))
    return name, len(shots) - len(scene.balls), rows, tr.measured_diameter(shots, geom)


def run(names=None):
    # One picture-processing thread per worker, leaving two processor cores free.
    workers = max(2, min(8, (os.cpu_count() or 4) - 2))
    with ProcessPoolExecutor(workers, initializer=cv2.setNumThreads, initargs=(1,)) as pool:
        yield from pool.map(run_case, names or CASES)


def main():
    sys.stdout.reconfigure(line_buffering=True)
    began, bad = time.time(), 0
    detail = "-v" in sys.argv
    words = [a for a in sys.argv[1:] if a != "-v"]
    names = [n for n in CASES if not words or any(w in n for w in words)]
    print(f"{'':32}{'':12}{'early-window fit':^22}{'drag-model fit':^22}")
    print(f"{'Worst error in each case':32}{'shot count':12}{'speed':>10}{'angle':>10}  {'speed':>10}{'angle':>10}   ball size")
    for name, extra, rows, size in run(names):
        if extra == "drop":
            ok = rows is not None and abs(rows / 32.174 - 1) < 0.05
            bad += not ok
            print(f"{name:32}acceleration {rows or float('nan'):.1f} ft/s² (true 32.2){'' if ok else '   <-- PROBLEM'}")
            continue
        got = [r[2] for r in rows if r[2]]
        def worst(m):
            v = np.array([g[m] for g in got if g[m]])
            return (np.abs(v[:, 0]).max() * 100, np.abs(v[:, 1]).max()) if len(v) else (np.nan, np.nan)
        e, d = worst("early"), worst("drag")
        ok = len(got) == len(rows) and extra == 0 and max(e[0], d[0]) < 3 and max(e[1], d[1]) < 1.5
        bad += not ok
        print(f"{name:32}{f'{len(rows) + extra} of {len(rows)}':12}{e[0]:9.1f}%{e[1]:9.2f}°  {d[0]:9.1f}%"
              f"{d[1]:9.2f}°   {f'{size[0]:.2f} in' if size[1] else 'no sharp frames'}{'' if ok else '   <-- PROBLEM'}")
        if detail or not ok:
            for r in rows:
                print("    ", r)
    print(f"\n{len(names) - bad} of {len(names)} cases passed in {time.time() - began:.0f} s "
          "(limits: 3% speed, 1.5° angle, 5% acceleration)")
    return bad


if __name__ == "__main__":
    sys.exit(bool(main()))
