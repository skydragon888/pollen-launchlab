"""Finds a few frames that clearly show a ball in midair, before the ball's color is known (no UI code).

It looks at short bursts of frames from all over the video. Something counts as a ball in the air if it is yellow in
the widest sense, moves, keeps its size, and gravity bends its path. Gravity is what tells a flying ball from a hand or
a sleeve. None of this needs the calibration, because the ball itself shows the scale.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import cv2
import numpy as np

import tracker as tr
import video as vid

LOWER, UPPER = (15, 60, 70), (50, 255, 255)  # a wide range of yellow, from orange to green
MOVED = 25                    # change of a color (0 to 255) where something moved
BURST, STEP_S = 5, 0.035      # frames in a burst, and the seconds between them
APART_S = 0.25                # the closest that two bursts get, in seconds
MOST, MOST_S = 5, 30.0        # suggestions, and seconds of searching
ENOUGH, LONG = 3, 40          # after this many bursts, this many suggestions will do
SHORT = 12                    # the same on a small server
CLEAR, VERY_CLEAR = 0.4, 0.7  # scores from 0 to 1


@dataclass
class Search:
    """How far a search got, so that a redraw of the page does not start it over."""
    frames: int              # of the video
    step: int                # frames between two pictures of a burst
    starts: list             # first frame of each burst, in the order they are looked at
    done: int = 0
    spent: float = 0.0       # seconds
    found: list = field(default_factory=list)  # (score, frame index, x, y, radius)
    from_keys: bool = False  # the bursts start at key frames

    @property
    def progress(self) -> float:
        """From 0 to 1. The search usually ends sooner."""
        return min(1.0, max(self.done / max(1, len(self.starts)), self.spent / MOST_S))

    @property
    def finished(self) -> bool:
        clear = {self._part(f[1]) for f in self.found if f[0] >= VERY_CLEAR}
        return (self.done >= len(self.starts) or self.spent >= MOST_S or (len(clear) == MOST and self.done >= 3 * MOST)
                or (self.done >= (SHORT if self.from_keys else LONG) and len(self.best()) >= ENOUGH))

    def _part(self, index):
        """Which fifth of the video a frame is in."""
        return min(MOST - 1, index * MOST // self.frames)

    def best(self) -> list:
        """Up to MOST of the clearest frames, spread across the video, in order: (frame index, x, y, radius)."""
        chosen, ranked = [], sorted((f for f in self.found if f[0] >= CLEAR), reverse=True)
        for once in (True, False):  # the best of each part of the video first, then others that are not too close
            for f in ranked:
                far = all(abs(f[1] - c[1]) >= self.frames / 25 for c in chosen)
                if len(chosen) < MOST and far and not (once and self._part(f[1]) in [self._part(c[1]) for c in chosen]):
                    chosen.append(f)
        return sorted(f[1:] for f in chosen)


def plan(video, capture_fps, save_work=False) -> Search:
    """`save_work` only looks right after key frames, which a small server reads several times faster."""
    step = max(1, round(STEP_S * capture_fps))
    last = video.frames - 1 - (BURST - 1) * step
    if last < 0:
        return Search(video.frames, step, [])
    keys = [k for k in vid.key_frames(video) if k <= last] if save_work else []
    if len(keys) >= MOST:
        order = [int(f"{i:b}"[::-1], 2) / 2 ** i.bit_length() for i in range(1, 2 * len(keys) + 1)]
        return Search(video.frames, step, list(dict.fromkeys(keys[int(p * len(keys))] for p in order)), from_keys=True)
    count = max(1, int(last / max(APART_S * capture_fps, 1)))
    # 1/2, 1/4, 3/4, 1/8, ...: wherever the search stops, it has covered the whole video evenly.
    order = [int(f"{i:b}"[::-1], 2) / 2 ** i.bit_length() for i in range(1, count + 1)]
    return Search(video.frames, step, list(dict.fromkeys(round(p * last) for p in order)))


def run(video, search: Search, capture_fps):
    """Search on from where it stopped. Yields after every burst."""
    began = time.monotonic()
    read = vid.key_bursts if search.from_keys else vid.bursts
    for frames in read(video, search.starts[search.done:], BURST, search.step) if not search.finished else ():
        if len(frames) == BURST:
            first = search.starts[search.done]
            search.found += [(score, first + i * search.step, x, y, r)
                             for score, i, x, y, r in flying(frames, search.step / capture_fps)]
        search.done += 1
        search.spent, began = search.spent + time.monotonic() - began, time.monotonic()
        yield
        if search.finished:
            return


def flying(frames, dt) -> list:
    """Balls in midair in a burst of 5 frames, `dt` seconds apart: (score, which frame, x, y, radius)."""
    back = tr.middle(frames)
    yellow = [cv2.inRange(cv2.cvtColor(f, cv2.COLOR_BGR2HSV), LOWER, UPPER) for f in frames]
    rows = []
    for f, y in zip(frames, yellow):
        moved = cv2.absdiff(f, back).max(2) > MOVED
        raw = y & (moved.astype(np.uint8) * 255)
        solid = cv2.morphologyEx(raw, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
        contours, _ = cv2.findContours(solid, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        cv2.drawContours(solid, contours, -1, 255, cv2.FILLED)
        b = tr.find_blobs(f, raw, solid, min_area=30)
        rows.append(b[(b[:, tr.SOLIDITY] > 0.85) & (b[:, tr.FILL] > 0.85) & (b[:, tr.EDGE] == 0) & (b[:, tr.MAJOR] < 4 * b[:, tr.MINOR])])
    out = []
    for path in _paths(rows, dt):
        for i in (1, 2, 3):  # the ones with a neighbor on both sides
            b = path[i]
            out.append((_clear(frames[i], yellow[i], b), i, float(b[tr.X]), float(b[tr.Y]), float(b[tr.MAJOR] / 2)))
    return out


def _paths(rows, dt) -> list:
    """Blobs of the five frames that lie on one smooth path which gravity bends downward."""
    t = (np.arange(BURST) - 2) * dt
    A = np.column_stack([t ** 2 / 2, t, np.ones(BURST)])
    out = []
    for b in rows[2]:
        wide = b[tr.MINOR]
        ft = wide / (tr.BALL_IN / 12)  # pixels in a foot
        for a in rows[1]:
            for c in rows[3]:
                go = (c[:2] - a[:2]) / 2
                if not 0.4 * wide <= np.hypot(*go) <= tr.MAX_SPEED * ft * dt or np.hypot(*(a[:2] + c[:2] - 2 * b[:2])) > wide + 3 * tr.G * ft * dt ** 2:
                    continue
                bend = a[:2] + c[:2] - 2 * b[:2]
                ends = []
                for row, side in ((rows[0], -2), (rows[4], 2)):
                    if len(row):
                        off = np.hypot(*(row[:, :2] - (b[:2] + side * go + 2 * bend)).T)
                        if off.min() < 0.6 * wide:
                            ends.append(row[off.argmin()])
                if len(ends) < 2:
                    continue
                path = np.array([ends[0], a, b, c, ends[1]])
                fit = np.linalg.lstsq(A, path[:, :2], rcond=None)[0]
                miss = np.hypot(*(A @ fit - path[:, :2]).T).max()
                ax, ay = fit[0] / (tr.G * ft)
                even = np.ptp(path[:, tr.MINOR]) < 0.35 * wide
                if even and miss < 0.15 * wide and 0.3 < ay < 2.5 and abs(ax) < 1.2:
                    out.append(path)
    return out


def _clear(frame, yellow, b) -> float:
    """How well a ball can be seen, from 0 to 1: sharp, well lit, and not close to other yellow things."""
    r, x, y = b[tr.MAJOR] / 2, b[tr.X], b[tr.Y]
    x0, y0, x1, y1 = (int(v) for v in (max(0, x - 5 * r), max(0, y - 5 * r), x + 5 * r + 1, y + 5 * r + 1))
    part = cv2.cvtColor(frame[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    yy, xx = np.mgrid[y0:y0 + part.shape[0], x0:x0 + part.shape[1]]
    away = np.hypot(xx - x, yy - y)
    _, s, v = np.median(part[away < 0.6 * b[tr.MINOR] / 2], axis=0)
    others = (yellow[y0:y1, x0:x1][away > 1.5 * r] > 0).sum() / (np.pi * r * r)  # in balls
    sharp = b[tr.MINOR] / b[tr.MAJOR]
    return float(min(1, sharp / 0.9) * min(1, v / 170) * min(1, s / 110) * np.exp(-1.5 * others) * min(1, b[tr.MINOR] / 10))
