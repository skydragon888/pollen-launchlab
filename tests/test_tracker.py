import sys
import time
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import synth
import tracker as tr
import verify
import video as vid


def tracks_of(tmp_path, scene, roi=None, **kw):
    v = vid.open_video(synth.write(tmp_path / "c.mov", scene, **kw))
    t = vid.frame_times(v, scene.capture_fps).t
    return tr.link_tracks(tr.detect_video(v.path, *verify.HSV, 5, roi), t, scene.ppi), t


@pytest.fixture(scope="module")
def one(tmp_path_factory):
    scene = synth.Scene([synth.Ball(0.1, 45, 20, k=synth.WIFFLE_K)], 60, 0.8)
    tracks, t = tracks_of(tmp_path_factory.mktemp("one"), scene)
    return scene, tracks, t


def test_closing_makes_one_solid_blob():
    scene = synth.Scene([synth.Ball(0, 0, 0, 8, 3)], 60, 0.02, ppi=10, decoy=False, launcher=False)
    raw, solid, blobs = tr.detect(next(synth.frames(scene)), *verify.HSV, 9)
    assert len(blobs) == 1 and (raw > 0).sum() < 0.92 * blobs[0][tr.AREA]
    assert blobs[0][tr.DIAM] == pytest.approx(28, rel=0.03)


def test_deleting_points_and_undo(one):
    scene, tracks, t = one
    g = tr.Geometry(scene.ppi)
    base = tr.find_shots(tracks, t, g)
    assert len(base) == 1
    s = base[0]
    gone = {int(s.frames[3]), int(s.frames[5])}
    edited = tr.find_shots(tracks, t, g, edits={s.key: {"deleted": gone}})[0]
    assert edited.key == s.key and not gone & set(edited.frames.tolist())
    assert edited.early.speed == pytest.approx(s.early.speed, rel=0.01)
    ruined = tr.find_shots(tracks, t, g, edits={s.key: {"deleted": set(s.track.frames)}})
    assert "edits ignored" in ruined[0].warnings[0]


def test_release_correction(one):
    scene, tracks, t = one
    g = tr.Geometry(scene.ppi)
    s = tr.find_shots(tracks, t, g)[0]
    f = int(s.frames[6])
    late = tr.find_shots(tracks, t, g, edits={s.key: {"release": f}})[0]
    truth = np.hypot(*scene.balls[0].state(t[f])[2:])
    assert late.frames[0] == f and late.early.speed == pytest.approx(truth, rel=0.02)


def test_outlier_is_rejected(one):
    scene, tracks, t = one
    s = tr.find_shots(tracks, t, tr.Geometry(scene.ppi))[0]
    xy = s.xy.copy()
    xy[[2, 6]] += [0.4, -0.3]
    fit = tr.fit_quadratic(s.t[:9], xy[:9], 0.03)
    assert not fit.used[2] and not fit.used[6]
    assert fit.speed == pytest.approx(s.early.speed, rel=0.02)


def test_region_of_interest_hides_the_rest(tmp_path):
    scene = synth.Scene([synth.Ball(0.1, 45, 20)], 60, 0.5)
    tracks, _ = tracks_of(tmp_path, scene, roi=(0, 100, 1000, 720))
    blobs = np.concatenate([k.blobs for k in tracks])
    assert blobs[:, tr.X].max() <= 1000 and blobs[:, tr.Y].min() >= 100


def test_wrong_scale_shows_in_ball_size(one):
    scene, tracks, t = one
    for factor in (1, 1.2):
        g = tr.Geometry(scene.ppi * factor)
        inches, n = tr.measured_diameter(tr.find_shots(tracks, t, g), g)
        assert n >= 5 and inches == pytest.approx(2.8 / factor, rel=0.03)


def test_wrong_frame_rate_shows_in_drop_test(tmp_path):
    scene = synth.Scene([synth.Ball(0.3, 0, 0, 8, 5.5, k=synth.WIFFLE_K, waits=True)], 60, 1.0, launcher=False)
    tracks, t = tracks_of(tmp_path, scene)
    g = tr.Geometry(scene.ppi)
    assert tr.drop_test(tracks, t, g).g == pytest.approx(32.2, rel=0.03)
    assert tr.drop_test(tracks, t / 2, g).g == pytest.approx(4 * 32.2, rel=0.12)


