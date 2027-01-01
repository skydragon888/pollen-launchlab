"""Receives uploads online, and writes the timing log. It loads nothing else of the app, so that the upload test can run without it.

The log has no video names, no addresses and nothing else about a person. At home, none of this is used.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import streamlit as st
from streamlit import config
from streamlit.runtime.scriptrunner import get_script_run_ctx

VIDEO_MB = 400  # most for an upload online. At home, the limit is in .streamlit/config.toml
VIDEO_TYPES = ("mov", "mp4", "m4v", "avi", "mkv")
LOOPBACK = ("localhost", "127.0.0.1", "::1", "::ffff:127.0.0.1")
MOST_MEMORY = 2700  # MB. What Streamlit Community Cloud says it gives at most, if the server itself does not tell
CLOSE = 0.8  # share of the memory limit where the log starts to warn
PIECE = 1 << 20

folder = None  # where videos go while they arrive. The app sets it, see online.py
plain = set()  # pages with the upload test. Streamlit receives their files without any change
received = {}  # file: seconds, MB and memory, for the upload test
_labels = {}  # a made-up number for each open page, so that the log can tell them apart
_asked = {}  # file: when the browser asked where to send it, and its page
_gather = ContextVar("gather", default=False)


def is_online() -> bool:
    """Whether this is the copy on Streamlit's servers. Those run Linux, and the start files of this app always give an address."""
    forced = os.environ.get("LAUNCHLAB_ONLINE")
    if forced is not None:
        return forced == "1"
    return sys.platform.startswith("linux") and st.get_option("server.address") not in LOOPBACK


def lower_limit() -> None:
    """Make the server itself refuse large files, and not only the page. Only for the copy online."""
    if config.get_option("server.maxUploadSize") > VIDEO_MB:
        config.set_option("server.maxUploadSize", VIDEO_MB)


# ------------------------------------------------------------------ the log
def log(part, seconds=None, processor=None, session=None, **facts) -> None:
    """One line in the log: when, which page (a number made up for it), what, how long, and the memory in use."""
    ctx = get_script_run_ctx(suppress_warning=True)
    session = session or (ctx and ctx.session_id)
    page = f" | page {_labels.setdefault(session, uuid.uuid4().hex[:4])}" if session else ""
    words = [f"{k.replace('_', ' ')} {v}" for k, v in facts.items()]
    if seconds is not None:
        words.insert(0, f"{seconds:.1f} s" + ("" if processor is None else f" (processor {processor:.1f} s)"))
    memory, now = memory_mb(), time.time()
    start = f"LAUNCHLAB {time.strftime('%H:%M:%S', time.localtime(now))}.{int(now * 10) % 10}{page} | "
    print(start + f"{part} | " + ", ".join([*words, f"memory {memory:.0f} MB"]), flush=True)
    if near_limit(memory):
        print(start + f"WARNING: Memory is close to the limit | {memory:.0f} of {memory_limit_mb() or MOST_MEMORY:.0f} MB", flush=True)


def near_limit(memory) -> bool:
    return memory > CLOSE * (memory_limit_mb() or MOST_MEMORY)


def processor():
    t = os.times()
    return t.user + t.system + t.children_user + t.children_system


@contextmanager
def timed(part, **facts):
    log(f"{part}: Started")
    began, busy = time.monotonic(), processor()
    try:
        yield
    finally:
        log(f"{part}: Ended", time.monotonic() - began, processor() - busy, **facts)


def first_number(*files):
    """The numbers in the first of these files that exists, or None. "max" means no limit."""
    for file in files:
        try:
            words = Path(file).read_text(encoding="utf-8").split()
            return [None if w == "max" else int(w) for w in words]
        except (OSError, ValueError):
            continue
    return None


def _named_number(name, *files):
    """The number after `name` in the first of these files that has it, or None."""
    for file in files:
        try:
            return next(int(line.split()[1]) for line in Path(file).read_text(encoding="utf-8").splitlines() if line.split()[:1] == [name])
        except (OSError, ValueError, IndexError, StopIteration):
            continue
    return None


