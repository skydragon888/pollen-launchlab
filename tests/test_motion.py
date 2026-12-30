"""Light flicker, glare and reflections must not count as shots, and real shots must stay."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import synth
import tracker as tr
import verify
import video as vid


def sort(tmp_path, scene, **kw):
    v = vid.open_video(synth.write(tmp_path / "c.mov", scene))
    t, g = vid.frame_times(v, scene.capture_fps).t, tr.Geometry(scene.ppi)
    tracks = tr.link_tracks(tr.detect_video(v.path, *verify.HSV, 5), t, g, bounds=(0, 0, *scene.size))
    return tr.sort_tracks(tracks, t, g, **kw), (tracks, t, g)


def scene_of(*lights, balls=(), fps=60, seconds=1.0):
    return synth.Scene(list(balls), fps, seconds, launcher=False, decoy=False, effects=lights)


@pytest.mark.parametrize("fps", [30, 60, 240])
def test_flicker_is_ignored(tmp_path, fps):
    for seed in range(2):
        (shots, _), _ = sort(tmp_path, scene_of(synth.Light("flicker", seed=seed), fps=fps, seconds=0.5 if fps == 240 else 1.0))
        assert shots == []


@pytest.mark.parametrize("kind", ["switch", "blink"])
def test_light_that_switches_or_blinks_is_ignored(tmp_path, kind):
    (shots, _), _ = sort(tmp_path, scene_of(synth.Light(kind)))
    assert shots == []


@pytest.mark.parametrize("kind,why", [("slide", "Gravity"), ("dance", "jumps|smooth")])
def test_a_moving_reflection_is_rejected_and_can_be_added_back(tmp_path, kind, why):
    (shots, rejected), (tracks, t, g) = sort(tmp_path, scene_of(synth.Light(kind)))
    found = [r for r in rejected if r.kind == tr.NOT_A_BALL]
    assert shots == [] and len(found) == 1
    assert any(w in found[0].reason for w in why.split("|"))
    back, left = tr.sort_tracks(tracks, t, g, added=[found[0].key])
    assert len(back) == 1 and back[0].added and back[0].was.kind == tr.NOT_A_BALL
    assert len(left) == len(rejected) - 1


@pytest.mark.parametrize("frames", [3, 5, 8])
def test_short_real_shots_stay_among_lights(tmp_path, frames):
    ball = synth.Ball(0.3, 45, 15, 3.0, 3.0, k=synth.WIFFLE_K, life=(frames - 0.5) / 60)
    lights = [synth.Light("flicker"), synth.Light("slide", x=5, y=7)]
    (shots, rejected), (_, t, g) = sort(tmp_path, scene_of(*lights, balls=[ball]))
    assert len(shots) == 1 and np.isclose(t[shots[0].track.frames[0]], 0.3, atol=0.02)
    assert [r.kind for r in rejected].count(tr.NOT_A_BALL) == 1


def test_a_ball_that_passes_when_the_light_jumps_is_kept(tmp_path):
    ball = synth.Ball(0.29, 40, 20, 2.0, 3.0, k=synth.WIFFLE_K)
    (shots, _), _ = sort(tmp_path, scene_of(synth.Light("switch"), balls=[ball]))
    assert len(shots) == 1 and shots[0].grade().level != tr.NEEDS_REVIEW


def test_too_few_points_need_review_but_are_never_rejected():
    """Four points on a straight line at 240 fps cannot show whether gravity acts."""
    t, g = np.arange(20) / 240, tr.Geometry(6.0)
    found = [np.empty((0, tr.COLUMNS))] * 5 + [
        np.array([[300 + 20 * i, 300, 220, 16.8, 16.8, 0, 0.98, 1.0, 16.8, 100]]) for i in range(4)] + [np.empty((0, tr.COLUMNS))] * 11
    shots, rejected = tr.sort_tracks(tr.link_tracks(found, t, g), t, g)
    assert len(shots) == 1 and not rejected and shots[0].grade().level == tr.NEEDS_REVIEW


@pytest.mark.parametrize("scale", [0.85, 1.15])
def test_small_calibration_errors_and_drag_are_allowed(tmp_path, scale):
    balls = [synth.Ball(0.1, 60, 10, k=2 * synth.WIFFLE_K), synth.Ball(0.2, 25, 60, 9.0, 2.0)]
    scene = scene_of(balls=balls)
    v = vid.open_video(synth.write(tmp_path / "c.mov", scene))
    t, g = vid.frame_times(v, 60).t, tr.Geometry(scene.ppi * scale)
    shots, rejected = tr.sort_tracks(tr.link_tracks(tr.detect_video(v.path, *verify.HSV, 5), t, g), t, g)
    assert len(shots) == 2 and not any(r.kind == tr.NOT_A_BALL for r in rejected)


def test_detections_from_older_projects_still_work():
    old = [np.array([[100 + 9 * i, 200, 220, 16.8, 16.8, 0, 0.98, 1.0, 16.8]]) for i in range(6)]
    assert tr.link_tracks(old, np.arange(6) / 60, tr.Geometry(6.0))


@pytest.mark.parametrize("assumed", [60, 240])
def test_a_wrong_frame_rate_does_not_reject_every_shot(tmp_path, assumed):
    filmed = 300 - assumed
    balls = [synth.Ball(0.1 + 0.5 * i, 40, 25 + 5 * i, k=synth.WIFFLE_K) for i in range(3)]
    v = vid.open_video(synth.write(tmp_path / "c.mov", synth.Scene(balls, filmed, 1.8)))
    t, g = np.arange(v.frames) / assumed, tr.Geometry(6.0)
    shots, rejected = tr.sort_tracks(tr.link_tracks(tr.detect_video(v.path, *verify.HSV, 5), t, g), t, g, min_speed=1)
    assert len(shots) == 3 and not any(r.kind == tr.NOT_A_BALL for r in rejected)
    assert all("frame rate" in s.unsure for s in shots)


def test_a_real_shot_joined_to_a_reflection_is_kept():
    t, g = np.arange(40) / 60, tr.Geometry(6.0)
    def blob(x, y):
        return np.array([x, y, 220, 16.8, 16.8, 0, 0.98, 1.0, 16.8, 100])
    ball, light = tr.Track(), tr.Track()
    for i in range(6):
        x, y = g.to_px([1 + 0.6 * i, 3 + 0.2 * i - tr.G / 2 * t[i] ** 2])
        ball.add(i, blob(x + 200, y + 700), 16.8)
    for i in range(12):
        light.add(9 + i, blob(600 + 12 * i, 300), 16.8)
    whole = tr.Track(list(ball.frames), list(ball.blobs), ball.ball)
    whole.join(light)
    shots, rejected = tr.sort_tracks([whole], t, g)
    assert [s.key for s in shots] == [ball.key] and shots[0].grade().level != tr.NEEDS_REVIEW
    assert [r.kind for r in rejected] == [tr.NOT_A_BALL]
