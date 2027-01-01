"""What is different when the app runs on Streamlit Community Cloud, and how each visitor's files are kept apart and deleted.

Every open page is one session with its own folder. Its video and temporary files are only there. Once the page has been closed for
CLOSED_FOR seconds, the whole session is removed: folder, results and pictures. This works the same on the user's own computer.

Receiving uploads and the timing log are in receiving.py.
"""
from __future__ import annotations

import ctypes
import gc
import math
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import weakref
from pathlib import Path

import cv2
import streamlit as st
from streamlit.runtime import exists, get_instance
from streamlit.runtime.scriptrunner import get_script_run_ctx

import receiving
import video as vid
from receiving import LOOPBACK, VIDEO_MB, OnDisk, cores_allowed

VIDEO_SECONDS = VIDEO_MB // 8  # about how long a clip of that size is at 240 fps
TOO_LARGE = "This video is too large for the online version. Trim it to just the launches, or download the app to use videos up to 2 GB."
MOST_CORES = 2  # Streamlit's servers give an app at most this many, whatever the computer has
PROJECT_MB, UNPACKED = 50, 300 << 20  # most for a project file online. Real ones have about 10 MB
CLOSED_FOR = 105  # seconds. A page whose connection drops can come back for 120, and Streamlit then only forgets it without cleaning up
LOOK_EVERY = 5
_NAME = re.compile(r"launchlab_(\d+)_[a-z0-9_]{8}")


def from_another_computer() -> bool:
    """Whether the browser is on another computer, while nobody chose to share the app by giving it an address."""
    visitor = st.context.ip_address
    return st.get_option("server.address") is None and isinstance(visitor, str) and visitor not in LOOPBACK


def limit_processor() -> None:
    """Use as many threads as the server really gives the app cores. OpenCV and FFmpeg would start one for each core of the whole computer."""
    vid.THREADS, vid.MOST_READERS, vid.MOST_TABLES = max(1, min(MOST_CORES, math.ceil(cores_allowed() or MOST_CORES))), 3, 2
    cv2.setNumThreads(vid.THREADS)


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
        receiving.forget(session)
        if page:
            for worker in list(page[2]):
                worker.stop()
            vid.forget(str(page[0]))
            shutil.rmtree(page[0], ignore_errors=True)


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