def test_baked_in_speed_ramp_is_flagged(tmp_path):
    # Normal speed (7 of 8 frames thrown away), then full slow motion mid-flight.
    times = np.concatenate([np.arange(0, 0.25, 1 / 60), np.arange(0.25, 0.6, 1 / 240)])
    scene = synth.Scene([synth.Ball(0.05, 40, 25)], 240, 0, times=times)
    tracks, _ = tracks_of(tmp_path, scene, playback_fps=30)
    shots = tr.find_shots(tracks, np.arange(len(times)) / 240, tr.Geometry(scene.ppi))
    assert any("speed ramp" in w for s in shots for w in s.warnings)


def test_few_points_and_blur_do_not_flag_an_accurate_shot(tmp_path):
    scene = synth.Scene([synth.Ball(0.1, 45, 10)], 30, 0.5, exposure=1 / 120)
    tracks, t = tracks_of(tmp_path, scene)
    s = tr.find_shots(tracks, t, tr.Geometry(scene.ppi))[0]
    assert s.early.used.sum() < 12 and s.blur > 1.3
    assert s.grade().level == tr.GOOD and not s.warnings


# ------------------------------------------------------ likely error and levels
@pytest.mark.parametrize("fps,points", [(30, 6), (30, 8), (60, 5), (60, 10), (240, 12), (240, 37)])
@pytest.mark.parametrize("jitter", [0.15, 0.4])
def test_the_likely_error_holds_the_truth_about_9_times_in_10(fps, points, jitter):
    rng, ppi, inside, sizes = np.random.default_rng(points), 7.0, [], []
    t = np.arange(points) / fps
    for _ in range(120):
        speed, angle, k = rng.uniform(14, 50), rng.uniform(0, 75), rng.uniform(0, 1.5) * tr.NOMINAL_K
        v = speed * np.cos(np.radians(angle)), speed * np.sin(np.radians(angle))
        xy = tr.drag_path([0, 0, *v, k], t) + rng.normal(0, jitter / 12 / ppi, (points, 2))
        f = tr.likely_error(t, xy, tr.fit_quadratic(t, xy, 0.028), tr.JITTER_PX / 12 / ppi)
        inside.append((abs(f.speed - speed) < f.speed_err, abs(np.degrees(np.arctan2(f.vy, f.vx)) - angle) < f.angle_err))
        sizes.append(max(abs(f.speed - speed) / speed, 0.01) / (f.speed_err / speed))
    assert np.mean(inside, 0).min() >= 0.8
    assert np.quantile(sizes, 0.95) > 0.3  # not simply huge


def made_up(speed_err=0.5, angle_err=0.5, drag=25.0, **kw):
    fit = lambda v: tr.Fit(np.zeros(6), v, 0.0, 0.05, np.ones(8, bool), speed_err, angle_err)
    values = dict(track=tr.Track(), frames=np.arange(8), px=np.zeros((8, 2)), t=np.arange(8) / 30, xy=np.zeros((8, 2)),
                  blobs=np.zeros((8, 9)), early=fit(25.0), n_early=8, drag=fit(drag), warnings=[], origin=np.zeros(2), size_in=2.9)
    return tr.Shot(**{**values, **kw})


def test_levels_follow_the_likely_error_and_the_limits():
    assert made_up().grade().level == tr.GOOD
    assert made_up(speed_err=2.0).grade().level == tr.FAIR and made_up(angle_err=3.0).grade().level == tr.FAIR
    assert made_up(speed_err=2.6).grade().level == tr.LOW and made_up(angle_err=4.1).grade().level == tr.LOW
    assert "8 points" in made_up(speed_err=2.0).grade().problems["points"]
    assert made_up(speed_err=2.6).grade(limits=tr.Limits(fair_speed=12)).level == tr.FAIR
    assert made_up(warnings=["3 repeated frames"]).grade().level == tr.LOW
    assert made_up(early=None, drag=None).grade().level == tr.NEEDS_REVIEW


