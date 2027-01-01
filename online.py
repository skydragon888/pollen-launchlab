"""What is different when the app runs on Streamlit Community Cloud, and how each visitor's files are kept apart and deleted.

Every open page is one session with its own folder. Its video and temporary files are only there. Once the page has been closed for
CLOSED_FOR seconds, the whole session is removed: folder, results and pictures. This works the same on the user's own computer.

It also writes a timing log, only online. The log has no video names, no addresses and nothing else about a person.
"""
from __future__ import annotations

import ctypes
import gc
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import weakref
from contextlib import contextmanager
from pathlib import Path

import cv2
import streamlit as st
from streamlit import config
from streamlit.runtime import exists, get_instance
from streamlit.runtime.scriptrunner import get_script_run_ctx

import video as vid

VIDEO_MB = 400  # most for an upload online. At home, the limit is in .streamlit/config.toml
VIDEO_SECONDS = VIDEO_MB // 8  # about how long a clip of that size is at 240 fps
TOO_LARGE = "This video is too large for the online version. Trim it to just the launches, or download the app to use videos up to 2 GB."
VIDEO_TYPES = ("mov", "mp4", "m4v", "avi", "mkv")
MOST_CORES = 2  # Streamlit's servers give an app at most this many, whatever the computer has
PROJECT_MB, UNPACKED = 50, 300 << 20  # most for a project file online. Real ones have about 10 MB
CLOSED_FOR = 105  # seconds. A page whose connection drops can come back for 120, and Streamlit then only forgets it without cleaning up
LOOK_EVERY = 5
LOOPBACK = ("localhost", "127.0.0.1", "::1", "::ffff:127.0.0.1")
_NAME = re.compile(r"launchlab_(\d+)_[a-z0-9_]{8}")


def is_online() -> bool:
    """Whether this is the copy on Streamlit's servers. Those run Linux, and the start files of this app always give an address."""
    forced = os.environ.get("LAUNCHLAB_ONLINE")
    if forced is not None:
        return forced == "1"
    return sys.platform.startswith("linux") and st.get_option("server.address") not in LOOPBACK


def from_another_computer() -> bool:
    """Whether the browser is on another computer, while nobody chose to share the app by giving it an address."""
    visitor = st.context.ip_address
    return st.get_option("server.address") is None and isinstance(visitor, str) and visitor not in LOOPBACK


def lower_limit() -> None:
    """Make the server itself refuse large files, and not only the page. Only for the copy online."""
    if config.get_option("server.maxUploadSize") > VIDEO_MB:
        config.set_option("server.maxUploadSize", VIDEO_MB)


_labels = {}  # a made-up number for each open page, so that the log can tell them apart


def limit_processor() -> None:
    """Use as many threads as the server really gives the app cores. OpenCV and FFmpeg would start one for each core of the whole computer."""
    vid.THREADS, vid.MOST_READERS, vid.MOST_TABLES = max(1, min(MOST_CORES, math.ceil(cores_allowed() or MOST_CORES))), 3, 2
    cv2.setNumThreads(vid.THREADS)


def cores_allowed():
    """How many cores' worth of time the server gives the app, or None if it does not tell."""
    if quota := _first_number("/sys/fs/cgroup/cpu.max"):
        return quota[0] / quota[1] if quota[0] else None
    quota, period = (_first_number(f"/sys/fs/cgroup/cpu/cpu.cfs_{n}_us") for n in ("quota", "period"))
    return quota[0] / period[0] if quota and period and quota[0] > 0 else None


def log(part, seconds=None, processor=None, **facts) -> None:
    """One line in the log: when, which page (a number made up for it), what, how long, and the memory in use."""
    ctx = get_script_run_ctx(suppress_warning=True)
    page = f" | page {_labels.setdefault(ctx.session_id, uuid.uuid4().hex[:4])}" if ctx else ""
    words = [f"{k.replace('_', ' ')} {v}" for k, v in facts.items()]
    if seconds is not None:
        words.insert(0, f"{seconds:.1f} s" + ("" if processor is None else f" (processor {processor:.1f} s)"))
    print(f"LAUNCHLAB {time.strftime('%H:%M:%S')}{page} | {part} | " + ", ".join([*words, f"memory {memory_mb():.0f} MB"]), flush=True)


