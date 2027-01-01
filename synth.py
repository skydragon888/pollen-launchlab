"""Synthetic wiffle ball videos with exactly known motion, for testing."""
from __future__ import annotations

import subprocess
from dataclasses import dataclass

import cv2
import numpy as np

from video import FFMPEG

G = 32.174  # ft/s^2
WIFFLE_K = G / 38.0 ** 2  # drag constant (1/ft) for a terminal velocity of 38 ft/s


@dataclass
class Ball:
    """A launched ball. Positions in feet, y up, origin at the lower left."""
    t0: float
    speed: float
    angle: float
    x0: float = 1.0
    y0: float = 2.5
    direction: int = 1
    k: float = 0.0          # drag constant, 1/ft
    floor: float = 0.25
    waits: bool = False     # visible at rest before t0
    life: float = 1.6       # seconds simulated after t0

    def __post_init__(self):
        dt = 1 / 9600
        a = np.radians(self.angle)
        s = np.array([self.x0, self.y0, self.direction * self.speed * np.cos(a), self.speed * np.sin(a)])

        def f(s):
            v = np.hypot(s[2], s[3])
            return np.array([s[2], s[3], -self.k * v * s[2], -G - self.k * v * s[3]])

        out = [s]
        for _ in range(int(self.life / dt)):
            s = s + dt * f(s + dt / 2 * f(s))
            if s[1] < self.floor and s[3] < 0:
                s = s * [1, 1, 0.8, -0.55]
            out.append(s)
        self._t, self._s = np.arange(len(out)) * dt, np.array(out)

    def state(self, t):
        """x, y, vx, vy at absolute time t."""
        return np.array([np.interp(t - self.t0, self._t, self._s[:, i]) for i in range(4)])

    def visible(self, t):
        return (self.waits or t >= self.t0) and t - self.t0 < self._t[-1]


@dataclass
class Scene:
    balls: list[Ball]
    capture_fps: float
    seconds: float
    ppi: float = 6.0
    size: tuple[int, int] = (1280, 720)
    exposure: float = 1 / 2000
    tilt: float = 0.0             # degrees the scene appears rotated in the image
    launcher: bool = True         # a box that hides each ball at its release point
    decoy: bool = True            # a yellow ball lying still in the background
    times: np.ndarray | None = None  # capture times, if not evenly spaced
    yaw: float = 0.0              # degrees the camera looks from the side (perspective)
    pitch: float = 0.0            # degrees the camera looks from above
    distance: float = 20.0        # feet from the camera to the flight plane, if angled
    posts: tuple = ()             # (x0, y0, x1, y1) in feet, hiding the ball
    details: bool = False         # draw objects in the background
    bump: tuple | None = None     # (time, dx, dy): the camera jumps by some pixels
    boards: tuple = ()            # (x0, y0, x1, y1) in feet: still things behind the ball with a color like the ball's
    effects: tuple = ()           # Light below: things that are not balls

    def to_px(self, p):
        """Feet to pixels, including camera tilt about the image centre."""
        w, h = self.size
        if self.yaw or self.pitch:
            x, y, z = self._camera(p)
            f = 12 * self.ppi * self.distance
            return np.array([w / 2 + f * x / z, h / 2 - f * y / z])
        q = np.array([p[0] * 12 * self.ppi, h - p[1] * 12 * self.ppi]) - [w / 2, h / 2]
        a = np.radians(self.tilt)
        return np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]]) @ q + [w / 2, h / 2]

    def _camera(self, p):
        """Camera coordinates of a point in the flight plane, for an angled view."""
        w, h = self.size
        x, y = p[0] - w / 24 / self.ppi, p[1] - h / 24 / self.ppi
        a, b = np.radians(self.yaw), np.radians(self.pitch)
        x, z = x * np.cos(a), x * np.sin(a)
        return x, y * np.cos(b) + z * np.sin(b), self.distance + z * np.cos(b) - y * np.sin(b)

    def radius(self, p):
        """Ball radius in pixels at a point in the flight plane."""
        r = 1.4 * self.ppi
        return r * self.distance / self._camera(p)[2] if self.yaw or self.pitch else r

    def frame_times(self):
        return np.arange(int(self.seconds * self.capture_fps)) / self.capture_fps if self.times is None else self.times