def test_fits_that_disagree_give_a_note_first_and_a_warning_above_15_percent():
    same, some, much = (made_up(drag=v).grade() for v in (26.0, 27.5, 29.5))
    assert not same.notes and same.level == some.level == tr.GOOD and much.level == tr.LOW
    assert "10% higher" in some.notes["differ"] and "18% higher" in much.problems["differ"]
    assert "lower" in made_up(drag=22.0).grade().notes["differ"]


def test_a_short_early_window_is_extended_a_little(monkeypatch):
    """At 30 fps the window has 6 points. With jitter, a slightly longer one must really be more accurate."""
    rng, g, off = np.random.default_rng(4), tr.Geometry(7.0), {True: [], False: []}
    for fps in [30] * 60 + [120] * 5:
        t, v = np.arange(int(0.5 * fps)) / fps, 16 * np.array([np.cos(1.2), np.sin(1.2)])
        xy = tr.drag_path([0, 0, *v, tr.NOMINAL_K], t) + rng.normal(0, 0.6 / 12 / g.ppi, (len(t), 2))
        blobs = [np.array([200 + 84 * x, 600 - 84 * y, 330, 20, 21, 0, 1, 1, 20.5]) for x, y in xy]
        track = tr.Track(list(range(len(t))), blobs, 20.0)
        s = tr.fit_track(track, t, g)
        if fps == 120:
            assert s.extended == 0
        elif s.extended:
            assert s.extended <= 0.6 * 0.15 + 1e-6 and 6 < s.n_early <= 8 and "extended" in s.grade().notes
            monkeypatch.setattr(tr, "STRETCH", 1.0)
            short = tr.fit_track(track, t, g)
            monkeypatch.undo()
            assert not short.extended and s.early.speed_err < short.early.speed_err
            off[True].append(np.hypot(*(np.array([s.early.vx, s.early.vy]) - v)))
            off[False].append(np.hypot(*(np.array([short.early.vx, short.early.vy]) - v)))
    assert len(off[True]) >= 20 and np.median(off[True]) < np.median(off[False])


@pytest.mark.parametrize("factor", [0.75, 1.3])
def test_a_wrong_scale_makes_the_likely_error_larger(one, factor):
    scene, tracks, t = one
    s = tr.find_shots(tracks, t, tr.Geometry(scene.ppi * factor))[0]
    right = tr.find_shots(tracks, t, tr.Geometry(scene.ppi))[0]
    assert right.grade().level == tr.GOOD
    assert s.grade().level == tr.LOW and "size" in s.grade().problems
    assert abs(s.early.speed - right.early.speed) < s.early.speed_err * 1.3


def test_still_ball_is_not_a_shot():
    frame = next(synth.frames(synth.Scene([], 60, 0.02)))
    blobs = tr.detect(frame, *verify.HSV, 5)[2]
    t = np.arange(100) / 60
    assert len(blobs) == 1
    assert tr.find_shots(tr.link_tracks([blobs] * 100, t, 6.0), t, tr.Geometry(6.0)) == []


def test_tilt_sign():
    scene = synth.Scene([], 60, 1, tilt=7)
    a, b = scene.to_px((5, 1)), scene.to_px((5, 4))
    g = tr.Geometry(6.0, tr.tilt_from_points(a, b))
    assert g.to_ft(b - a) == pytest.approx([0, 3], abs=1e-6)
    assert g.to_px([0, 3]) == pytest.approx(b - a)


@pytest.mark.parametrize("fps", [60, 240])
def test_ball_leaving_and_ball_entering_stay_separate(tmp_path, fps):
    # Shot 3 leaves the region on the right just before shot 4 enters there.
    scene = verify.launch_scene(fps, synth.WIFFLE_K, tilt=3.0)
    tracks, t = tracks_of(tmp_path, scene, roi=(5, 19, 1149, 714))
    shots = tr.find_shots(tracks, t, tr.Geometry(scene.ppi, 3.0))
    assert [round(s.xy[-1, 0] / abs(s.xy[-1, 0])) for s in shots] == [1, 1, 1, -1]


