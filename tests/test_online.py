"""The copy on Streamlit Community Cloud, and keeping visitors' files apart."""
import asyncio
import copy
import io
import os
import subprocess
import sys
from pathlib import Path

import pytest
import streamlit as st
from starlette.datastructures import UploadFile
from streamlit.testing.v1 import AppTest

sys.path.insert(0, str(Path(__file__).parents[1]))
import online
import project
import synth
import tracker as tr
import video as vid

FOLDER = Path(__file__).parents[1]
NOTICE = ("Your video is sent to Streamlit's servers to be analyzed. This app doesn't keep it after your session ends. Avoid uploading videos that show "
          "people's faces. For private or long videos, [download the app](")


@pytest.fixture(autouse=True)
def as_at_home(monkeypatch):
    """The online version changes these for the whole app. They are put back after each test."""
    for name in ("timed", "THREADS", "MOST_READERS", "MOST_TABLES"):
        monkeypatch.setattr(vid, name, getattr(vid, name))
    monkeypatch.setattr(UploadFile, "read", UploadFile.read)
    threads = online.cv2.getNumThreads()
    online.visitors.clear()  # the app has one, but some tests make a second, which removes the folders of the first
    yield
    online.cv2.setNumThreads(threads)
    for path in list(vid._readers):
        vid._close_reader(path)


def page(monkeypatch, at_home=False):
    monkeypatch.setenv("LAUNCHLAB_ONLINE", "0" if at_home else "1")
    at = AppTest.from_file(str(FOLDER / "app.py"), default_timeout=90).run()
    assert not at.exception
    return at


def small(path, **kw):
    return synth.write(path, synth.Scene([synth.Ball(0.1, 25, 40)], 60, 1.0, size=(640, 360), ppi=3), **kw)


def test_online_says_where_the_video_goes(monkeypatch):
    at = page(monkeypatch)
    assert at.info[0].value.startswith(NOTICE) and at.info[0].value.endswith(") and run it on your own computer.")
    assert not [e for e in at.expander if "This Computer" in e.label]
    assert not [x for x in at.caption if "stays on this computer" in x.value]


def test_at_home_nothing_about_servers(monkeypatch):
    at = page(monkeypatch, at_home=True)
    assert not [x for x in [*at.info, *at.caption] if "Streamlit's servers" in x.value]
    assert [x for x in at.caption if "stays on this computer" in x.value]


def test_knows_where_it_runs(monkeypatch):
    monkeypatch.delenv("LAUNCHLAB_ONLINE", raising=False)
    address = []
    monkeypatch.setattr(st, "get_option", lambda name: address[0])
    for system, where, expected in (("linux", None, True), ("linux", "0.0.0.0", True), ("linux", "localhost", False), ("darwin", None, False), ("win32", None, False)):
        address[:] = [where]
        monkeypatch.setattr(sys, "platform", system)
        assert online.is_online() == expected


def test_settings_for_the_server():
    """2 GB at home, however the app is started. An address in the file could make the app unreachable online."""
    import tomllib
    server = tomllib.loads((FOLDER / ".streamlit/config.toml").read_text(encoding="utf-8"))["server"]
    assert server["maxUploadSize"] == 2048 and "address" not in server and "port" not in server
    start = (FOLDER / "start.py").read_text(encoding="utf-8")
    assert '"--server.address", "localhost"' in start and "maxUploadSize" not in start


@pytest.mark.parametrize("at_home,limit", [(True, "2 GB"), (False, "400 MB")])
def test_the_limit_is_only_lower_online(monkeypatch, at_home, limit):
    monkeypatch.setitem(online.config._config_options, "server.maxUploadSize", copy.deepcopy(online.config._config_options["server.maxUploadSize"]))
    online.config.set_option("server.maxUploadSize", 2048)
    page(monkeypatch, at_home)
    assert online.upload_limit() == limit


def test_everything_names_the_same_limit(monkeypatch):
    assert online.VIDEO_MB == 400
    assert [x for x in page(monkeypatch).caption if "up to 400 MB, which is about 50 seconds at 240 fps" in x.value]
    assert "up to 400 MB,** which is about 50 seconds at 240 fps" in (FOLDER / "README.md").read_text(encoding="utf-8")
    assert online.TOO_LARGE == ("This video is too large for the online version. Trim it to just the launches, or download the app to use videos up to 2 GB.")


@pytest.fixture
def small_server():
    vid.THREADS, vid.MOST_READERS = 2, 3


