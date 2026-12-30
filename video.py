"""Video decoding, frame timing and format conversion (no UI code).

All pixel coordinates in this project refer to the *working* frame: the upright
video frame scaled so its longest side is at most MAX_SIDE.
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, field

import cv2
import imageio_ffmpeg
import numpy as np

MAX_SIDE = 1280
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()


class VideoError(ValueError):
    pass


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
    cap = cv2.VideoCapture(path, cv2.CAP_FFMPEG)
    cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)  # honour the phone's rotation flag
    return cap


def _can_decode(path: str) -> bool:
    cap = _capture(path)
    try:
        return all(cap.read()[0] for _ in range(2))
    finally:
        cap.release()


def convert(path: str, folder: str | None = None) -> str:
    """Re-encode to H.264, keeping every frame and its timestamp."""
    fd, out = tempfile.mkstemp(prefix="wiffle_", suffix=".mp4", dir=folder)
    os.close(fd)
    result = subprocess.run(
        [FFMPEG, "-y", "-v", "error", "-i", path, "-map", "0:v:0", "-an", "-fps_mode", "passthrough",
         "-c:v", "libx264", "-crf", "14", "-preset", "veryfast", "-pix_fmt", "yuv420p",
         "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", out], capture_output=True, encoding="utf-8", errors="replace")
    if result.returncode or not _can_decode(out):
        os.remove(out)
        last = (result.stderr.strip().splitlines() or ["no readable video stream"])[-1]
        raise VideoError(f"This file could not be decoded, even by FFmpeg ({last}).")
    return out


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


def open_video(path: str, folder: str | None = None) -> Video:
    """Read a video's basic facts. A converted copy, if one is needed, goes in `folder`."""
    converted = False
    source = path
    if not _can_decode(path):
        path, converted = convert(path, folder), True
    cap = _capture(path)
    try:
        frame = cap.read()[1]
        count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    finally:
        cap.release()
    pts = packet_times(path)
    # Edit lists can hide packets. If the two counts disagree, decode to be sure.
    if len(pts) < 2 or abs(len(pts) - count) > 0 or np.any(np.diff(pts) <= 0):
        pts = _decoded_times(path)
    if len(pts) < 2:
        raise VideoError("This file has fewer than two video frames.")
    if np.any(np.diff(pts) <= 0):  # broken timestamps: fall back to a constant rate
        pts = np.arange(len(pts)) * max(pts[-1], 1e-3) / (len(pts) - 1)
    meta = subprocess.run([FFMPEG, "-hide_banner", "-i", source], capture_output=True, encoding="utf-8", errors="replace").stderr
    tagged = re.search(r"com\.android\.capture\.fps\s*:\s*([\d.]+)", meta)
    h, w = frame.shape[:2]
    return Video(path, w, h, pts, _typical_fps(pts), converted,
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


def stream_frames(video: Video, first: int, count: int = 1):
    """Working frames, one at a time, starting at index `first`, exact for variable-rate files too.

    OpenCV seeks by average frame rate, so the landing frame is identified by its
    timestamp, then decoding continues to the wanted one.
    """
    first = int(np.clip(first, 0, video.frames - 1))
    for back in (0, 30, None):
        cap = _capture(video.path)
        try:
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
        finally:
            cap.release()


def bursts(video: Video, starts, count: int, step: int):
    """A list of `count` working frames, `step` apart, for every start. A list is shorter if the frames cannot be read.

    One reader does all the jumps, which is much faster than opening the video for each. Where it lands is checked as in
    stream_frames.
    """
    cap = _capture(video.path)
    try:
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
    finally:
        cap.release()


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