def memory_mb() -> float:
    """Memory that the whole app uses now, FFmpeg included if the server tells. Parts of files that Linux only keeps at hand do not count."""
    if now := first_number("/sys/fs/cgroup/memory.current", "/sys/fs/cgroup/memory/memory.usage_in_bytes"):
        spare = (_named_number("inactive_file", "/sys/fs/cgroup/memory.stat")
                 or _named_number("total_inactive_file", "/sys/fs/cgroup/memory/memory.stat") or 0)
        return max(0, now[0] - spare) / 2 ** 20
    if kb := _named_number("VmRSS:", "/proc/self/status"):
        return kb / 1024
    try:
        done = subprocess.run(["ps", "-o", "rss=", "-p", str(os.getpid())], capture_output=True, text=True)
        return int(done.stdout or 0) / 1024
    except (OSError, ValueError):
        return 0


def memory_limit_mb():
    most = first_number("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes")
    return most[0] / 2 ** 20 if most and most[0] and most[0] < 1 << 45 else None


def cores_allowed():
    """How many cores' worth of time the server gives the app, or None if it does not tell."""
    if quota := first_number("/sys/fs/cgroup/cpu.max"):
        return quota[0] / quota[1] if quota[0] else None
    quota, period = (first_number(f"/sys/fs/cgroup/cpu/cpu.cfs_{n}_us") for n in ("quota", "period"))
    return quota[0] / period[0] if quota and period and quota[0] > 0 else None


def _held_back():
    """Seconds that the server made the app stand still because it had used up its processor time, or None if it does not tell."""
    if (us := _named_number("throttled_usec", "/sys/fs/cgroup/cpu.stat")) is not None:
        return us / 1e6
    ns = _named_number("throttled_time", "/sys/fs/cgroup/cpu/cpu.stat")
    return None if ns is None else ns / 1e9


def _log_start():
    """Says what the server gives the app. A second start within one server means that the app was restarted, or crashed."""
    note = Path(tempfile.gettempdir()) / "launchlab-starts.txt"
    try:
        starts = int(note.read_text()) + 1 if note.exists() else 1
        note.write_text(str(starts))
    except (OSError, ValueError):
        starts = "unknown"
    limit, killed, cores = memory_limit_mb(), _named_number("oom_kill", "/sys/fs/cgroup/memory.events"), cores_allowed()
    try:
        mounts = [line.split()[1:3] for line in Path("/proc/mounts").read_text(encoding="utf-8").splitlines()]
        here = os.path.realpath(tempfile.gettempdir()) + "/"
        kind = max((m for m in mounts if here.startswith(m[0].rstrip("/") + "/")), key=lambda m: len(m[0]))[1]
    except (OSError, ValueError, IndexError):
        kind = "not told"
    log("App started", start_number=starts, cores_seen=os.cpu_count(), cores_allowed=cores or "not told",
        memory_limit=f"{limit:.0f} MB" if limit else "not told", stopped_for_memory="not told" if killed is None else killed,
        temporary_files_on=kind, **{p: _version(p) for p in ("streamlit", "starlette", "uvicorn", "httptools")})


def _version(package):
    try:
        return version(package)
    except PackageNotFoundError:
        return "none"


# ---------------------------------------------------------------- receiving
def watch(manager) -> None:
    """Time how long a file takes to arrive: from giving the browser an address for it until the whole file is there."""
    if getattr(manager, "launchlab_watched", False):
        return
    manager.launchlab_watched, give, add = True, manager.get_upload_urls, manager.add_file
    _log_start()
    _change_receiving()

    def get_upload_urls(session_id, names):
        out = give(session_id, names)
        for u in out:
            _asked[u.file_id] = time.monotonic(), processor(), session_id
        log("Upload: File chosen, the browser starts sending", session=session_id)
        return out

    def add_file(session_id, file):
        add(session_id, file)
        began, busy, _ = _asked.pop(file.file_id, (time.monotonic(), processor(), None))
        seconds, mb = time.monotonic() - began, getattr(file.data, "size", len(file.data)) / 1e6
        if session_id in plain:
            received[file.file_id] = seconds, mb, memory_mb()
        log("Upload: The server has the whole file", seconds, processor() - busy, session_id, size=f"{mb:.0f} MB",
            speed=f"{mb * 8 / max(seconds, 0.01):.0f} Mbps")

    manager.get_upload_urls, manager.add_file = get_upload_urls, add_file


class OnDisk(bytes):
    """Stands for the contents of an upload that is in a file. The file is deleted with it, unless it was moved away."""
    path, size = "", 0

    def __del__(self):
        _remove(self.path)


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


