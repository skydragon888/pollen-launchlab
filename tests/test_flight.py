"""Where a flight starts and ends: every clear midair point is in it, and nothing before the release or after a bounce."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import tracker as tr

FPS, PPI = 60, 10.0
GEOM = tr.Geometry(PPI)


def ball(n=50, speed=22.0, angle=62.0, k=0.01, first=10):
    """A track of a ball with drag, seen from the side, 28 pixels wide."""
    s = np.arange(n) / FPS
    v = speed * np.array([np.cos(np.radians(angle)), np.sin(np.radians(angle))])
    xy = tr.drag_path([0, 0, *v, k], s)
    track = tr.Track()
    for i, (x, y) in enumerate(xy):
        b = np.full(tr.COLUMNS, np.nan)
        b[[tr.X, tr.Y]] = 200 + x * 12 * PPI, 700 - y * 12 * PPI
        b[[tr.MINOR, tr.MAJOR, tr.AREA, tr.EDGE, tr.SOLIDITY, tr.FILL]] = 28, 30, np.pi / 4 * 28 * 30, 0, 1, 1
        track.add(first + i, b, 28)
    return track


def resize(track, which, by):
    for i in which:
        track.blobs[i][[tr.MINOR, tr.MAJOR]] *= by
        track.blobs[i][tr.AREA] *= by ** 2


def fit(track, **kw):
    return tr.fit_track(track, np.arange(300) / FPS, GEOM, **kw)


def test_a_ball_that_looks_smaller_at_the_top_stays_in_flight():
    track = ball()
    resize(track, range(18, 34), 0.8)  # slower, so less smeared
    shot = fit(track)
    assert shot.frames.tolist() == track.frames and not shot.why


def test_a_smeared_first_point_does_not_start_the_flight_late():
    track = ball()
    resize(track, range(3), 1.35)
    assert fit(track).frames[0] == track.frames[0]


def test_a_ball_with_a_shifted_center_is_not_measured():
    track = ball()
    resize(track, [0, 25], 0.7)
    track.blobs[0][tr.Y] -= 9   # half hidden by the launcher
    track.blobs[25][tr.X] += 9  # partly behind something
    shot = fit(track)
    assert track.frames[0] not in shot.frames and track.frames[25] not in shot.frames
    assert shot.in_flight(track.frames[25]) and shot.reason(track.frames[25]) == tr.SHIFTED


@pytest.mark.parametrize("wrong", [[25], [25, 26]])
def test_bad_points_do_not_end_a_flight(wrong):
    track = ball()
    for i in wrong:
        track.blobs[i][[tr.X, tr.Y]] += 40
    assert fit(track).frames[-1] == track.frames[-1]


def test_a_short_gap_does_not_end_a_flight():
    track = ball()
    del track.frames[20:24], track.blobs[20:24]
    assert fit(track).frames[-1] == track.frames[-1]


def test_a_bounce_ends_a_flight():
    track, after = ball(30), ball(20, speed=12, angle=50)
    shift = track.blobs[-1][:2] - after.blobs[0][:2]
    for i, b in enumerate(after.blobs[1:]):
        b[:2] = b[:2] + shift
        track.add(track.frames[-1] + 1, b, 28)
    shot = fit(track)
    assert abs(shot.frames[-1] - 39) <= 1
    assert shot.reason(track.frames[-1]) == tr.AFTER and not shot.in_flight(track.frames[-1])


def test_a_ball_held_before_the_launch_is_outside():
    track = ball()
    for i in range(1, 21):
        b = track.blobs[0].copy() if i == 1 else first.copy()
        first = b
        track.frames.insert(0, 10 - i + 0)
        track.blobs.insert(0, b)
    track.frames = [f + 20 for f in track.frames]
    shot = fit(track)
    assert shot.frames[0] in (29, 30) and shot.reason(track.frames[0]) == tr.BEFORE


def test_a_ball_that_falls_faster_than_it_was_launched_is_measured_from_the_launch():
    track = ball(80, speed=9, angle=30, k=0.0)
    assert fit(track).frames[0] == track.frames[0]


def test_the_user_can_set_the_first_and_last_point():
    track = ball()
    shot = fit(track, release_frame=15, last_frame=40)
    assert (shot.frames[0], shot.frames[-1]) == (15, 40)
    assert shot.reason(12) == tr.BY_HAND["release"] and shot.reason(45) == tr.BY_HAND["last"]
    t = np.arange(300) / FPS
    (kept,), _ = tr.sort_tracks([track], t, GEOM, edits={track.key: {"release": 15, "last": 40, "deleted": {20}}})
    assert (kept.frames[0], kept.frames[-1]) == (15, 40) and 20 not in kept.frames
    (plain,), _ = tr.sort_tracks([track], t, GEOM, edits={})
    assert plain.frames[-1] == track.frames[-1]


def test_recovered_points_never_reject_a_shot():
    """With few points of normal size, how a ball moves is not a reason to reject it. Points of an odd size do not change that."""
    track = ball(6)
    for i, b in enumerate(track.blobs):  # flies away from the camera, so gravity does not show
        b[tr.X], b[tr.Y] = 200 + 4 * i, 700 - 45 * i
    resize(track, [0, 1], 1.4)
    shots, rejected = tr.sort_tracks([track], np.arange(300) / FPS, GEOM)
    assert len(shots) == 1 and not rejected