@pytest.mark.parametrize("codec", ["hevc", "h264", "mjpeg"])
def test_the_open_reader_gives_the_same_frames(tmp_path, codec):
    path = str(small(tmp_path / "a.mov", codec=codec))
    video = vid.open_video(path)
    places = [0, 40, 7, 59, 1, 30]
    right = [vid.read_frames(video, i, 2) for i in places] + list(vid.bursts(video, [30, 5], 3, 2))
    vid.THREADS, vid.MOST_READERS = 2, 3
    again = vid.open_video(path)
    assert (again.pts == video.pts).all() and path in vid._readers
    got = [vid.read_frames(again, i, 2) for i in places] + list(vid.bursts(again, [30, 5], 3, 2))
    assert all(len(a) == len(b) and all((x == y).all() for x, y in zip(a, b)) for a, b in zip(right, got))
    vid.forget(str(tmp_path))
    assert not vid._readers


def test_a_reader_in_use_is_not_shared_and_closes_afterward(tmp_path, small_server):
    path = str(small(tmp_path / "a.mov"))
    video = vid.open_video(path)
    first = vid.stream_frames(video, 0, 3)
    next(first)
    assert (vid.read_frames(video, 20)[0] == vid.read_frames(video, 20)[0]).all()  # with readers of their own
    kept = vid._readers[path][0]
    vid.forget(path)
    assert kept.isOpened()  # somebody is still reading
    assert len(list(first)) == 2
    assert not kept.isOpened()


def test_only_the_last_videos_stay_open(tmp_path, small_server):
    for i in range(5):
        vid.open_video(str(small(tmp_path / f"{i}.mov")))
    assert len(vid._readers) == vid.MOST_READERS


def test_at_home_nothing_stays_open(tmp_path):
    vid.open_video(str(small(tmp_path / "a.mov")))
    assert vid.THREADS is None and not vid._readers


def test_converting_says_how_far_it_is(tmp_path):
    shares = []
    out = vid.convert(str(small(tmp_path / "a.mov")), str(tmp_path), shares.append)
    assert shares and shares == sorted(shares) and shares[-1] <= 1 and vid.open_video(out).frames == 60


def test_a_video_goes_to_the_disk_and_other_files_do_not(tmp_path):
    online._keep_videos_out_of_memory()
    video, other = (asyncio.run(UploadFile(io.BytesIO(b"contents"), filename=n).read()) for n in ("A.MOV", "a.launchlab"))
    assert other == b"contents"
    assert video.size == 8 and len(video) == 0 and Path(video.path).read_bytes() == b"contents"
    manager = type("Manager", (), {"get_files": lambda self, session, ids: [type("File", (), {"data": video})()]})()
    upload = type("Upload", (), {"file_id": "1"})()
    assert online.take_upload(manager, "a", upload, str(tmp_path / "b.mov")) and (tmp_path / "b.mov").read_bytes() == b"contents"
    second = asyncio.run(UploadFile(io.BytesIO(b"contents"), filename="a.mp4").read())
    path = second.path
    del second  # cancelled, or the page was closed
    assert not Path(path).exists()


@pytest.mark.parametrize("files,cores,threads", [({"/sys/fs/cgroup/cpu.max": [50000, 100000]}, 0.5, 1), ({"/sys/fs/cgroup/cpu.max": [800000, 100000]}, 8, 2),
                                                 ({"/sys/fs/cgroup/cpu.max": [None, 100000]}, None, 2), ({}, None, 2),
                                                 ({"/sys/fs/cgroup/cpu/cpu.cfs_quota_us": [150000], "/sys/fs/cgroup/cpu/cpu.cfs_period_us": [100000]}, 1.5, 2)])
def test_uses_only_the_cores_it_gets(monkeypatch, files, cores, threads):
    monkeypatch.setattr(online.cv2, "setNumThreads", lambda n: None)
    monkeypatch.setattr(online, "_first_number", lambda *names: next((files[n] for n in names if n in files), None))
    online.limit_processor()
    assert online.cores_allowed() == cores and vid.THREADS == threads


def test_suggestions_wait_for_their_step(monkeypatch):
    at = page(monkeypatch)
    next(b for b in at.button if b.label == "Try an Example").click().run()
    calls = []
    monkeypatch.setattr(vid, "get_ready", lambda video: calls.append(video))
    for step, expected in ((2, False), (4, True)):
        at.session_state["step"] = step
        calls.clear()
        at.run()
        assert bool(calls) == expected


def test_at_home_other_computers_are_turned_away(monkeypatch):
    monkeypatch.setattr(type(st.context), "ip_address", property(lambda self: "192.168.1.20"))
    at = page(monkeypatch, at_home=True)
    assert "private" in at.info[0].value and not at.button
    assert page(monkeypatch).button  # online, everyone can use it