@dataclass
class Light:
    """Something that light does and that can look like a ball. Positions in feet, as for a Ball.

    "flicker": the whole picture gets brighter and darker, and tan spots turn ball yellow at times.
    "switch": a lamp goes on and off every 0.3 s, with the same tan spots.
    "blink": a yellow reflection flashes at one spot.
    "slide": a yellow reflection glides in a straight line, as when a door with a window opens.
    "dance": a yellow reflection jumps around and changes its size.
    """
    kind: str
    x: float = 8.0
    y: float = 5.0
    speed: float = 12.0
    t0: float = 0.2
    seconds: float = 0.6
    seed: int = 0


def _add_light(img, e, i, t, scene):
    r = 1.4 * scene.ppi
    if e.kind in ("flicker", "switch"):
        rng = np.random.default_rng(e.seed)
        for at in rng.uniform([0.1, 0.15], [0.9, 0.9], (12, 2)) * scene.size:
            _draw_ball(img, [at], rng.uniform(0.8, 1.3) * r, 0.0, (28, 72, 84))
        gain = np.random.default_rng((e.seed, i)).uniform(0.85, 1.2) if e.kind == "flicker" else 1.5 if t % 0.6 > 0.3 else 1.0
        return np.clip(img * gain, 0, 255).astype(np.uint8)
    rng = np.random.default_rng((e.seed, i))
    if not 0 <= t - e.t0 < e.seconds or (e.kind == "blink" and rng.random() < 0.5):
        return img
    at, size = np.array([e.x, e.y]), 1.0
    if e.kind == "slide":
        at = at + np.array([0.95, 0.3]) * e.speed * (t - e.t0)
    elif e.kind == "dance":
        at, size = at + rng.normal(0, 0.12, 2) + [e.speed * (t - e.t0), 0], rng.uniform(0.7, 1.5)
    _draw_ball(img, [scene.to_px(at)], size * r, 0.0, (60, 225, 245))
    return img


def _disc(xx, yy, c, r):
    """Anti-aliased coverage of a disc, true to its radius."""
    return np.clip(r + 0.5 - np.hypot(xx - c[0], yy - c[1]), 0, 1)


def _draw_ball(img, centers, r, spin, plain=None):
    """Average the ball over the positions it takes while the shutter is open. `plain`: a disc of that color instead."""
    centers = np.array(centers)
    h, w = img.shape[:2]
    x0, y0 = np.maximum(np.floor(centers.min(0) - r - 2), 0).astype(int)
    x1, y1 = np.minimum(np.ceil(centers.max(0) + r + 3), [w, h]).astype(int)
    if x0 >= x1 or y0 >= y1:
        return
    yy, xx = np.mgrid[y0:y1, x0:x1]
    base = img[y0:y1, x0:x1].astype(float)
    total = np.zeros_like(base)
    for c in centers:
        layer = base
        marks = [(c, r, (25, 215, 240))]
        for j in range(5):
            a = spin + j * 2 * np.pi / 5
            marks.append((c + 0.55 * r * np.array([np.cos(a), np.sin(a)]), 0.16 * r, (40, 70, 75)))
        marks.append((c + r * np.array([-0.2, -0.4]), 0.2 * r, (245, 255, 255)))
        for q, radius, color in marks if plain is None else [(c, r, plain)]:
            alpha = _disc(xx, yy, q, radius)[..., None]
            layer = layer * (1 - alpha) + np.array(color, float) * alpha
        total += layer
    img[y0:y1, x0:x1] = np.clip(total / len(centers), 0, 255).astype(np.uint8)


