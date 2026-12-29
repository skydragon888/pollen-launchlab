"""One ball must count as one shot, even if it is lost for a moment, and its launch must be measured the same."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import synth
import tracker as tr
import verify
import video as vid


def found(folder, ball, fps=60, seconds=0.9):
    scene = synth.Scene([ball], fps, seconds, launcher=False, decoy=False)
    v = vid.open_video(synth.write(folder / "c.mov", scene))
    return tr.detect_video(v.path, *verify.HSV, 5), vid.frame_times(v, fps).t, tr.Geometry(scene.ppi), (0, 0, *scene.size)


def widen(detections, frames, by):
    """What a dark TV behind the ball does: its blur looks wider."""
    out = [b.copy() for b in detections]
    for f in frames:
        out[f][:, [tr.MINOR, tr.MAJOR]] *= by
        out[f][:, tr.DIAM] = np.nan
    return out


def shots_of(detections, t, g, bounds, **kw):
    return tr.sort_tracks(tr.link_tracks(detections, t, g, bounds=bounds, **kw), t, g)[0]


@pytest.fixture(scope="module")
def flight(tmp_path_factory):
    return found(tmp_path_factory.mktemp("join"), synth.Ball(0.05, 45, 20, k=synth.WIFFLE_K))


def test_a_flight_past_a_dark_object_is_one_shot(flight):
    detections, t, g, bounds = flight
    dark = widen(detections, range(13, 23), 2.0)
    shot, = shots_of(dark, t, g, bounds)
    plain, = shots_of(detections, t, g, bounds)
    # Looking bigger does not move the ball's center, so its flight goes on to the same last point.
    assert shot.track.until < 13 and not shot.came_back and shot.frames[-1] == plain.frames[-1] and set(range(13, 23)) <= set(shot.frames)
    assert shot.early.speed == pytest.approx(plain.early.speed, rel=1e-3) and shot.early.angle == pytest.approx(plain.early.angle, abs=0.05)


def test_the_user_can_split_it(flight):
    detections, t, g, bounds = flight
    dark = widen(detections, range(13, 23), 2.0)
    shot, = shots_of(dark, t, g, bounds)
    first, second = shots_of(dark, t, g, bounds, apart=frozenset({shot.key}))
    assert first.key == shot.key and first.track.frames[-1] < 13 and second.frames[0] >= 23


def test_something_too_wide_is_never_a_shot(flight):
    detections, t, g, bounds = flight
    assert shots_of(widen(detections, range(len(detections)), 2.0), t, g, bounds) == []
    shot, = shots_of(widen(detections, range(13, len(detections)), 2.0), t, g, bounds)
    plain, = shots_of(detections, t, g, bounds)  # but a ball that is already flying may start to look too wide
    assert not shot.came_back and set(shot.frames) <= set(plain.frames) and shot.early.speed == pytest.approx(plain.early.speed, rel=1e-3)


def path(first, start, velocity, n, fps=60, ball=20.0):
    """A track in pixels, with gravity."""
    k, pull = tr.Track(), tr.G * 12 * ball / tr.BALL_IN
    for i in range(n):
        s, b = i / fps, np.full(tr.COLUMNS, np.nan)
        b[[tr.X, tr.Y]] = start[0] + velocity[0] * s, start[1] + velocity[1] * s + pull * s ** 2 / 2
        b[[tr.MINOR, tr.MAJOR, tr.EDGE]] = ball, ball, 0
        k.add(first + i, b, ball)
    return k


T, FRAME = np.arange(200) / 60, (0, 0, 1280, 720)


def test_a_ball_that_returns_over_the_top_is_the_same_ball():
    up = path(0, (1000, 220), (-600, -1500), 9)
    assert up.blobs[-1][tr.Y] < 60
    down = path(50, (620, 25), (-600, 900), 8)
    kept = [up]
    assert tr._came_back(kept, down, T, FRAME, frozenset())
    assert kept[0].until == 8 and tr.launch_part(kept[0]).frames == list(range(9))
    assert tr.last_measured(kept[0]) == 8


@pytest.mark.parametrize("first,start,velocity", [
    (50, (900, 600), (-600, -1500)),  # another launch
    (50, (620, 25), (600, 900)),      # coming down the other way
    (50, (620, 400), (-600, 900)),    # not from the top
    (150, (620, 25), (-600, 900)),    # much too late
])
def test_other_balls_stay_separate(first, start, velocity):
    up = path(0, (1000, 220), (-600, -1500), 9)
    assert not tr._came_back([up], path(first, start, velocity, 8), T, FRAME, frozenset())
    assert up.until is None and len(up.frames) == 9


def test_a_single_sighting_is_not_joined():
    assert not tr._came_back([path(0, (1000, 220), (-600, -1500), 9)], path(50, (620, 25), (-600, 900), 1), T, FRAME, frozenset())


def test_a_falling_ball_may_speed_up_while_hidden():
    fall = path(0, (700, 100), (-200, 200), 40)
    first, second = (tr.launch_part(tr.Track(fall.frames[a:b], fall.blobs[a:b], fall.ball)) for a, b in ((0, 8), (14, 24)))
    assert len(tr._join([first, second], T)) == 1


def test_spread_as_a_percent_of_the_average():
    # By hand: 24, 25, 26, 25 average 25. Squared differences 1 + 0 + 1 + 0 = 2, over 3 is 0.6667, and its root is 0.8165.
    # 0.8165 / 25 x 100 = 3.266 %.
    speeds = np.array([24.0, 25, 26, 25])
    assert tr.percent_of(speeds.std(ddof=1), speeds.mean(), 4) == pytest.approx(3.266, abs=0.001)
    assert tr.spread_text(1.2, 25.0, 9, " ft/s") == ("± 1.2 ft/s", "4.8%")
    assert tr.spread_text(2.0, 45.0, 9, "°") == ("± 2.0°", "4.4%")
    assert tr.spread_text(2.0, -45.0, 9, "°")[1] == "4.4%"  # angles below horizontal


def test_no_percent_without_enough_to_compare():
    assert tr.spread_text(float("nan"), 25.0, 1, "°") == ("Not Available", "Not Available")
    assert tr.spread_text(float("nan"), float("nan"), 0, "°") == ("Not Available", "Not Available")
    assert tr.spread_text(2.0, 0.0, 5, "°") == ("± 2.0°", "Not Available")
    assert tr.percent_of(2.0, 0.4, 5) is None