class Gathered:
    """The file that an upload is written to. Streamlit's own way has two costs for a large video on a small server:

    - It starts a separate piece of work for each bit that arrives, often only 1 to 16 KB. This one collects 1 MB before it writes.
    - It reads the whole file into memory in the end. This one already is the file that the app opens, see OnDisk.
    """
    _max_size = 0

    def __init__(self, where):
        handle, self.path = tempfile.mkstemp(dir=where)
        self.file, self.waiting = os.fdopen(handle, "w+b", buffering=0), bytearray()

    @property
    def _rolled(self):
        """Starlette asks this to know whether the next step has to do with the disk. If so, the page does not wait for it."""
        return len(self.waiting) >= PIECE

    def _write_out(self):
        left = memoryview(bytes(self.waiting))
        self.waiting.clear()
        while left:
            left = left[self.file.write(left):]

    def write(self, data):
        if self._rolled:
            self._write_out()
        self.waiting += data
        return len(data)

    def tell(self):
        return self.file.tell() + len(self.waiting)

    def seek(self, place, whence=0):
        self._write_out()
        return self.file.seek(place, whence)

    def read(self, size=-1):
        self._write_out()
        return self.file.read(size)

    def take(self) -> OnDisk:
        self._write_out()
        data = OnDisk()
        data.size = os.fstat(self.file.fileno()).st_size
        self.file.close()
        data.path, self.path = self.path, ""
        return data

    def close(self):
        self.file.close()
        _remove(self.path)


def _change_receiving():
    """Put Gathered in the place of Streamlit's temporary file, and log how a file arrives.

    If a later version does this differently, uploads still work, only with more memory and time. See open_upload in app.py.
    """
    try:
        from starlette import formparsers
        from starlette.datastructures import UploadFile
        from starlette.requests import Request
        usual, read, form = formparsers.SpooledTemporaryFile, UploadFile.read, Request._get_form
    except (ImportError, AttributeError):
        log("Upload: This version of Streamlit receives files in its own way")
        return
    if getattr(form, "launchlab", False):
        return

    def temporary(*args, **kw):
        return Gathered(folder) if _gather.get() and folder else usual(*args, **kw)

    async def read_or_take(self, size=-1):
        if size == -1 and isinstance(self.file, Gathered) and (self.filename or "").lower().endswith(tuple("." + t for t in VIDEO_TYPES)):
            return self.file.take()
        return await read(self, size)

    async def watched_form(self, **kw):
        where = self.scope.get("path_params", {})
        if "file_id" in where and "session_id" in where:
            _gather.set(where["session_id"] not in plain)
            self._receive = _watched(self._receive, where["file_id"], self.headers.get("content-length"))
        return await form(self, **kw)

    watched_form.launchlab = True
    formparsers.SpooledTemporaryFile, UploadFile.read, Request._get_form = temporary, read_or_take, watched_form


def _watched(receive, file_id, length):
    """Log when the first part of a file reaches the app, and each quarter after that. "Waiting for data" is the time in which the app
    had nothing to do, because nothing had arrived. If that is nearly all of it, the connection is the slow part, and not the app."""
    asked, _, session = _asked.get(file_id, (time.monotonic(), 0, None))
    total = int(length) if (length or "").isdigit() else 0
    came = pieces = quarter = 0
    began, busy, held, waited = time.monotonic(), processor(), _held_back(), 0.0
    if total > PIECE:
        log("Upload: The first part reached the app", began - asked, session=session)

    async def receive_and_count():
        nonlocal came, pieces, quarter, waited
        before = time.monotonic()
        message = await receive()
        now = time.monotonic()
        waited += now - before
        if size := len(message.get("body", b"")):
            came, pieces = came + size, pieces + 1
            if total > PIECE and came * 4 >= total * (quarter + 1):
                quarter = came * 4 // total
                log(f"Upload: {quarter * 25}% reached the app", now - began, processor() - busy, session, speed=f"{came * 8e-6 / max(now - began, 0.01):.0f} Mbps",
                    waiting_for_data=f"{waited:.1f} s", held_back="not told" if held is None else f"{(_held_back() or held) - held:.1f} s",
                    average_piece=f"{came / pieces / 1024:.0f} KB")
        return message

    return receive_and_count


def forget(session) -> None:
    """Nothing about a closed page stays."""
    _labels.pop(session, None)
    plain.discard(session)
    for file_id in [f for f, asked in list(_asked.items()) if asked[2] == session]:
        _asked.pop(file_id, None)