# ------------------------------------------------- angled view, zone, joining
RECT = ((5, 6), (11, 6), (11, 2), (5, 2))


def test_angled_geometry_recovers_the_plane():
    scene = synth.Scene([], 60, 1, yaw=30, pitch=5)
    g = tr.geometry_from_rectangle([scene.to_px(p) for p in RECT], 72, 48)
    a, b = np.array([3.0, 1.0]), np.array([14.0, 7.0])
    assert g.to_ft(scene.to_px(b)) - g.to_ft(scene.to_px(a)) == pytest.approx(b - a, abs=1e-3)
    assert g.to_px(g.to_ft([400.0, 300.0])) == pytest.approx([400, 300], abs=1e-6)
    for p in (a, b):  # the ball's apparent size, not the squeezed plane
        assert g.ppi_at(scene.to_px(p)) * 1.4 == pytest.approx(scene.radius(p), rel=0.05)


@pytest.mark.parametrize("order", [(1, 0, 3, 2), (3, 2, 1, 0), (0, 2, 1, 3), (1, 2, 3, 0)])
def test_wrong_corner_order_is_refused(order):
    scene = synth.Scene([], 60, 1, yaw=20)
    with pytest.raises(ValueError, match="order"):
        tr.geometry_from_rectangle([scene.to_px(RECT[i]) for i in order], 72, 48)


@pytest.fixture(scope="module")
def stray(tmp_path_factory):
    """One shot from the launcher and one ball thrown in from elsewhere."""
    scene = synth.Scene([synth.Ball(0.1, 40, 20), synth.Ball(0.3, 30, 30, 9.0, 1.5, -1)], 60, 0.9)
    tracks, t = tracks_of(tmp_path_factory.mktemp("stray"), scene)
    return tracks, t, tr.Geometry(scene.ppi), (20, 480, 170, 620)


def test_zone_rejects_with_reason_and_can_be_overruled(stray):
    tracks, t, g, zone = stray
    shots, rejected = tr.sort_tracks(tracks, t, g)
    assert len(shots) == 2 and [r.reason for r in rejected] == ["Did not move"]  # the still background ball
    shots, rejected = tr.sort_tracks(tracks, t, g, zone=zone)
    assert len(shots) == 1 and shots[0].early.speed == pytest.approx(40, rel=0.03)
    out = [r for r in rejected if r.shot]
    assert [r.reason for r in out] == ["Started outside the launch zone"]
    shots, _ = tr.sort_tracks(tracks, t, g, zone=zone, added=[out[0].key])
    assert [s.added for s in shots] == [False, True]


def test_every_track_is_a_shot_or_rejected(stray):
    tracks, t, g, zone = stray
    for kw in ({}, {"zone": zone}, {"min_speed": 35}, {"min_travel_in": 500}):
        shots, rejected = tr.sort_tracks(tracks, t, g, **kw)
        assert sorted([s.key for s in shots] + [r.key for r in rejected]) == sorted(k.key for k in tracks)
        assert all(r.reason for r in rejected)


def test_reentry_is_joined_marked_and_can_be_split(tmp_path):
    scene = verify.lob_scene(60)
    v = vid.open_video(synth.write(tmp_path / "c.mov", scene))
    t, found = vid.frame_times(v, 60).t, tr.detect_video(v.path, *verify.HSV, 5)
    g, bounds = tr.Geometry(scene.ppi), (0, 0, *scene.size)
    shots = tr.find_shots(tr.link_tracks(found, t, g, bounds=bounds), t, g)
    assert len(shots) == 2 and all(len(s.joins) == 1 for s in shots)
    split = tr.link_tracks(found, t, g, bounds=bounds, apart=frozenset([shots[0].key]))
    assert len(tr.find_shots(split, t, g)) == 3


def test_similar_shots_in_a_row_are_not_joined(tmp_path):
    balls = [synth.Ball(0.1 + 0.45 * i, 45, 12, k=synth.WIFFLE_K) for i in range(4)]
    scene = synth.Scene(balls, 60, 2.2)
    tracks, t = tracks_of(tmp_path, scene)
    shots = tr.find_shots(tracks, t, tr.Geometry(scene.ppi))
    assert len(shots) == 4 and not any(s.joins for s in shots)