def frames(scene: Scene, seed: int = 0):
    rng = np.random.default_rng(seed)
    w, h = scene.size
    ramp = np.linspace(80, 125, w)[None, :, None] + np.array([12, 4, -6])
    back = np.repeat(ramp, h, 0) + rng.normal(0, 4, (h, w, 3))
    r = 1.4 * scene.ppi
    back = np.clip(back, 0, 255).astype(np.uint8)
    if scene.details:
        for _ in range(45):
            x, y, a, b = (int(v) for v in rng.uniform([0, 0, 15, 15], [w, h, 90, 70]))
            cv2.rectangle(back, (x, y), (x + a, y + b), tuple(int(v) for v in rng.integers(40, 170, 1).repeat(3)), -1)
    for x0, y0, x1, y1 in scene.boards:
        corners = [scene.to_px(p) for p in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
        cv2.fillPoly(back, [np.round(corners).astype(np.int32)], (70, 190, 205))
    if scene.decoy:
        _draw_ball(back, [np.array([0.93 * w, 0.09 * h])], r, 1.0)
    noises = [rng.integers(0, 7, (h, w, 3), np.uint8) for _ in range(4)]
    for i, t in enumerate(scene.frame_times()):
        img = cv2.add(back, noises[i % 4])
        for b in scene.balls:
            if b.visible(t):
                n = 1 + int(np.ceil(np.hypot(*b.state(t)[2:]) * scene.exposure * 12 * scene.ppi))
                shutter = t + (np.arange(n) - (n - 1) / 2) / n * scene.exposure
                _draw_ball(img, [scene.to_px(b.state(s)[:2]) for s in shutter],
                           scene.radius(b.state(t)[:2]), 7 * t)
        if scene.launcher:
            for b in scene.balls:
                if not b.waits:
                    c = np.round(scene.to_px((b.x0, b.y0))).astype(int)
                    d = int(1.6 * r)
                    cv2.rectangle(img, tuple(int(v) for v in c - d), tuple(int(v) for v in c + d), (60, 50, 45), -1)
        for x0, y0, x1, y1 in scene.posts:
            corners = [scene.to_px(p) for p in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
            cv2.fillPoly(img, [np.round(corners).astype(np.int32)], (70, 75, 85))
        for e in scene.effects:
            img = _add_light(img, e, i, t, scene)
        if scene.bump and t >= scene.bump[0]:
            shift = np.float32([[1, 0, scene.bump[1]], [0, 1, scene.bump[2]]])
            img = cv2.warpAffine(img, shift, (w, h), borderMode=cv2.BORDER_REPLICATE)
        yield img


def write(path, scene: Scene, playback_fps: float | None = None, codec: str = "h264", vf: str = "",
          seed: int = 0) -> str:
    """Render to a file. `vf` is an optional FFmpeg filter, e.g. to drop frames."""
    w, h = scene.size
    enc = {"h264": ["-c:v", "libx264", "-crf", "16", "-preset", "ultrafast", "-pix_fmt", "yuv420p"],
           "hevc": ["-c:v", "libx265", "-crf", "18", "-preset", "ultrafast", "-pix_fmt", "yuv420p10le",
                    "-tag:v", "hvc1", "-x265-params", "log-level=error"],
           "mjpeg": ["-c:v", "mjpeg", "-q:v", "3", "-pix_fmt", "yuvj420p"]}[codec]
    cmd = [FFMPEG, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}",
           "-r", str(playback_fps or scene.capture_fps), "-i", "-"]
    if vf:
        cmd += ["-vf", vf, "-fps_mode", "vfr"]
    proc = subprocess.Popen(cmd + enc + [str(path)], stdin=subprocess.PIPE)
    for img in frames(scene, seed):
        proc.stdin.write(img.tobytes())
    proc.stdin.close()
    if proc.wait():
        raise RuntimeError("FFmpeg could not write the test video")
    return str(path)
