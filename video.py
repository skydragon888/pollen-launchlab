"""Video decoding, frame timing and format conversion (no UI code).

All pixel coordinates in this project refer to the *working* frame: the upright
video frame scaled so its longest side is at most MAX_SIDE.
"""
from __future__ import annotations

import hashlib
import os
import queue
import re
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field

import cv2
import imageio_ffmpeg
import numpy as np

MAX_SIDE = 1280
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()


class VideoError(ValueError):
    pass


def timed(part, **facts):
    """Online, the app puts its timing log here (see receiving.py). At home, this does nothing."""
    return nullcontext()


def note(words):
    """The same for a line without a time."""


# Only online, see online.limit_processor(). A small server has many cores that the app may not use, and one thread for each makes it slower.
THREADS = None       # most threads for reading a video. None: as many as the computer has cores
MOST_READERS = 0     # how many videos stay open for reading. Opening one takes a small server seconds, mostly to get ready for phone colors
_readers, _opening = {}, threading.Lock()  # path: [reader, its lock, whether its file is gone]


def _threads() -> list:
    return [] if THREADS is None else ["-threads", str(THREADS), "-filter_threads", str(THREADS)]


def fingerprint(path):
    """Tells videos apart by their contents, so that a renamed or moved copy is still the same video."""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        parts = f.read(1 << 20)
        f.seek(max(0, size - (1 << 20)))
        parts += f.read()
    return f"{size}-{hashlib.sha256(parts).hexdigest()[:24]}"


def _typical_fps(pts: np.ndarray) -> float:
    """Normal frame rate, ignoring gaps. Averages out coarse (e.g. MKV) timestamps."""
    dt = np.diff(pts)
    mid = np.median(dt)
    return float(1 / dt[np.abs(dt - mid) <= max(0.25 * mid, 0.0012)].mean())


@dataclass
class Video:
    path: str                 # file that OpenCV reads (converted if necessary)
    width: int                # upright size of the original frames
    height: int
    pts: np.ndarray           # file timestamp of each frame, seconds from frame 1
    fps: float                # typical playback rate, from the median frame interval
    converted: bool = False
    slowmo_tag: bool = False  # the phone's own slow-motion marker is in the metadata
    tagged_fps: float | None = None  # capture rate recorded in the metadata, if any
    notes: list[str] = field(default_factory=list)

    @property
    def frames(self) -> int:
        return len(self.pts)

    @property
    def scale(self) -> float:
        return min(1.0, MAX_SIDE / max(self.width, self.height))


def to_working(frame: np.ndarray) -> np.ndarray:
    h, w = frame.shape[:2]
    scale = MAX_SIDE / max(h, w)
    if scale >= 1:
        return frame
    return cv2.resize(frame, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA)


def _capture(path: str) -> cv2.VideoCapture:
    cap = cv2.VideoCapture(path, cv2.CAP_FFMPEG, [] if THREADS is None else [cv2.CAP_PROP_N_THREADS, THREADS])
    cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)  # honour the phone's rotation flag
    return cap


@contextmanager
def _reading(path: str):
    """A reader that is at the start of a video. Online, it stays open for the next time."""
    kept = _kept_reader(path) if MOST_READERS else None
    if kept:
        try:
            kept[0].set(cv2.CAP_PROP_POS_FRAMES, 0)
            yield kept[0]
        finally:
            if kept[2]:
                kept[0].release()
            kept[1].release()
        return
    cap = _capture(path)
    try:
        yield cap
    finally:
        cap.release()


def _kept_reader(path):
    """The open reader of a video, locked, or None if it is in use or cannot go back to the start."""
    with _opening:
        if path not in _readers:
            cap = _capture(path)
            start = cap.get(cv2.CAP_PROP_POS_MSEC) if cap.grab() else None
            again = cap.set(cv2.CAP_PROP_POS_FRAMES, 0) and cap.grab()
            if start is None or not again or cap.get(cv2.CAP_PROP_POS_MSEC) != start:
                cap.release()
                return None
            while len(_readers) >= MOST_READERS:
                _close_reader(next(iter(_readers)))
            _readers[path] = [cap, threading.Lock(), False]
        kept = _readers[path]
        return kept if kept[1].acquire(blocking=False) else None