class Worker:
    stopped = False

    def stop(self):
        self.stopped = True


def test_a_closed_page_is_removed_and_others_stay(monkeypatch):
    open_pages, ended, worker = {"a", "b"}, [], Worker()
    monkeypatch.setattr(online, "exists", lambda: True)
    monkeypatch.setattr(online, "get_instance", lambda: type("Runtime", (), {"is_active_session": lambda self, s: s in open_pages})())
    monkeypatch.setattr(online, "_end_session", lambda runtime, s: ended.append(s))
    v = online.Visitors()
    clock = [online.time.monotonic()]
    monkeypatch.setattr(online.time, "monotonic", lambda: clock[0])
    a, b = Path(v.folder("a")), Path(v.folder("b"))
    assert a != b and v.folder("a") == str(a)
    (a / "clip.mov").write_bytes(b"1"), (b / "clip.mov").write_bytes(b"2")
    v.add_worker("a", worker)
    vid._plans[str(a / "clip.mov")] = None
    open_pages.remove("a")
    clock[0] += online.CLOSED_FOR - 1
    v.look()
    assert a.exists() and not ended  # it may only have lost its connection for a moment
    clock[0] += 2
    v.look()
    assert not a.exists() and ended == ["a"] and worker.stopped and str(a / "clip.mov") not in vid._plans
    assert (b / "clip.mov").read_bytes() == b"2"


def test_leftovers_of_a_crash_are_removed_but_not_those_of_running_apps(tmp_path, monkeypatch):
    monkeypatch.setattr(online.tempfile, "tempdir", str(tmp_path))
    gone = subprocess.Popen([sys.executable, "-c", ""])
    gone.wait()
    crashed, running, older = (tmp_path / n for n in (f"launchlab_{gone.pid}_abcdefgh", f"launchlab_{os.getppid()}_abcdefgh", "launchlab_1234_bcd"))
    for folder in (crashed, running, older):
        folder.mkdir()
    online.Visitors()
    assert running.exists() and older.exists() and (os.name == "nt" or not crashed.exists())


@pytest.mark.parametrize("name,codec", [("a.mov", "hevc"), ("a.mp4", "h264"), ("a.m4v", "h264"), ("a.avi", "mjpeg"), ("a.mkv", "hevc")])
def test_recognizes_real_videos(tmp_path, name, codec):
    assert online.looks_like_video(small(tmp_path / name, codec=codec))


def test_refuses_a_playlist_that_is_named_like_a_video(tmp_path):
    (tmp_path / "a.mp4").write_text("#EXTM3U\n#EXTINF:1,\nfile:///etc/passwd\n")
    (tmp_path / "b.mov").write_bytes(b"")
    assert not online.looks_like_video(tmp_path / "a.mp4") and not online.looks_like_video(tmp_path / "b.mov")


def test_a_converted_copy_is_deleted_if_it_is_no_use(tmp_path, monkeypatch):
    path = small(tmp_path / "a.mov")
    made = tmp_path / "made"
    made.mkdir()
    monkeypatch.setattr(vid, "_can_decode", lambda p: str(p) != str(path))
    monkeypatch.setattr(vid, "_typical_fps", lambda pts: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        vid.open_video(str(path), str(made))
    assert not list(made.iterdir())


def test_a_project_that_unpacks_to_too_much_is_refused():
    raw = (FOLDER / "example/example.launchlab").read_bytes()
    assert project.load(raw)["state"]
    with pytest.raises(project.ProjectError, match="too large"):
        project.load(raw, 1000)


def test_a_failure_while_tracking_deletes_the_copy_and_keeps_the_settings(monkeypatch):
    at = page(monkeypatch)
    next(b for b in at.button if b.label == "Try an Example").click().run()
    copy = Path(online.visitors().folder("test session id")) / "copy.mp4"
    copy.write_bytes((FOLDER / "example/example.mp4").read_bytes())
    at.session_state["video"] = vid.open_video(str(copy))
    at.session_state["owned"] = [str(copy)]
    at.session_state["step"] = 4
    at.session_state["h"] = (21, 41)  # other settings, so that it has to read the video
    at.run()
    shots, distance = len(at.session_state["detections"]), at.session_state["inches"]

    def fail(*a, **k):
        raise ValueError("broken frame")

    monkeypatch.setattr(tr, "detect_video", fail)
    at.button(key="track").click().run()
    assert not at.exception and not copy.exists()
    assert [e for e in at.error if "deleted its copy" in e.value]
    assert at.session_state["video"].path == "" and at.session_state["owned"] == []
    assert at.session_state["inches"] == distance and len(at.session_state["detections"]) == shots
    assert at.button(key="track").disabled