def _processor():
    t = os.times()
    return t.user + t.system + t.children_user + t.children_system


@contextmanager
def timed(part, **facts):
    began, busy = time.monotonic(), _processor()
    try:
        yield
    finally:
        log(part, time.monotonic() - began, _processor() - busy, **facts)


def _first_number(*files):
    """The first number in the first of these files that exists, or None. "max" means no limit."""
    for file in files:
        try:
            words = Path(file).read_text(encoding="utf-8").split()
            return [None if w == "max" else int(w) for w in words]
        except (OSError, ValueError):
            continue
    return None


def memory_mb() -> float:
    """Memory that the whole app uses now, FFmpeg included if the server tells."""
    if now := _first_number("/sys/fs/cgroup/memory.current", "/sys/fs/cgroup/memory/memory.usage_in_bytes"):
        return now[0] / 2 ** 20
    done = subprocess.run(["ps", "-o", "rss=", "-p", str(os.getpid())], capture_output=True, text=True)
    return int(done.stdout or 0) / 1024


def memory_limit_mb():
    most = _first_number("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes")
    return most[0] / 2 ** 20 if most and most[0] and most[0] < 1 << 45 else None


def watch_uploads(manager) -> None:
    """Time how long Streamlit takes to receive a file: from giving the browser an address for it until the whole file is there."""
    if getattr(manager, "launchlab", False):
        return
    manager.launchlab, asked, give, add = True, {}, manager.get_upload_urls, manager.add_file
    _keep_videos_out_of_memory()

    def get_upload_urls(session_id, names):
        out = give(session_id, names)
        asked.update({u.file_id: (time.monotonic(), _processor()) for u in out})
        log("Receiving the file: Started")
        return out

    def add_file(session_id, file):
        add(session_id, file)
        began, busy = asked.pop(file.file_id, (time.monotonic(), _processor()))
        seconds, size = time.monotonic() - began, getattr(file.data, "size", len(file.data))
        log("Receiving the file", seconds, _processor() - busy, size=f"{size / 1e6:.0f} MB", speed=f"{size * 8e-6 / max(seconds, 0.01):.0f} Mbps")

    manager.get_upload_urls, manager.add_file = get_upload_urls, add_file


class OnDisk(bytes):
    """Stands for the contents of an upload that is in a file. The file is deleted with it, unless it was moved away."""
    path, size = "", 0

    def __del__(self):
        try:
            os.remove(self.path)
        except OSError:
            pass


def _keep_videos_out_of_memory():
    """Streamlit receives a file on the disk, but then reads all of it into memory. Videos go to a file of their own instead.

    If a later Streamlit does this differently, uploads still work, only with more memory. See open_upload in app.py.
    """
    try:
        from starlette.concurrency import run_in_threadpool
        from starlette.datastructures import UploadFile
    except ImportError:
        return
    read, folder = UploadFile.read, visitors().base

    def save(source):
        data = OnDisk()
        handle, data.path = tempfile.mkstemp(dir=folder)
        with os.fdopen(handle, "wb") as f:
            source.seek(0)
            shutil.copyfileobj(source, f, 1 << 20)
            data.size = f.tell()
        return data

    async def read_or_save(self, size=-1):
        if size == -1 and (self.filename or "").lower().endswith(tuple("." + t for t in VIDEO_TYPES)):
            return await run_in_threadpool(save, self.file)
        return await read(self, size)

    UploadFile.read = read_or_save


def take_upload(manager, session, upload, path) -> bool:
    """Move an upload that is already on the disk to `path`. False if it is in memory."""
    found = manager.get_files(session, [upload.file_id])
    if not found or not isinstance(found[0].data, OnDisk):
        return False
    os.replace(found[0].data.path, path)
    return True


def upload_limit() -> str:
    """The most that the server takes for one file, in words."""
    mb = st.get_option("server.maxUploadSize")
    return f"{mb / 1024:g} GB" if mb >= 1024 else f"{mb} MB"


