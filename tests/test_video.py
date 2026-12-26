import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import synth
import video as vid


def scene(fps=60, seconds=1.0, **kw):
    return synth.Scene([synth.Ball(0.1, 25, 40)], fps, seconds, size=(640, 360), ppi=3, **kw)


def same(a, b):
    return np.abs(a.astype(int) - b).mean() < 4


@pytest.mark.parametrize("name,codec", [("a.mov", "hevc"), ("a.mp4", "h264"), ("a.m4v", "h264"),
                                        ("a.avi", "mjpeg"), ("a.mkv", "hevc")])
def test_formats(tmp_path, name, codec):
    v = vid.open_video(synth.write(tmp_path / name, scene(), codec=codec))
    assert (v.frames, v.width, v.height, v.converted) == (60, 640, 360, False)
    assert v.fps == pytest.approx(60, rel=0.01)


def test_undecodable_file_is_converted(tmp_path, monkeypatch):
    path = synth.write(tmp_path / "a.mov", scene())
    real = vid._can_decode
    monkeypatch.setattr(vid, "_can_decode", lambda p: p != path and real(p))
    v = vid.open_video(path)
    assert v.converted and v.frames == 60 and v.fps == pytest.approx(60, rel=0.01)


def test_garbage_gives_clear_error(tmp_path):
    (tmp_path / "bad.mov").write_bytes(b"not a video" * 100)
    with pytest.raises(vid.VideoError):
        vid.open_video(str(tmp_path / "bad.mov"))


def test_rotation_flag(tmp_path):
    src = synth.write(tmp_path / "a.mp4", scene())
    out = str(tmp_path / "r.mov")
    subprocess.run([vid.FFMPEG, "-v", "error", "-display_rotation", "90", "-i", src, "-c", "copy", out], check=True)
    v = vid.open_video(out)
    assert (v.width, v.height) == (360, 640)
    plain = next(vid.iter_frames(src))
    turned = vid.read_frames(v, 0)[0]
    assert same(turned, np.rot90(plain)) or same(turned, np.rot90(plain, -1))


def test_variable_rate_timestamps_and_exact_seeking(tmp_path):
    drop = "select='not(eq(n,20)+eq(n,21)+eq(n,40))'"
    v = vid.open_video(synth.write(tmp_path / "v.mov", scene(), vf=drop))
    kept = [i for i in range(60) if i not in (20, 21, 40)]
    assert np.allclose(v.pts, np.array(kept) / 60, atol=1e-3)
    timing = vid.frame_times(v, 60)
    assert timing.variable and timing.source == "timestamps" and not timing.warnings
    everything = list(vid.iter_frames(v.path))
    for i in (0, 19, 20, 39, 50, 56):
        assert np.array_equal(vid.read_frames(v, i)[0], everything[i]), i


def test_slowed_clip_uses_capture_rate(tmp_path):
    v = vid.open_video(synth.write(tmp_path / "s.mov", scene(240, 0.5), playback_fps=30))
    timing = vid.frame_times(v, 240)
    assert timing.source == "constant" and timing.t[1] == pytest.approx(1 / 240)
    assert any("exported" in w for w in timing.warnings)


def test_ramp_warning():
    pts = np.concatenate([[0], np.cumsum([1 / 240] * 60 + [1 / 30] * 60 + [1 / 240] * 60)])
    v = vid.Video("", 1, 1, pts, 240)
    assert any("ramps" in w for w in vid.frame_times(v, 240).warnings)
    assert not vid.frame_times(vid.Video("", 1, 1, np.arange(181) / 240, 240), 240).warnings


def test_picking_frames_matches_reading_them(tmp_path):
    v = vid.open_video(synth.write(tmp_path / "v.mov", scene()))
    everything = list(vid.iter_frames(v.path))
    for wanted in ([40], [3, 20, 21, 59]):
        got = dict(vid.frames_at(v, wanted))
        assert sorted(got) == wanted and all(np.array_equal(got[i], everything[i]) for i in wanted)
