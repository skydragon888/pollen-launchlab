"""Fast tracking must find the same as looking at every pixel of every frame, and must be easy to stop."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import synth
import tracker as tr
import verify
import video as vid

BALL = synth.Ball(0.1, 40, 25, k=synth.WIFFLE_K)


def made(tmp_path, scene, codec="h264"):
    return vid.open_video(synth.write(tmp_path / "s.mov", scene, codec=codec), str(tmp_path))


def found(v, scene):
    t = vid.frame_times(v, scene.capture_fps).t
    g = tr.Geometry(scene.ppi)
    return tr.find_shots(tr.link_tracks(tr.detect_video(v, *verify.HSV, 5), t, g, bounds=(0, 0, *scene.size)), t, g)


@pytest.mark.parametrize("codec", ["h264", "hevc"])
def test_fast_frames_are_the_same_as_opencvs(tmp_path, codec):
    v = made(tmp_path, synth.Scene([BALL], 60, 0.6), codec)
    fast = vid.Frames(v)
    n = 0
    for a, b in zip(fast, vid.iter_frames(v.path), strict=True):
        assert np.abs(fast.true(a).astype(int) - b).mean() < 3
        n += 1
    assert fast.fast and n == v.frames


def test_without_ffmpeg_opencv_reads_the_video(tmp_path, monkeypatch):
    scene = synth.Scene([BALL], 60, 0.8)
    v = made(tmp_path, scene)
    monkeypatch.setattr(vid, "FFMPEG", str(tmp_path / "missing"))
    assert len(found(v, scene)) == 1 and not vid.Frames(v).fast


def test_yellow_things_that_stay_still_are_ignored_and_a_ball_in_front_of_them_is_followed(tmp_path):
    plain, boards = synth.Scene([BALL], 60, 1.0), synth.Scene([BALL], 60, 1.0, boards=((6, 3, 9, 7), (12, 0.5, 13, 9)))
    alone, = found(made(tmp_path, plain), plain)
    shot, = found(made(tmp_path, boards), boards)
    assert not shot.joins and len(shot.frames) >= 0.6 * len(alone.frames)
    assert shot.early.speed == pytest.approx(alone.early.speed, rel=0.02) and shot.early.angle == pytest.approx(alone.early.angle, abs=0.7)


@pytest.mark.parametrize("fps", [30, 240])
def test_small_and_blurry_balls_are_still_found(tmp_path, fps):
    scene = synth.Scene([synth.Ball(0.1, 45, 20, k=synth.WIFFLE_K), synth.Ball(0.9, 30, 50, k=synth.WIFFLE_K)], fps, 1.9, ppi=4.0, exposure=1 / 240)
    shots = found(made(tmp_path, scene), scene)
    assert len(shots) == 2 and [s.early.speed for s in shots] == pytest.approx([45, 30], rel=0.06)


def test_cancel_stops_at_once_and_leaves_nothing_running(tmp_path, monkeypatch):
    v = made(tmp_path, synth.Scene([BALL], 60, 6.0))
    vid.Frames(v)  # the plan is ready
    clock = iter(range(10 ** 6))
    monkeypatch.setattr(tr.time, "monotonic", lambda: next(clock))
    procs, real = [], vid.subprocess.Popen
    monkeypatch.setattr(vid.subprocess, "Popen", lambda *a, **k: procs.append(real(*a, **k)) or procs[-1])

    class Stop(Exception):
        pass

    def stop(n):
        raise Stop

    with pytest.raises(Stop):
        tr.detect_video(v, *verify.HSV, 5, progress=stop)
    assert procs and all(p.poll() is not None for p in procs)


def test_a_short_gap_on_one_path_is_a_clear_join():
    t = np.arange(40) / 60
    at = np.column_stack([1 + 30 * t, 3 + 15 * t - tr.G / 2 * t * t])
    g = tr.Geometry(6.0)
    px = g.to_px(at)

    def piece(a, b, shift=0.0):
        k = tr.Track()
        for f in range(a, b):
            blob = np.zeros(tr.COLUMNS)
            blob[[tr.X, tr.Y, tr.MINOR, tr.MAJOR, tr.DIAM, tr.SOLIDITY, tr.FILL, tr.CHANGE]] = *px[f] + [0, shift], 16.8, 16.8, 16.8, 1, 1, np.nan
            blob[tr.AREA] = np.pi * 8.4 ** 2
            k.add(f, blob, 16.8)
        return k

    for shift, clear in ((0, True), (-40, False)):
        whole = piece(0, 15)
        whole.join(piece(20, 40, shift), mark=True)
        shot, = tr.find_shots([whole], t, g)
        assert shot.joins and bool(shot.unsure_joins) != clear


def test_small_pictures_are_cut_out_in_the_background(tmp_path):
    v = made(tmp_path, synth.Scene([BALL], 60, 1.0))
    made_ = {}
    work = vid.Pictures(v, {5: [("a", (0, 0, 320, 180))], 40: [("b", (100, 100, 420, 280))]}, (240, 135), made_)
    work.start()
    work.join(30)
    frames = dict(vid.frames_at(v, [5, 40]))
    assert np.abs(made_["a"].mean() - frames[5][:180, :320].mean()) < 2 and np.abs(made_["b"].mean() - frames[40][100:280, 100:420].mean()) < 2