def _close_reader(path):
    kept = _readers.pop(path)
    kept[2] = True  # if it is in use, it is closed right after that
    if kept[1].acquire(blocking=False):
        kept[0].release()
        kept[1].release()


def _can_decode(path: str) -> bool:
    with _reading(path) as cap:
        return all(cap.read()[0] for _ in range(2))


def convert(path: str, folder: str | None = None, tell=None) -> str:
    """Re-encode to H.264, keeping every frame and its timestamp. `tell(share)` hears how much is done, from 0 to 1."""
    fd, out = tempfile.mkstemp(prefix="wiffle_", suffix=".mp4", dir=folder)
    os.close(fd)
    command = [FFMPEG, "-y", "-v", "error", *_threads(), "-i", path, "-map", "0:v:0", "-an", "-fps_mode", "passthrough",
               "-c:v", "libx264", "-crf", "14", "-preset", "veryfast", "-pix_fmt", "yuv420p",
               "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", *_threads()[:2], out]
    result = _run_and_tell(command, _seconds(path), tell) if tell else subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace")
    if result.returncode or not _can_decode(out):
        os.remove(out)
        last = (result.stderr.strip().splitlines() or ["no readable video stream"])[-1]
        raise VideoError(f"This file could not be decoded, even by FFmpeg ({last}).")
    return out


def _seconds(path) -> float:
    about = subprocess.run([FFMPEG, "-hide_banner", "-i", path], capture_output=True, encoding="utf-8", errors="replace").stderr
    found = re.search(r"Duration: (\d+):(\d+):([\d.]+)", about)
    return int(found[1]) * 3600 + int(found[2]) * 60 + float(found[3]) if found else 0.0


def _run_and_tell(command, seconds, tell):
    """Run FFmpeg and pass on how far it is."""
    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as said:
        with subprocess.Popen([command[0], "-progress", "pipe:1", *command[1:]], stdout=subprocess.PIPE, stderr=said, encoding="utf-8", errors="replace") as proc:
            try:
                for line in proc.stdout:
                    if seconds and (found := re.match(r"out_time_us=(\d+)", line)):
                        tell(min(1.0, int(found[1]) / 1e6 / seconds))
            except BaseException:  # the page was closed or clicked
                proc.kill()
                raise
        said.seek(0)
        return subprocess.CompletedProcess(command, proc.returncode, "", said.read())


def packet_times(path: str) -> np.ndarray:
    """Timestamps of all video frames, read without decoding the pictures."""
    text = subprocess.run([FFMPEG, "-v", "error", "-i", path, "-map", "0:v:0", "-c", "copy", "-copyts",
                           "-f", "framecrc", "-"], capture_output=True, encoding="utf-8", errors="replace").stdout
    base = re.search(r"#tb 0: (\d+)/(\d+)", text)
    if not base:
        return np.array([])
    ticks = [int(line.split(",")[2]) for line in text.splitlines() if line and line[0] != "#"]
    t = np.sort(np.array(ticks, float)) * int(base[1]) / int(base[2])
    return t - t[0] if len(t) else t


def _decoded_times(path: str) -> np.ndarray:
    cap, t = _capture(path), []
    try:
        while cap.grab():
            t.append(cap.get(cv2.CAP_PROP_POS_MSEC) / 1000)
    finally:
        cap.release()
    return np.array(t) - t[0] if t else np.array([])


def open_video(path: str, folder: str | None = None, tell=None) -> Video:
    """Read a video's basic facts. A converted copy, if one is needed, goes in `folder`.

    `tell(share, words)` hears what is going on, and how much is done, from 0 to 1.
    """
    tell = tell or (lambda share, words: None)
    tell(0.0, "Reading the first frame")
    with timed("Checking: Can it be read"):
        readable = _can_decode(path)
    if readable:
        return _facts(path, path, tell)
    forget(path)
    with timed("Converting"):
        copy = convert(path, folder, lambda share: tell(0.9 * share, "Converting it to a format that can be read")) if MOST_READERS else convert(path, folder)
    try:
        return _facts(copy, path, tell)
    except BaseException:
        forget(copy)
        os.remove(copy)
        raise