def test_camera_bump_is_noticed():
    scene = synth.Scene([synth.Ball(0.1, 40, 20)], 60, 1.0, details=True, bump=(0.5, 9, -4))
    grays = [vid.small_gray(f) for f in synth.frames(scene)]
    assert max(vid.camera_shift(grays[0], g) for g in grays[1:28]) < 1.5
    assert vid.camera_shift(grays[0], grays[40]) == pytest.approx(np.hypot(9, 4), abs=1.5)
    other = [vid.small_gray(f) for f in synth.frames(synth.Scene([], 60, 0.02, details=True), seed=5)][0]
    assert vid.camera_shift(grays[0], other) is None or vid.camera_shift(grays[0], other) > 4
    plain = np.full((360, 640), 120, np.uint8)
    assert vid.camera_shift(plain, plain) is None


# ------------------------------------------------------ few points, size check
def brief(tmp_path, sightings, fps=60, speed=45, **kw):
    """A ball that is only visible for a few frames, in the middle of the picture."""
    scene = synth.Scene([synth.Ball(0.1, speed, 10, 6.0, 3.5, life=(sightings - 0.5) / fps)], fps, 0.6, launcher=False)
    tracks, t = tracks_of(tmp_path, scene)
    return tr.sort_tracks(tracks, t, tr.Geometry(scene.ppi), **kw), scene


@pytest.mark.parametrize("fps,n,seen", [(60, 2, False), (60, 3, False), (60, 5, True), (240, 2, False), (240, 3, False), (240, 6, True)])
def test_few_points_never_reject_a_shot(tmp_path, fps, n, seen):
    (shots, rejected), scene = brief(tmp_path, n, fps)
    assert len(shots) == 1 and len(shots[0].t) == n
    assert [r.reason for r in rejected] == ["Did not move"]
    if seen:
        assert abs(shots[0].early.speed - 45) < shots[0].early.speed_err
        # At 240 fps, 6 points last too short a time to show whether gravity acts.
        assert (shots[0].grade().level == tr.NEEDS_REVIEW) == (fps == 240) == bool(shots[0].unsure)
    else:
        assert shots[0].early is None and f"Only {n} clear points" in shots[0].note
        assert shots[0].grade().level == tr.NEEDS_REVIEW
        assert len(shots[0].curve_px(tr.Geometry(scene.ppi), "early")) == n


def test_every_kind_of_rejection_can_be_added_back(tmp_path, stray):
    seen = set()
    tracks, t, g, zone = stray
    cases = [(tracks, t, g, kw) for kw in ({"zone": zone}, {"min_speed": 60}, {"min_travel_in": 500})]
    def track(first, xs, edge=0):
        return tr.Track(list(range(first, first + len(xs))), [np.array([x, 300, 200, 16, 16, edge, 1, 1, 16], float) for x in xs], 16.0)
    when = np.arange(60) / 60
    cases += [([track(0, [400, 500, 402])], when, g, {}), ([track(0, 400 + 3.0 * np.arange(10), edge=1)], when, g, {}),
              ([track(0, 300 + 40.0 * np.arange(10)), track(11, [745, 785])], when, g, {})]
    for tracks, t, g, kw in cases:
        shots, rejected = tr.sort_tracks(tracks, t, g, **kw)
        seen |= {r.reason.split(":")[0].split(" only")[0] for r in rejected}
        back, left = tr.sort_tracks(tracks, t, g, **kw, added=[r.key for r in rejected])
        assert not left and len(back) == len(shots) + len(rejected)
        assert sum(s.added for s in back) == len(rejected)
    assert seen >= {"Did not move", "Started outside the launch zone", "Too slow", "Traveled", "Barely moved",
                    "Moved back and forth, not along a flight path", "Looks like a piece of another flight"}, seen