def looks_like_video(path) -> bool:
    """Whether a file starts like one of the supported kinds. FFmpeg also follows playlists, which could point at other files."""
    with open(path, "rb") as f:
        start = f.read(12)
    return (start[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip", b"pnot") or start[:4] == b"\x1aE\xdf\xa3"
            or start[:4] == b"RIFF" and start[8:] == b"AVI ")


class Visitors:
    """The folders of all open pages, and a thread that removes what belongs to closed ones."""

    def __init__(self):
        self.base = Path(tempfile.mkdtemp(prefix=f"launchlab_{os.getpid()}_"))
        self._lock, self._pages = threading.Lock(), {}  # session: [folder, when it was last open, its background workers]
        weakref.finalize(self, shutil.rmtree, str(self.base), True)  # also when the app stops
        _remove_leftovers(self.base)
        if is_online():
            _log_start()
        threading.Thread(target=self._watch, daemon=True).start()

    def _page(self, session):
        with self._lock:
            if session not in self._pages:
                self._pages[session] = [Path(tempfile.mkdtemp(dir=self.base)), time.monotonic(), weakref.WeakSet()]
            return self._pages[session]

    def folder(self, session) -> str:
        return str(self._page(session)[0])

    def add_worker(self, session, worker) -> None:
        self._page(session)[2].add(worker)

    def _watch(self):
        while True:
            time.sleep(LOOK_EVERY)
            try:
                self.look()
            except Exception as e:  # one problem must not stop the cleaning
                print(f"Cleaning up failed: {type(e).__name__}", flush=True)

    def look(self) -> None:
        """Remove every page that has been closed for long enough."""
        if not exists():
            return
        runtime, now = get_instance(), time.monotonic()
        with self._lock:
            for session, page in self._pages.items():
                if runtime.is_active_session(session):
                    page[1] = now
            closed = [s for s, page in self._pages.items() if now - page[1] > CLOSED_FOR]
        for session in closed:
            _end_session(runtime, session)
            self.remove(session)
        if closed:
            give_memory_back()

    def remove(self, session) -> None:
        with self._lock:
            page = self._pages.pop(session, None)
        _labels.pop(session, None)
        if page:
            for worker in list(page[2]):
                worker.stop()
            vid.forget(str(page[0]))
            shutil.rmtree(page[0], ignore_errors=True)


def _log_start():
    """Says what the server gives the app. A second start within one server means that the app was restarted, or crashed."""
    note = Path(tempfile.gettempdir()) / "launchlab-starts.txt"
    try:
        starts = int(note.read_text()) + 1 if note.exists() else 1
        note.write_text(str(starts))
    except (OSError, ValueError):
        starts = "unknown"
    limit, killed = memory_limit_mb(), ""
    try:
        killed = Path("/sys/fs/cgroup/memory.events").read_text().split("oom_kill ")[1].split()[0]
    except (OSError, IndexError):
        pass
    log("App started", start_number=starts, cores_seen=os.cpu_count(), cores_allowed=cores_allowed() or "not told", threads=vid.THREADS or "all",
        memory_limit=f"{limit:.0f} MB" if limit else "not told", stopped_for_memory=killed or "not told")


def _end_session(runtime, session):
    """Make Streamlit drop the session with everything in it. It only does this on its own thread."""
    runtime._get_async_objs().eventloop.call_soon_threadsafe(runtime.close_session, session)


def give_memory_back():
    """Free what is no longer used right now, after something large was deleted."""
    gc.collect()
    if sys.platform.startswith("linux"):  # it otherwise keeps freed memory for itself
        try:
            ctypes.CDLL("libc.so.6").malloc_trim(0)
        except (OSError, AttributeError):
            pass


def _remove_leftovers(mine):
    """Folders of an app that crashed. Those of apps that still run stay."""
    if os.name == "nt":
        return
    for folder in mine.parent.glob("launchlab_*"):
        if (found := _NAME.fullmatch(folder.name)) and folder != mine:
            pid = int(found[1])
            try:
                if pid != os.getpid():
                    os.kill(pid, 0)  # only asks whether it runs
                    continue
            except ProcessLookupError:
                pass
            except OSError:
                continue
            shutil.rmtree(folder, ignore_errors=True)


@st.cache_resource(show_spinner=False)
def visitors() -> Visitors:
    return Visitors()


def my_folder() -> str:
    """Where this page keeps its files. No other page knows it."""
    return visitors().folder(get_script_run_ctx().session_id)


def my_worker(worker) -> None:
    """Stop this background work when the page is closed."""
    visitors().add_worker(get_script_run_ctx().session_id, worker)