def _facts(path: str, source: str, tell) -> Video:
    with timed("Checking: First frame"), _reading(path) as cap:
        frame = cap.read()[1]
        count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    tell(0.9, "Checking the time of every frame")
    with timed("Checking: Time of every frame"):
        pts = packet_times(path)
    # Edit lists can hide packets. If the two counts disagree, decode to be sure.
    if len(pts) < 2 or abs(len(pts) - count) > 0 or np.any(np.diff(pts) <= 0):
        with timed("Checking: Time of every frame, by reading all of them"):
            pts = _decoded_times(path)
    if len(pts) < 2:
        raise VideoError("This file has fewer than two video frames.")
    if np.any(np.diff(pts) <= 0):  # broken timestamps: fall back to a constant rate
        pts = np.arange(len(pts)) * max(pts[-1], 1e-3) / (len(pts) - 1)
    meta = subprocess.run([FFMPEG, "-hide_banner", "-i", source], capture_output=True, encoding="utf-8", errors="replace").stderr
    tagged = re.search(r"com\.android\.capture\.fps\s*:\s*([\d.]+)", meta)
    h, w = frame.shape[:2]
    return Video(path, w, h, pts, _typical_fps(pts), path != source,
                 bool(re.search(r"slo-?mo|slow.?motion", meta, re.I)),
                 float(tagged[1]) if tagged else None)


def iter_frames(path: str):
    cap = _capture(path)
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                return
            yield to_working(frame)
    finally:
        cap.release()


# ------------------------------------------------------------- fast reading
# OpenCV turns phone colors into normal ones on one core, which takes most of the time of reading a video. FFmpeg does it
# many times faster and can use the computer's built-in decoder, but its colors differ. So OpenCV translates a small chart
# of colors once, and that table gives FFmpeg's frames the same colors that the rest of the app sees.
STEP = 5             # the chart has every 5th level of each color
CELLS = 255 // STEP + 1
PATCH = 12           # pixels of the chart for each color
MOST_TABLES = 3      # each takes 50 MB, and most phones need one or two
KEY_AHEAD = 0.15     # seconds, see key_bursts
CLOSE = 3.0          # the most that a fast frame may differ from OpenCV's (average, 0 to 255)
_plans, _tables, _decoders, _planning = {}, {}, {}, threading.Lock()


def read_slowly(video) -> None:
    """Leave this video to OpenCV from now on, because FFmpeg does not give the same frames."""
    _plans[video.path] = None


def forget(place) -> None:
    """Drop what is known about a deleted file, or about all files in a deleted folder."""
    for path in list(_plans):
        if path == place or os.path.dirname(path) == place:
            _plans.pop(path, None)
    with _opening:
        for path in list(_readers):
            if path == place or os.path.dirname(path) == place:
                _close_reader(path)


def get_ready(video) -> None:
    """Work out how to read a video fast, while the user does something else."""
    if video.path not in _plans:
        threading.Thread(target=Frames, args=(video,), daemon=True).start()


class Frames:
    """All working frames of a video, in order, read as fast as this computer can.

    `table` turns a frame's colors into the ones to use, as table[b, g, r], or is None if they are right already.
    """

    def __init__(self, video: Video):
        self.video, self.table, self._how = video, None, None
        with _planning:  # get_ready may be working on it
            if video.path not in _plans:
                try:
                    with timed("Preparing fast reading"):
                        _plans[video.path] = _fast_plan(video)
                except (OSError, ValueError, cv2.error, subprocess.SubprocessError):
                    _plans[video.path] = None  # OpenCV reads everything, only more slowly
                note("Fast reading: " + ("Works" if _plans[video.path] else "Does not work here, so OpenCV reads everything, which is slow"))
            self._how = _plans[video.path]
        if self._how:
            self.table = self._how["table"]

    @property
    def fast(self) -> bool:
        return self._how is not None

    def true(self, part: np.ndarray) -> np.ndarray:
        """The right colors for a frame or a part of one."""
        return part if self.table is None else self.table[part[..., 0], part[..., 1], part[..., 2]]

    def __iter__(self):
        if self._how:  # FFmpeg reads ahead by itself
            return _pipe(self.video.path, **{k: v for k, v in self._how.items() if k != "table"})
        return _ahead(iter_frames(self.video.path))