@pytest.mark.parametrize("exposure,blurred", [(1 / 2000, False), (1 / 120, True)])
def test_size_check(exposure, blurred):
    scene = synth.Scene([synth.Ball(0.0, 45, 20)], 60, 0.4, exposure=exposure, launcher=False)
    found = [tr.detect(f, *verify.HSV, 5)[2] for f in synth.frames(scene)]
    moving = np.concatenate([tr.moving_blobs(a, b) for a, b in zip(found, found[2:])])
    for factor in (1, 1.3):
        c = tr.size_check(moving, tr.Geometry(scene.ppi * factor))
        assert c.blurred == blurred and c.count >= 5
        assert c.inches == pytest.approx(2.8 / factor, rel=0.05) and c.px / c.ppi == pytest.approx(c.inches)


def test_size_check_uses_the_balls_position_in_an_angled_view():
    scene = synth.Scene([synth.Ball(0.0, 45, 20)], 60, 0.4, launcher=False, yaw=30, pitch=5)
    g = tr.geometry_from_rectangle([scene.to_px(p) for p in RECT], 72, 48)
    found = [tr.detect(f, *verify.HSV, 5)[2] for f in synth.frames(scene)]
    for a, b in list(zip(found, found[2:]))[:20]:
        c = tr.size_check(tr.moving_blobs(a, b), g)
        assert c is None or c.inches == pytest.approx(2.8, rel=0.06)


def test_added_back_tracks_keep_their_rejection_and_fits_are_reused(stray, monkeypatch):
    tracks, t, g, zone = stray
    fits, calls, real = {}, [], tr.fit_track
    monkeypatch.setattr(tr, "fit_track", lambda *a, **k: calls.append(1) or real(*a, **k))
    shots, rejected = tr.sort_tracks(tracks, t, g, zone=zone, fits=fits)
    r, before = rejected[-1], len(calls)
    assert calls and r.kind == "Started outside the launch zone" and r.travel_in > 0 and r.speed > 0
    back, left = tr.sort_tracks(tracks, t, g, zone=zone, added=[r.key], fits=fits)
    assert len(calls) == before  # nothing is fitted twice
    added = next(s for s in back if s.added)
    assert (added.was.key, added.was.reason) == (r.key, r.reason) and len(left) == len(rejected) - 1
    again, _ = tr.sort_tracks(tracks, t, g, zone=zone, fits=fits)
    assert not any(s.added or s.was for s in again)
    assert [(s.key, s.early.speed, s.warnings) for s in again] == [(s.key, s.early.speed, s.warnings) for s in shots]


def test_ignored_edits_warn_once(stray):
    tracks, t, g, _ = stray
    fits, key = {}, tr.sort_tracks(tracks, t, g)[0][0].key
    edits = {key: {"release": None, "deleted": set(range(10_000))}}
    for _ in range(3):
        shot = next(s for s in tr.sort_tracks(tracks, t, g, edits=edits, fits=fits)[0] if s.key == key)
        assert sum("ignored" in w for w in shot.warnings) == 1


# ------------------------------------------------------- shots that were added back
def waits_then_flies(scene, only=None):
    """The shot of `one`, with a smaller looking ball waiting for 2 seconds before it. `only` keeps that many flight points."""
    fps, ball = scene.capture_fps, scene.balls[0]
    r = 1.4 * scene.ppi
    k, rng = tr.Track(), np.random.default_rng(3)
    for f in range(120):
        k.add(f, np.array((100 + rng.normal(0, 0.1), 600 + rng.normal(0, 0.1), np.pi * (0.7 * r) ** 2, 1.4 * r, 1.4 * r, 0, 1, 1, 1.4 * r)), 2 * r)
    for f in range(only or 20):
        x, y = np.array(ball.state(ball.t0 + (f + 1) / fps)[:2]) - ball.state(ball.t0)[:2]
        k.add(121 + f, np.array((100 + x * 12 * scene.ppi + rng.normal(0, 0.1), 600 - y * 12 * scene.ppi + rng.normal(0, 0.1),
                        np.pi * r * r, 2 * r, 2 * r, 0, 1, 1, 2 * r)), 2 * r)
    return k, np.arange(200) / fps, tr.Geometry(scene.ppi)


