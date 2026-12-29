import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import suggest
import synth
import tracker as tr
import video as vid


def searched(path, fps):
    video = vid.open_video(path)
    search = suggest.plan(video, fps)
    for _ in suggest.run(video, search, fps):
        pass
    return video, search


@pytest.mark.parametrize("fps", [30, 120])
def test_suggestions_show_a_ball_in_midair(tmp_path, fps):
    balls = [synth.Ball(t0, 24, 55, x0=2, k=synth.WIFFLE_K) for t0 in (0.3, 2.3, 4.3)]
    scene = synth.Scene(balls, fps, 6.0)
    _, search = searched(synth.write(tmp_path / "a.mp4", scene), fps)
    spots = search.best()
    assert 3 <= len(spots) <= suggest.MOST and [s[0] for s in spots] == sorted(s[0] for s in spots)
    for index, x, y, r in spots:  # on a real ball, off the floor, and not on the yellow ball that lies still
        t = index / fps
        near = [b for b in balls if b.visible(t) and np.hypot(*(scene.to_px(b.state(t)[:2]) - [x, y])) < 4]
        assert near and near[0].state(t)[1] > 0.4


def test_nothing_is_suggested_without_a_flying_ball(tmp_path):
    lights = tuple(synth.Light(k, t0=0.3 + i, seconds=0.8) for i, k in enumerate(("flicker", "blink", "slide", "dance")))
    _, search = searched(synth.write(tmp_path / "a.mp4", synth.Scene([], 60, 3.0, effects=lights)), 60)
    assert search.done == len(search.starts) and search.best() == []


def test_an_interrupted_search_goes_on(tmp_path):
    path = synth.write(tmp_path / "a.mp4", synth.Scene([synth.Ball(0.3, 24, 55, x0=2)], 60, 2.0))
    video, whole = searched(path, 60)
    search = suggest.plan(video, 60)
    while not search.finished:
        next(suggest.run(video, search, 60))  # a new start after every burst
    assert (search.done, search.best()) == (whole.done, whole.best())


def test_a_very_short_video_has_no_suggestions(tmp_path):
    video, search = searched(synth.write(tmp_path / "a.mp4", synth.Scene([], 60, 0.1)), 60)
    assert search.finished and search.best() == []


def test_the_full_flight_is_drawn_only_if_it_follows_the_ball():
    t = np.arange(40) / 60
    geom = tr.Geometry(6.0)
    truth = tr.drag_path([5, 3, 14, 20, tr.NOMINAL_K], t)

    def shot(xy):
        px = geom.to_px(xy)
        blobs = np.zeros((len(t), tr.COLUMNS))
        blobs[:, :2], blobs[:, tr.MINOR], blobs[:, tr.MAJOR] = px, 16.8, 16.8
        blobs[:, tr.SOLIDITY] = blobs[:, tr.FILL] = 1
        track = tr.Track()
        for f, b in enumerate(blobs):
            track.add(f, b, 16.8)
        return tr.fit_track(track, t, geom)

    good = shot(truth)
    assert np.allclose(good.full_flight[-1], truth[-1] - truth[0], atol=0.1)
    swerves = truth + np.column_stack([np.zeros(40), 3 * np.clip(t - 0.35, 0, None) ** 1.2 * 3])
    bad = shot(swerves)
    assert bad is None or bad.full_flight is None
    assert (tr.speed_text(20.41, 0.29), tr.angle_text(63.5, 0.4)) == ("20.4 ± 0.3 ft/s", "63.5° ± 0.4°")