def _ahead(frames, most=12):
    """The same frames, read by a second thread, so that reading goes on while a frame is being worked on."""
    ready, stop = queue.Queue(most), threading.Event()

    def put(item):
        while not stop.is_set():
            try:
                return ready.put(item, timeout=0.1)
            except queue.Full:
                pass

    def read():
        try:
            for frame in frames:
                put(frame)
                if stop.is_set():
                    break
            put(None)
        except Exception as e:  # shown where the frames are used
            put(e)
        finally:
            frames.close()

    thread = threading.Thread(target=read, daemon=True)
    thread.start()
    try:
        while (frame := ready.get()) is not None:
            if isinstance(frame, Exception):
                raise frame
            yield frame
    finally:
        stop.set()
        thread.join()


def _pipe(path, size, options, scale, most=None):
    """Frames from FFmpeg."""
    w, h = size
    proc = subprocess.Popen(
        [FFMPEG, "-v", "error", *_threads(), *options, "-noautorotate", "-i", path, "-map", "0:v:0", "-an", "-fps_mode", "passthrough", "-vf", scale,
         *(["-frames:v", str(most)] if most else []), "-pix_fmt", "bgr24", "-f", "rawvideo", "-"],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
    try:
        while True:
            frame = np.empty((h, w, 3), np.uint8)
            left = memoryview(frame).cast("B")
            while len(left):
                n = proc.stdout.readinto(left)
                if not n:
                    return
                left = left[n:]
            yield frame
    finally:
        proc.kill()
        proc.stdout.close()
        proc.wait()


def _fast_plan(video: Video) -> dict | None:
    """How to read a video with FFmpeg, or None if that does not give the same pictures as OpenCV."""
    about = subprocess.run([FFMPEG, "-hide_banner", "-i", video.path], capture_output=True, encoding="utf-8", errors="replace").stderr
    found = re.search(r"Stream #0.*?Video: (\w+).*?, (yuvj?42[02]p(?:10le)?)(?:\(([^)]*)\))?", about)
    if not found:
        return None
    codec, pixels, tags = found[1], found[2], [x.strip() for x in (found[3] or "").split(",")]
    full = "pc" in tags or pixels.startswith("yuvj")
    kinds = next((x.split("/") for x in tags if x not in ("tv", "pc", "progressive", "") and "first" not in x), ["unknown"])
    matrix, primaries, curve = kinds if len(kinds) == 3 else kinds[:1] * 3
    with _reading(video.path) as cap:
        turn = int(cap.get(cv2.CAP_PROP_ORIENTATION_META)) % 360
        ok, first = cap.read()
        if not ok:
            return None
        first = to_working(first)
        h, w = first.shape[:2]
        lying = (w, h) if turn in (0, 180) else (h, w)
        used = "bt2020" if "2020" in matrix else "bt709"
        plan = {"size": (w, h), "options": [],
                "scale": f"scale={lying[0]}:{lying[1]}:flags=area+accurate_rnd+full_chroma_int+full_chroma_inp:in_color_matrix={used}:in_range={'pc' if full else 'tv'},format=bgr24"
                         + {0: "", 90: ",transpose=clock", 180: ",hflip,vflip", 270: ",transpose=cclock"}[turn],
                "table": _color_table(pixels.replace("yuvj", "yuv"), full, matrix, primaries, curve, used)}
        reader = Frames.__new__(Frames)
        reader.table = plan["table"]
        # The first frames must look the same, and be in the same order.
        fast = list(_pipe(video.path, **{k: v for k, v in plan.items() if k != "table"}, most=8))
        for i, frame in enumerate(fast):
            if i:
                ok, first = cap.read()
                first = to_working(first) if ok else frame
            if np.abs(reader.true(frame)[::4, ::4].astype(int) - first[::4, ::4]).mean() > CLOSE:
                return None
        if not fast:
            return None
    plan["options"] = _decoder(video, plan, (codec, pixels, lying))
    return plan


def _decoder(video, plan, kind) -> list:
    """FFmpeg's options for the faster of the processor and the computer's built-in video decoder."""
    if video.frames < 600 or THREADS is not None:
        return []  # too short to matter, or a server, which has no built-in decoder
    if kind not in _decoders:
        took = {}
        for name in ("", "auto"):
            options, began, n = ["-hwaccel", name] if name else [], 0, 0
            for n, _ in enumerate(_pipe(video.path, **{k: v for k, v in plan.items() if k not in ("table", "options")}, options=options, most=90), 1):
                began = began or time.monotonic()  # starting up does not count
            took[name] = time.monotonic() - began if n == 90 else np.inf
        # If they are about as fast, the built-in decoder leaves the processor free for finding balls.
        _decoders[kind] = ["-hwaccel", "auto"] if took["auto"] < 1.2 * took[""] else []
    return _decoders[kind]


def _color_table(pixels, full, matrix, primaries, curve, used) -> np.ndarray | None:
    """What OpenCV makes of every color, by [b, g, r], or None if it changes nothing. It is asked for a chart of CELLS^3 colors."""
    key = (pixels, full, matrix, primaries, curve)
    if key in _tables:
        return _tables[key]
    steps = np.linspace(0, 255, CELLS)
    b, g, r = (a.ravel() for a in np.meshgrid(steps, steps, steps, indexing="ij"))
    across, down = 1920 // PATCH, 1080 // PATCH
    pages = -(-len(b) // (across * down))
    chart = np.zeros((pages, 3, across * down))
    for c, v in enumerate((g, b, r)):  # the order of FFmpeg's gbrp
        for k in range(pages):
            part = v[k * across * down:(k + 1) * across * down]
            chart[k, c, :len(part)] = part
    chart = (chart.reshape(pages, 3, down, across) * 257).round().astype("<u2")
    known = "".join(f":{name}={value}" for name, value in (("color_primaries", primaries), ("color_trc", curve), ("colorspace", matrix))
                    if value not in ("unknown", "reserved"))
    fd, path = tempfile.mkstemp(prefix="wiffle_", suffix=".mkv")
    os.close(fd)
    try:
        command = [FFMPEG, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "gbrp16le", "-s", f"{across * PATCH}x{down * PATCH}", "-r", "30", "-i", "-",
                        "-vf", f"scale=out_color_matrix={used}:out_range={'pc' if full else 'tv'}:flags=accurate_rnd+full_chroma_int,format={pixels},"
                               f"setparams=range={'pc' if full else 'tv'}{known}", "-c:v", "ffv1", path]
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as proc:
            for page in chart:  # one at a time, as all of them have 120 MB
                proc.stdin.write(page.repeat(PATCH, 1).repeat(PATCH, 2).tobytes())
        if proc.returncode:
            raise subprocess.CalledProcessError(proc.returncode, command)
        cap, seen = _capture(path), []
        try:
            for _ in range(pages):
                seen.append(cap.read()[1][PATCH // 2::PATCH, PATCH // 2::PATCH].reshape(-1, 3))
        finally:
            cap.release()
    finally:
        os.remove(path)
    cells = np.concatenate(seen)[:len(b)].reshape(CELLS, CELLS, CELLS, 3).astype(np.float32)
    # Colors in between: a mix of the 4 corners around them that keeps grays exact (tetrahedral interpolation).
    table = np.empty((256, 256, 256, 3), np.uint8)
    for at in np.ndindex(STEP, STEP, STEP):
        corner, left, mix = [0, 0, 0], 1.0, 0
        for axis in sorted(range(3), key=lambda a: -at[a]):
            share = at[axis] / STEP
            mix = mix + (left - share) * cells[tuple(slice(c, CELLS - 1 + c) for c in corner)]
            corner[axis], left = 1, share
        mix = mix + left * cells[1:, 1:, 1:]
        table[tuple(slice(a, 255, STEP) for a in at)] = np.rint(mix)
    for axis in range(3):  # the last color of each side
        side = [slice(None)] * 3
        side[axis] = 255
        near = list(side)
        near[axis] = 254
        table[tuple(side)] = table[tuple(near)]
    table[::STEP, ::STEP, ::STEP] = cells
    same = np.stack(np.meshgrid(*[np.arange(0, 256, 15)] * 3, indexing="ij"), -1)
    while len(_tables) >= MOST_TABLES:
        _tables.pop(next(iter(_tables)))
    _tables[key] = None if np.abs(table[::15, ::15, ::15].astype(int) - same).max() <= 2 else table
    return _tables[key]


def read_frames(video: Video, first: int, count: int = 1) -> list[np.ndarray]:
    return list(stream_frames(video, first, count))


def frames_at(video: Video, wanted):
    """(index, working frame) for several places in the video, one at a time."""
    wanted = sorted(set(wanted))
    if len(wanted) * 100 < video.frames:  # far apart: jump to each one
        for i in wanted:
            for frame in stream_frames(video, i):
                yield i, frame
        return
    cap = _capture(video.path)
    try:
        for i in range(wanted[-1] + 1 if wanted else 0):
            if not cap.grab():
                return
            if i in wanted:
                ok, frame = cap.retrieve()
                if ok:
                    yield i, to_working(frame)
    finally:
        cap.release()


class Pictures(threading.Thread):
    """Cuts small pictures out of many frames, in the background. `wanted` is {frame: [(key, box), ...]} with boxes as (x0, y0, x1, y1).

    Each picture is in `made` as soon as it is ready.
    """

    def __init__(self, video: Video, wanted: dict, size, made: dict):
        super().__init__(daemon=True)
        self.video, self.wanted, self.size, self.made, self._stop_now = video, wanted, size, made, False
        self.keys = {key for items in wanted.values() for key, _ in items}

    def stop(self) -> None:
        self._stop_now = True
        if self.is_alive():
            self.join(5)

    def run(self) -> None:
        try:
            if len(self.wanted) * 100 < self.video.frames:  # far apart: jump to each one
                frames, true = frames_at(self.video, self.wanted), lambda part: part
            else:
                every = Frames(self.video)
                frames, true = enumerate(every), every.true
            last = max(self.wanted)
            for index, frame in frames:
                for key, (x0, y0, x1, y1) in self.wanted.get(index, ()):
                    self.made[key] = cv2.resize(true(frame[y0:y1, x0:x1]), self.size, interpolation=cv2.INTER_AREA)
                if self._stop_now or index >= last:
                    return
        except (VideoError, OSError, cv2.error):
            return  # the table then has no picture there


def stream_frames(video: Video, first: int, count: int = 1):
    """Working frames, one at a time, starting at index `first`, exact for variable-rate files too.

    OpenCV seeks by average frame rate, so the landing frame is identified by its
    timestamp, then decoding continues to the wanted one.
    """
    first = int(np.clip(first, 0, video.frames - 1))
    for back in (0, 30, None):
        with _reading(video.path) as cap:
            if not cap.grab():
                return
            start = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
            here = 0
            if back is not None and first - back > 0:
                cap.set(cv2.CAP_PROP_POS_FRAMES, first - back)
                if not cap.grab():
                    continue
                t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000 - start
                here = int(np.argmin(np.abs(video.pts - t)))
                if here > first or abs(video.pts[here] - t) > 0.3 / video.fps:
                    continue
            while here < first:
                if not cap.grab():
                    return
                here += 1
            ok, frame = cap.retrieve()
            while ok and count > 0:
                yield to_working(frame)
                count -= 1
                if count:
                    ok, frame = cap.read()
            return


def bursts(video: Video, starts, count: int, step: int):
    """A list of `count` working frames, `step` apart, for every start. A list is shorter if the frames cannot be read.

    One reader does all the jumps, which is much faster than opening the video for each. Where it lands is checked as in
    stream_frames.
    """
    with _reading(video.path) as cap:
        zero = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000 if cap.grab() else None
        for first in starts:
            out = []
            for back in (0, 30) if zero is not None else ():
                cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, first - back))
                if not cap.grab():
                    continue
                t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000 - zero
                here = int(np.argmin(np.abs(video.pts - t)))
                if here > first or abs(video.pts[here] - t) > 0.3 / video.fps:
                    continue
                ok = True
                while ok and here < first:
                    ok, here = cap.grab(), here + 1
                while ok and len(out) < count:
                    ok, frame = cap.retrieve()
                    if ok:
                        out.append(to_working(frame))
                        for _ in range(step if len(out) < count else 0):
                            ok = ok and cap.grab()
                break
            yield out


def key_frames(video: Video) -> list[int]:
    """The frames that can be read without reading others first, or an empty list if jumping to them is not safe or no gain."""
    text = subprocess.run([FFMPEG, "-v", "error", "-i", video.path, "-map", "0:v:0", "-c", "copy", "-copyts",
                           "-f", "framecrc", "-"], capture_output=True, encoding="utf-8", errors="replace").stdout
    packets = []
    for line in text.splitlines():
        if line and line[0] != "#":
            flags = re.search(r"F=0x([0-9a-fA-F]+)", line)  # only there if it is not just a key frame: 1 is a key frame, 4 is hidden
            flags = int(flags[1], 16) if flags else 1
            if not flags & 4:
                packets.append((int(line.split(",")[2]), flags & 1))
    keys = [i for i, (_, key) in enumerate(sorted(packets)) if key]
    safe = len(packets) <= video.frames and len(keys) > 1 and np.diff(video.pts[keys]).min() > 2 * KEY_AHEAD
    return keys if safe else []


def key_bursts(video: Video, starts, count: int, step: int):
    """Like bursts, but every start is one of key_frames(), and FFmpeg reads them. That takes a third of the work."""
    fast = Frames(video)
    if not fast.fast:
        yield from bursts(video, starts, count, step)
        return
    how = {k: v for k, v in fast._how.items() if k not in ("table", "options")}
    half = 0.5 / video.fps
    # FFmpeg may aim up to 0.13 s too early, so this asks for a moment after the key frame, and then leaves out what comes before it.
    how["scale"] = f"select=gte(t\\,{-KEY_AHEAD - half:.6f}),select=not(mod(n\\,{step})),{how['scale']}"
    for first in starts:
        at = ["-noaccurate_seek", "-ss", f"{video.pts[first] + KEY_AHEAD:.6f}"]
        yield [fast.true(frame) for frame in _pipe(video.path, **how, options=at, most=count)]


def write_clip(images, path: str, fps: float) -> None:
    """Write BGR images as an H.264 file that browsers can play."""
    proc = None
    for img in images:
        img = img[:img.shape[0] // 2 * 2, :img.shape[1] // 2 * 2]
        if proc is None:
            proc = subprocess.Popen(
                [FFMPEG, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24",
                 "-s", f"{img.shape[1]}x{img.shape[0]}", "-r", str(fps), "-i", "-", "-c:v", "libx264", "-crf", "20",
                 "-preset", "veryfast", "-pix_fmt", "yuv420p", "-movflags", "+faststart", path], stdin=subprocess.PIPE)
        proc.stdin.write(img.tobytes())
    if proc is None:
        raise VideoError("There are no frames to write.")
    proc.stdin.close()
    if proc.wait():
        raise VideoError("FFmpeg could not write the clip.")


# ----------------------------------------------------------- camera movement
def small_gray(frame: np.ndarray) -> np.ndarray:
    h, w = frame.shape[:2]
    s = 640 / max(h, w)
    small = cv2.resize(frame, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)
    return small if small.ndim == 2 else cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)


class Stills:
    """Evenly spaced small pictures, collected while the video is decoded anyway."""

    def __init__(self, total: int, count: int = 40):
        self.every = max(1, total // count)
        self.frames, self.images = [], []

    def again(self):
        """Empty, to start over."""
        self.frames.clear()
        self.images.clear()
        return self

    def offer(self, index: int, frame: np.ndarray) -> None:
        if index % self.every == 0:
            self.frames.append(index)
            self.images.append(small_gray(frame))


def camera_shift(reference: np.ndarray, image: np.ndarray) -> float | None:
    """How far the background moved between two small_gray pictures.

    In pixels of a 1280-pixel frame. None if there is too little detail to tell,
    infinity if the view is entirely different.
    """
    if reference.shape != image.shape:
        return None
    strength = cv2.cornerMinEigenVal(cv2.GaussianBlur(reference, (5, 5), 0), 5)
    points = cv2.goodFeaturesToTrack(cv2.GaussianBlur(reference, (5, 5), 0), 300, 0.02, 8, blockSize=5)
    if points is None:
        return None
    x, y = points[:, 0].astype(int).T
    points = points[strength[y, x] > 2e-4]
    if len(points) < 12:
        return None
    window = dict(winSize=(31, 31), maxLevel=4)
    there, ok1, _ = cv2.calcOpticalFlowPyrLK(reference, image, points, None, **window)
    back, ok2, _ = cv2.calcOpticalFlowPyrLK(image, reference, there, None, **window)
    good = (ok1[:, 0] > 0) & (ok2[:, 0] > 0) & (np.abs(back - points).max(axis=(1, 2)) < 1)
    matrix, inliers = None, None
    if good.sum() >= 10:
        matrix, inliers = cv2.estimateAffinePartial2D(points[good], there[good], ransacReprojThreshold=1.5)
    if matrix is None or inliers.sum() < max(8, 0.3 * len(points)):
        change = np.abs(cv2.blur(reference, (15, 15)).astype(int) - cv2.blur(image, (15, 15))).mean()
        return float("inf") if change > 10 else None
    h, w = reference.shape
    spots = np.array([[0, 0], [w, 0], [0, h], [w, h], [w / 2, h / 2]], float)
    moved = spots @ matrix[:, :2].T + matrix[:, 2] - spots
    return float(np.median(np.hypot(*moved.T)) * MAX_SIDE / 640)


# --------------------------------------------------------------------- timing
@dataclass
class Timing:
    t: np.ndarray             # real time of every frame, seconds
    source: str               # "timestamps" or "constant"
    variable: bool            # file frame intervals vary
    warnings: list[str]


def _ramps(pts: np.ndarray) -> bool:
    """Sustained changes of frame rate, unlike isolated dropped frames."""
    dt = np.diff(pts)
    n = max(5, min(15, len(dt) // 6))
    if len(dt) < 3 * n:
        return False
    local = np.array([np.median(dt[i:i + n]) for i in range(0, len(dt) - n + 1, max(1, n // 2))])
    return bool(local.max() > 1.6 * local.min())


def frame_times(video: Video, capture_fps: float, mode: str = "auto") -> Timing:
    """Real time of each frame, given the TRUE capture rate.

    File timestamps are real time only if the file plays at the capture rate.
    Otherwise the clip is slowed down and frame k was captured at k / capture_fps.
    A steady file also uses even spacing, which avoids timestamp rounding.
    """
    dt = np.diff(video.pts)
    variable = bool(np.any(np.abs(dt - np.median(dt)) > max(0.25 * np.median(dt), 0.0012)))
    matches = abs(video.fps / capture_fps - 1) < 0.03
    ramps = _ramps(video.pts)
    warnings = []
    if ramps:
        warnings.append("The frame rate changes part-way through this file, which is typical of an edited slow-motion "
                        "clip with speed ramps. Speeds are only reliable where the clip is fully slowed. Use the "
                        "unedited original if you can.")
    if video.fps < 0.97 * capture_fps:
        warnings.append(f"The file plays at {video.fps:.4g} fps but the capture rate is set to {capture_fps:g} fps. This is "
                        "only right if every captured frame is still in the file, just played slowly. If the clip was "
                        "exported at a lower frame rate, frames are missing and the speeds will be too high by up to "
                        f"{capture_fps / video.fps:.3g}×.")
    elif video.fps > 1.03 * capture_fps:
        warnings.append(f"The file plays at {video.fps:.4g} fps, faster than the capture rate of {capture_fps:g} fps. "
                        "Check the capture rate.")
    if video.slowmo_tag and video.fps < 100:
        warnings.append(f"This is tagged as slow motion but plays at only {video.fps:.4g} fps, so it is probably an "
                        "exported copy. AirDrop with “All Photos Data” on, or a cable, keeps the original.")
    if video.tagged_fps and abs(video.tagged_fps / capture_fps - 1) > 0.03:
        warnings.append(f"The file's metadata says it was captured at {video.tagged_fps:g} fps.")
    if mode == "auto":
        mode = "timestamps" if variable and matches and not ramps else "constant"
    t = video.pts if mode == "timestamps" else np.arange(video.frames) / capture_fps
    return Timing(t, mode, variable, warnings)