ELSEWHERE = (0, 0, 1, 1)  # a launch zone that rejects everything


@pytest.mark.parametrize("added", [False, True])
def test_shot_that_waited_first_is_measured(one, added):
    scene = one[0]
    k, t, g = waits_then_flies(scene)
    shot = tr.sort_tracks([k], t, g, zone=ELSEWHERE if added else None, added=[k.key])[0][0]
    truth = scene.balls[0]
    vx, vy = truth.state(truth.t0 + 1 / scene.capture_fps)[2:]
    assert shot.added == added and shot.frames[0] == 121 and shot.key == k.key
    assert abs(shot.early.speed - np.hypot(vx, vy)) <= shot.early.speed_err < 0.1 * shot.early.speed
    assert abs(shot.early.angle - np.degrees(np.arctan2(vy, vx))) <= shot.early.angle_err + 0.5


def test_added_shot_can_be_corrected(one):
    k, t, g = waits_then_flies(one[0])
    late = tr.sort_tracks([k], t, g, zone=ELSEWHERE, added=[k.key], edits={k.key: {"release": 126, "deleted": {128}}})[0][0]
    assert late.added and late.frames[0] == 126 and 128 not in late.frames and not late.warnings
    ruined = tr.sort_tracks([k], t, g, zone=ELSEWHERE, added=[k.key], edits={k.key: {"deleted": set(k.frames)}})[0][0]
    assert ruined.added and ruined.early and "edits ignored" in ruined.warnings[0]


@pytest.mark.parametrize("points", [2, 3, 4, 5])
def test_added_shot_with_very_few_points(one, points):
    scene = one[0]
    k, t, g = waits_then_flies(scene, points)
    k = tr.Track(frames=k.frames[-points:], blobs=k.blobs[-points:], ball=k.ball)
    shot = tr.sort_tracks([k], t, g, zone=(0, 0, 1, 1), added=[k.key])[0][0]
    ball = scene.balls[0]
    truth = np.hypot(*ball.state(ball.t0 + 1 / scene.capture_fps)[2:])
    assert shot.added and abs(shot.early.speed - truth) <= shot.early.speed_err
    assert np.isfinite(shot.curve("early")).all()
    if points < tr.MIN_POINTS:
        assert shot.early.gravity and shot.grade().level == tr.LOW and "gravity" in shot.warnings[0]


def test_added_track_that_never_flew_stays_out_of_the_averages(stray):
    tracks, t, g, _ = stray
    _, rejected = tr.sort_tracks(tracks, t, g)
    still = [s for s in tr.sort_tracks(tracks, t, g, added=[r.key for r in rejected])[0] if s.added]
    assert still and all(s.early and s.early.speed < 1 and s.grade().level == tr.NEEDS_REVIEW for s in still)


def test_adding_back_something_that_sat_still_is_quick():
    t, rng = np.arange(3000) / 30, np.random.default_rng(1)
    k = tr.Track()
    for f, (x, y) in enumerate(rng.normal((400, 300), 0.3, (3000, 2))):
        k.add(f, np.array((x, y, 314, 20, 20, 0, 1, 1, 20)), 20)
    began = time.process_time()
    shot = tr.sort_tracks([k], t, tr.Geometry(7.0), added=[k.key])[0][0]
    assert shot.early and shot.drag is None and time.process_time() - began < 5


@pytest.mark.parametrize("frames", [2, 3, 6, 40])
def test_adding_back_something_perfectly_still(frames):
    k = tr.Track()
    for f in range(frames):
        k.add(f, np.array((400.0, 300, 314, 20, 20, 0, 1, 1, 20)), 20)
    shot = tr.sort_tracks([k], np.arange(60) / 30, tr.Geometry(7.0), added=[k.key])[0][0]
    for model in ("early", "drag"):
        assert np.isfinite(shot.fit(model).speed_err) and np.isfinite(shot.curve(model)).all()
        g = shot.grade(model)
        assert g.level == tr.NEEDS_REVIEW and g.problems == {"still": "It hardly moved"}
