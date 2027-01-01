"""Ball detection, tracking and trajectory fitting (no UI code).

Units: detection works in working-frame pixels (see video.py), fitting in feet
and seconds with y up.
"""
from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field, replace
from math import hypot, sqrt

import cv2
import numpy as np
from scipy.optimize import least_squares, linear_sum_assignment
from scipy.stats import t as student_t

import video as vid

BALL_IN = 2.8
G = 32.174               # ft/s^2
NOMINAL_K = G / 38 ** 2  # rough wiffle ball drag constant (1/ft)
MAX_SPEED = 200.0        # ft/s
MAX_GAP_S = 0.05         # tracks survive this long, and at least 3 frames, unseen
MAX_FLIGHT = 5.0         # seconds. Whatever is seen for longer was not in the air all the time
MIN_POINTS = 4
FEW_POINTS = 8
GOOD, FAIR, LOW, NEEDS_REVIEW = "Good", "Fair", "Low Confidence", "Needs Review"
SHARP, HEAVY_BLUR = 1.08, 1.6   # long side / short side of a blob
# The ± of a shot is meant to hold the true value 9 times in 10.
JITTER_PX, JITTER_BLUR = 0.25, 0.03  # expected error of a ball's centre: fixed part, and part of the smear's length
FLOOR_SPEED, FLOOR_ANGLE = 0.01, 0.2  # never claim better than this (relative, degrees): clicks are not perfect
MOST_K = 1.6 * NOMINAL_K  # a high, but still likely, drag
LOOKS = 1.04             # a ball's mask reads about this much wider than the ball
SIZE_SLACK = 0.08        # and is itself only known this well, or worse if the ball is smeared
STRETCH = 1.6            # an early window with too few points may grow to this many times its length
MOST_ERROR = 0.5         # with a larger relative speed error than this, no speed is shown

NOT_A_BALL = "Doesn't Move Like a Ball"
FLAT, CURVED = "Gravity does not curve its path downward", "Its path curves far more than gravity allows"
WRONG_SETTINGS = "Gravity looks wrong in every shot, so check the frame rate and the calibration"
UNSURE = "Too few points to tell whether it flies like a ball"
MIN_CHANGE = 20          # a real ball changes the picture (0 to 255) by 75 or more where it appears, a flash by 0 to 25
BRIEF = 5                # frames. A flash lasts no longer than this at one spot
G_RANGE = (8.0, 80.0)    # ft/s^2. Wide, because balls that fly toward or away from the camera read 13 to 57 in real videos
ENOUGH = 6               # with fewer points than this, a flight is never rejected for how it moves

WIDE = 2.4               # a flight may be followed through blobs up to this many times too wide for the ball
# Blob columns. EDGE is 1 if cut off by the border, in a track 2 for a blob that is too wide, and 3 (IN_FRONT) for a ball cut
# out of something behind it in the same color: these help to follow the ball. 1 and 3 are never measured. CHANGE is NaN if not measured: in the first frame, for a blob that stays in place or
# has the wrong shape, and in projects saved before it existed.
X, Y, AREA, MINOR, MAJOR, EDGE, SOLIDITY, FILL, DIAM, CHANGE = range(10)
COLUMNS = 10
IN_FRONT = 3


# ------------------------------------------------------------------ geometry
@dataclass(frozen=True)
class Geometry:
    """Converts working-frame pixels to feet in the plane of the ball's flight.

    Side view: one scale plus a tilt. Angled view: a homography, given as the
    3 x 3 pixel-to-feet matrix (nested tuples, so that it stays hashable).
    """
    ppi: float            # pixels per inch (angled view: at the rectangle's centre)
    tilt: float = 0.0     # degrees; image angle of true vertical, clockwise positive
    homography: tuple | None = None
    rect_ft: tuple = (0.0, 0.0)   # rectangle size, origin at its bottom left corner

    def _axes(self):
        a = np.radians(self.tilt)
        # Unit vectors (in pixels, y down) of real right and real up.
        return np.array([[np.cos(a), np.sin(a)], [np.sin(a), -np.cos(a)]])

    def to_ft(self, px):
        if self.homography:
            return _project(np.array(self.homography), px)
        return np.asarray(px, float) @ self._axes().T / (12 * self.ppi)

    def to_px(self, ft):
        if self.homography:
            return _project(np.linalg.inv(np.array(self.homography)), ft)
        return np.asarray(ft, float) @ self._axes() * (12 * self.ppi)

    def ppi_at(self, px):
        """Pixels per inch for a ball at each image point.

        In an angled view this depends on the distance from the camera, which is
        the depth term of the homography, relative to the rectangle's centre.
        """
        px = np.asarray(px, float)
        if not self.homography:
            return np.full(px.shape[:-1], float(self.ppi))
        depth = np.linalg.inv(np.array(self.homography))[2]
        middle = np.array(self.rect_ft) / 2
        return self.ppi * (middle @ depth[:2] + depth[2]) / (self.to_ft(px) @ depth[:2] + depth[2])

    def outside(self, px):
        """How far points lie outside the rectangle, in rectangle sizes."""
        w, h = self.rect_ft
        x, y = np.moveaxis(self.to_ft(px), -1, 0)
        return np.maximum.reduce([-x / w, x / w - 1, -y / h, y / h - 1, 0 * x])


def _project(matrix, points):
    p = np.asarray(points, float)
    q = np.concatenate([p, np.ones(p.shape[:-1] + (1,))], -1) @ matrix.T
    # Points beyond the plane's horizon have no position on it.
    w = np.where(q[..., 2:] > 1e-9, q[..., 2:], np.nan)
    return q[..., :2] / w


CORNERS = ("Top Left", "Top Right", "Bottom Right", "Bottom Left")


def geometry_from_rectangle(corners, width_in: float, height_in: float) -> Geometry:
    """Angled view: four image corners of an upright rectangle, in CORNERS order."""
    c = np.asarray(corners, float)
    if len(c) != 4:
        raise ValueError("Four corners are needed.")
    sides = np.roll(c, -1, 0) - c
    turns = sides[:, 0] * np.roll(sides[:, 1], -1) - sides[:, 1] * np.roll(sides[:, 0], -1)
    if np.hypot(*sides.T).min() < 15:
        raise ValueError("Two corners are too close together. Use a larger rectangle, or film closer.")
    if turns.min() <= 0 or c[0, 1] > c[3, 1] or c[1, 1] > c[2, 1]:
        raise ValueError("The corners do not form an upright rectangle. Click them in this order: Top left, top "
                         "right, bottom right, bottom left.")
    w, h = width_in / 12, height_in / 12
    m = cv2.getPerspectiveTransform(c.astype(np.float32), np.float32([[0, h], [w, h], [w, 0], [0, 0]]))
    # Scale so the rectangle itself is on the visible side of the horizon.
    if (np.append(c.mean(0), 1) @ m.T)[2] < 0:
        m = -m
    g = Geometry(1.0, 0.0, tuple(map(tuple, m.tolist())), (w, h))
    # A plane seen at an angle is squeezed in one direction, but a ball is not,
    # so its scale is that of the unsqueezed direction.
    mid, d = np.array([w / 2, h / 2]), 0.02
    jac = np.array([g.to_px(mid + e) - g.to_px(mid - e) for e in ([d, 0], [0, d])]) / (24 * d)
    return Geometry(float(np.linalg.svd(jac, compute_uv=False)[0]), 0.0, g.homography, g.rect_ft)


def tilt_from_points(a, b) -> float:
    """Camera tilt from two image points on a truly vertical line."""
    top, bottom = sorted((np.asarray(a, float), np.asarray(b, float)), key=lambda p: p[1])
    up = top - bottom
    return float(np.degrees(np.arctan2(up[0], -up[1])))


# ----------------------------------------------------------------- detection
def make_masks(frame, lower, upper, kernel: int):
    """(raw colour mask, mask after closing and filling enclosed holes)."""
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    raw = cv2.inRange(hsv, np.array(lower, np.uint8), np.array(upper, np.uint8))
    closed = raw
    if kernel > 1:
        element = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kernel, kernel))
        closed = cv2.morphologyEx(raw, cv2.MORPH_CLOSE, element)
    contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    solid = np.zeros_like(raw)
    cv2.drawContours(solid, contours, -1, 255, cv2.FILLED)
    return raw, solid


_K3 = np.ones((3, 3), np.uint8)


def _true_diameter(frame, raw, comp) -> float:
    """Diameter of a sharp ball, weighting edge pixels by how much ball they show.

    A plain pixel count overestimates because the colour mask accepts pixels
    that the ball covers only partly.
    """
    inner = cv2.erode(comp, _K3, iterations=2)
    near = cv2.dilate(comp, _K3, iterations=1)
    ring = cv2.dilate(near, _K3, iterations=3) & ~cv2.dilate(near, _K3, iterations=1)
    core = (inner > 0) & (raw > 0)
    if core.sum() < 5 or not ring.any():
        return np.nan
    ball, back = np.median(frame[core], axis=0), np.median(frame[ring > 0], axis=0)
    diff = ball - back
    if diff @ diff < 400:
        return np.nan
    band = (near > 0) & (inner == 0)
    alpha = np.clip((frame[band] - back) @ diff / (diff @ diff), 0, 1)
    return float(np.sqrt(4 / np.pi * ((inner > 0).sum() + alpha.sum())))


def _components(solid, min_area=12, limit=40):
    """(label image, rows of label, x, y, width, height, area, center x, center y) of the largest connected parts."""
    n, labels, stats, centers = cv2.connectedComponentsWithStats(solid, connectivity=8)
    area = stats[1:, cv2.CC_STAT_AREA]
    keep = 1 + np.argsort(-area, kind="stable")[:limit]
    keep = keep[stats[keep, cv2.CC_STAT_AREA] >= min_area]
    return labels, np.column_stack([keep, stats[keep], centers[keep]])


def _blob(part, raw, labels, c, shape) -> tuple:
    """One row of blob columns. `part(y0, y1, x0, x1)` gives a piece of the frame."""
    height, width = shape
    i, x, y, w, h, area = (int(v) for v in c[:6])
    # Margin of 6 so the surroundings are available for the diameter.
    x0, y0, x1, y1 = max(0, x - 6), max(0, y - 6), min(width, x + w + 6), min(height, y + h + 6)
    comp = (labels[y0:y1, x0:x1] == i).astype(np.uint8) * 255
    ys, xs = np.nonzero(comp)
    # Sides of the equivalent ellipse, valid for motion-blurred streaks too.
    xs, ys = xs - xs.mean(), ys - ys.mean()
    a, b, d = xs @ xs / (area - 1) + 1 / 12, xs @ ys / (area - 1), ys @ ys / (area - 1) + 1 / 12
    middle, half = (a + d) / 2, np.hypot((a - d) / 2, b)
    minor, major = 4 * np.sqrt(max(middle - half, 1e-6)), 4 * np.sqrt(max(middle + half, 1e-6))
    contour = max(cv2.findContours(comp, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], key=len)
    hull = np.zeros_like(comp)
    cv2.fillConvexPoly(hull, cv2.convexHull(contour), 255)
    edge = x <= 1 or y <= 1 or x + w >= width - 1 or y + h >= height - 1
    diam = np.nan
    if not edge and major < SHARP * minor and area >= 40:
        diam = _true_diameter(part(y0, y1, x0, x1).astype(float), raw[y0:y1, x0:x1], comp)
    return (c[6], c[7], area, minor, major, edge, area / max(1, cv2.countNonZero(hull)), area / (np.pi / 4 * minor * major), diam, np.nan)


def find_blobs(frame, raw, solid, min_area=12, limit=40) -> np.ndarray:
    labels, found = _components(solid, min_area, limit)
    part = lambda y0, y1, x0, x1: frame[y0:y1, x0:x1]
    return np.array([_blob(part, raw, labels, c, solid.shape) for c in found], float).reshape(-1, COLUMNS)


def detect(frame, lower, upper, kernel, roi=None):
    """Blobs in one working frame. `roi` is (x0, y0, x1, y1) or None."""
    x0, y0, x1, y1 = roi or (0, 0, frame.shape[1], frame.shape[0])
    part = frame[y0:y1, x0:x1]
    raw, solid = make_masks(part, lower, upper, kernel)
    blobs = find_blobs(part, raw, solid)
    blobs[:, X] += x0
    blobs[:, Y] += y0
    return raw, solid, blobs


def _change(frame, before, blob, light, true=lambda part: part) -> float:
    """How much the picture changed under a blob since the frame before, apart from a change of the light.

    `light` is how much brighter each color of the whole frame became. Light can also change in one part of the
    picture only, so the blob's surroundings are tried as well, and the smallest change counts. `true` gives the right colors.
    """
    r = max(2.0, 0.45 * blob[MINOR])
    x0, y0 = (max(0, int(v - 3 * r)) for v in blob[:2])
    x1, y1 = (int(v + 3 * r) + 2 for v in blob[:2])
    step = max(1, int(r / 6))  # a part of the pixels is enough for something large
    now, was = (true(f[y0:y1:step, x0:x1:step]).astype(np.float32) for f in (frame, before))
    away = (np.arange(now.shape[1]) * step + x0 - blob[X]) ** 2 + ((np.arange(now.shape[0]) * step + y0 - blob[Y]) ** 2)[:, None]
    inside, around = away < r * r, away > 4 * r * r
    if not inside.any():
        return np.nan
    gains = [np.ones(3), light]
    if around.any():
        gains.append(np.clip((np.median(now[around], 0) + 1) / (np.median(was[around], 0) + 1), 0.25, 4))
    now, was = now[inside], was[inside]
    return min(float(np.percentile(np.abs(now - np.minimum(was * g, 255)).max(1), 80)) for g in gains)


def _brightness(frame, true=lambda part: part):
    """Typical level of each color in a frame."""
    return np.median(true(frame[::24, ::24]).reshape(-1, 3), 0)


def _add_changes(blobs, last, frame, before, true=lambda part: part, light_of=None):
    """Fill in CHANGE for blobs that could be a ball and were not at the same spot in the frame before."""
    shaped = np.isnan(blobs[:, CHANGE]) & ((blobs[:, SOLIDITY] > 0.8) & (blobs[:, FILL] > 0.8) | (blobs[:, EDGE] > 0))
    if len(last):
        shaped &= np.hypot(*(blobs[:, None, :2] - last[None, :, :2]).transpose(2, 0, 1)).min(1) > 1
    if shaped.any():
        light_of = light_of or (lambda f: _brightness(f, true))
        light = np.clip((light_of(frame) + 1) / (light_of(before) + 1), 0.25, 4)
        blobs[shaped, CHANGE] = [_change(frame, before, b, light, true) for b in blobs[shaped]]


def middle(frames):
    """The median of five pictures, which is the background wherever something only passes by."""
    a, b, c, d, e = frames
    low, high = cv2.min, cv2.max
    a, b, d, e = low(a, b), high(a, b), low(d, e), high(d, e)
    x, y = high(a, d), low(b, e)  # without the lowest and the highest of the four
    return high(low(x, y), low(high(x, y), c))


MOST_BLOBS = 40  # in one frame


class _Finder:
    """Finds blobs in the frames of one video, given in order.

    Every frame is compared on a half-size copy with the last picture of each TILE, which finds everything that moves,
    wherever it is. The ball's color is looked for, at full size, only in tiles that changed, and only the blobs there are
    measured again. So wood or a robot in a color like the ball's costs almost nothing.

    In front of such a thing, the ball and the thing make one large blob. The background, which is learned from a few pictures
    of the last seconds, then shows which part of it is the ball.
    """
    TILE = 64      # pixels
    DIFFERS = 10   # change of a pixel (0 to 255) above the noise of a camera
    LEAST = 2      # changed pixels of the half-size copy in a tile
    LEARN = 15     # frames between two pictures for the background
    MOVES = 0.06   # part of a blob's surroundings that has to change
    PASSES = 20    # changed pixels in a blob that may be a ball in front of it

    def __init__(self, lower, upper, kernel, roi=None, table=None, true=lambda part: part):
        self.color, self.kernel, self.roi, self.true = (np.array(lower, np.uint8), np.array(upper, np.uint8)), kernel, roi, true
        self.element = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kernel, kernel)) if kernel > 1 else None
        self.wanted = self.seen = self.back = None
        self.count, self.past = 0, deque(maxlen=5)
        self.groups = {}   # tiles that belong together (as bytes) -> [(x, y, width, height, area, center x, center y), ...], their blobs, blobs cut out of them
        if table is not None:  # which of the video's own colors become the ball's color
            self.wanted = np.stack([cv2.inRange(cv2.cvtColor(t, cv2.COLOR_BGR2HSV), *self.color) for t in table])
            # Their range before the translation, which leaves only a few pixels to look up.
            own = np.column_stack(np.nonzero(self.wanted)).astype(np.uint8)[None]
            own = cv2.cvtColor(own, cv2.COLOR_BGR2HSV)[0] if own.size else np.zeros((1, 3), np.uint8)
            self.color = own.min(0), own.max(0)

    def _mask(self, piece):
        raw = cv2.inRange(cv2.cvtColor(piece, cv2.COLOR_BGR2HSV), *self.color)
        if self.wanted is not None and (at := cv2.findNonZero(raw)) is not None:
            xs, ys = at.reshape(-1, 2).T
            raw[ys, xs] = self.wanted[tuple(piece[ys, xs].T)]
        return raw

    def _changed(self, piece):
        """Which tiles changed since they were last looked at."""
        h, w = piece.shape[:2]
        half = cv2.resize(piece, ((w + 1) // 2, (h + 1) // 2), interpolation=cv2.INTER_AREA)  # every pixel counts
        if self.seen is None:
            self.seen, self.raw = half, np.zeros((h, w), np.uint8)
            self.has = np.zeros([-(-n // (self.TILE // 2)) for n in half.shape[:2]], bool)
            return np.ones_like(self.has)
        size = self.TILE // 2
        at = cv2.findNonZero(cv2.bitwise_not(cv2.inRange(cv2.absdiff(half, self.seen), (0, 0, 0), (self.DIFFERS,) * 3)))
        if at is None:
            return np.zeros_like(self.has)
        xs, ys = at.reshape(-1, 2).T // size
        changed = np.bincount(ys * self.has.shape[1] + xs, minlength=self.has.size).reshape(self.has.shape) >= self.LEAST
        for r, c in zip(*np.nonzero(changed)):
            at = slice(r * size, (r + 1) * size), slice(c * size, (c + 1) * size)
            self.seen[at] = half[at]
        return changed

    def find(self, frame, before=None):
        """Blobs of the next frame. CHANGE is 0 for those that do not move, and NaN for the others."""
        x0, y0, x1, y1 = self.roi or (0, 0, frame.shape[1], frame.shape[0])
        piece = frame[y0:y1, x0:x1]
        changed, size = self._changed(piece), self.TILE
        touched = np.zeros_like(changed)
        for r in np.flatnonzero(changed.any(1)):
            line = np.flatnonzero(np.diff(np.concatenate([[0], changed[r], [0]])))
            for a, b in zip(line[::2], line[1::2]):  # neighbors in one go
                at = slice(r * size, (r + 1) * size), slice(a * size, b * size)
                self.raw[at] = self._mask(piece[at])
            some = np.add.reduceat(self.raw[r * size:(r + 1) * size].any(0), np.arange(0, piece.shape[1], size)) > 0
            touched[r] = changed[r] & (some | self.has[r])
            self.has[r] = some
        if self.count % self.LEARN == 0 or self.count in (3, 6, 9, 12):  # the first ones sooner, for a ball right at the start
            self.past.append(piece)
            if len(self.past) == 5:
                self.back = middle(self.past)
                self.back_raw = self._mask(self.back)
        self.count += 1
        # Tiles that touch belong together. A group without a change keeps its blobs.
        near = cv2.dilate(touched.astype(np.uint8), _K3)
        n, label = cv2.connectedComponents(self.has.astype(np.uint8), connectivity=8)
        groups = {}
        for g in range(1, n):
            tiles = label == g
            key = tiles.tobytes()
            if key in self.groups and not near[tiles].any():
                places, rows, _ = self.groups[key]
                groups[key] = places, [[*row[:CHANGE], 0.0] for row in rows], []
            else:
                groups[key] = self._group(piece, None if before is None else before[y0:y1, x0:x1], tiles)
        self.groups = groups
        rows = [row for _, some, cut in groups.values() for row in some + cut]
        if len(rows) > MOST_BLOBS:  # the color picks up too much. A ball is among the things that move
            rows = sorted(rows, key=lambda row: (row[CHANGE] == 0, -row[AREA]))[:MOST_BLOBS]
        rows.sort(key=lambda row: -row[AREA])
        out = np.array(rows, float).reshape(-1, COLUMNS)
        out[:, :2] += x0, y0
        return out

    def _group(self, piece, before, tiles):
        """Measures the blobs in some tiles."""
        size, (height, width) = self.TILE, piece.shape[:2]
        rs, cs = np.nonzero(tiles)
        m = self.kernel + 1  # closing must not see the border of the smaller picture
        top, left = max(0, rs.min() * size - m), max(0, cs.min() * size - m)
        bottom, right = min(height, (rs.max() + 1) * size + m), min(width, (cs.max() + 1) * size + m)
        raw = self.raw[top:bottom, left:right]
        if (self.has & ~tiles)[max(0, rs.min() - 1):rs.max() + 2, max(0, cs.min() - 1):cs.max() + 2].any():  # another group is in between
            ours = tiles.astype(np.uint8).repeat(size, 0).repeat(size, 1)[top:bottom, left:right]
            raw = raw * ours
        closed = raw if self.element is None else cv2.morphologyEx(raw, cv2.MORPH_CLOSE, self.element)
        contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        solid = np.zeros_like(raw)
        cv2.drawContours(solid, contours, -1, 255, cv2.FILLED)
        labels, found = _components(solid)
        here, rows, cut = found[:, 1:] + [left, top, 0, 0, 0, left, top], [], []
        old = [(p, row) for places, some, _ in self.groups.values() for p, row in zip(places, some)]
        part = lambda a, b, c, d: self.true(piece[top + a:top + b, left + c:left + d])
        for c, place in zip(found, here):
            x, y, w, h = (int(v) for v in place[:4])
            at = slice(y, y + h), slice(x, x + w)
            differs = None if before is None else cv2.absdiff(piece[at], before[at]).max(2) > self.DIFFERS
            moves = before is None or differs.mean() > self.MOVES
            # Counted in pixels, because a ball changes only a tiny part of a large board.
            if before is not None and self.back is not None and differs.sum() >= self.PASSES and cv2.countNonZero(self.back_raw[at]) > 0.1 * w * h:
                cut += self._in_front(piece, place)
            if not moves and old:  # the same thing as before, which flickers a little
                p, row = min(old, key=lambda o: abs(o[0][5] - place[5]) + abs(o[0][6] - place[6]))
                if np.abs(p[:4] - place[:4]).max() <= 3 and abs(p[4] - place[4]) <= 3 + 0.15 * place[4]:
                    rows.append([place[5], place[6], place[4], *row[MINOR:CHANGE], 0.0])
                    continue
            row = list(_blob(part, raw, labels, c, raw.shape))
            row[X], row[Y] = row[X] + left, row[Y] + top
            row[EDGE] = x <= 1 or y <= 1 or x + w >= width - 1 or y + h >= height - 1
            row[CHANGE] = np.nan if moves else 0.0
            rows.append(row)
        return here, rows, cut

    def _in_front(self, piece, place):
        """The moving parts of a blob that is partly background."""
        height, width = piece.shape[:2]
        x, y, w, h = (int(v) for v in place[:4])
        m = self.kernel + 7
        top, left, bottom, right = max(0, y - m), max(0, x - m), min(height, y + h + m), min(width, x + w + m)
        at = slice(top, bottom), slice(left, right)
        differs = cv2.absdiff(piece[at], self.back[at]).max(2) > self.DIFFERS
        raw = self.raw[at] * differs
        solid = raw if self.element is None else cv2.morphologyEx(raw, cv2.MORPH_CLOSE, self.element)
        labels, found = _components(cv2.morphologyEx(solid, cv2.MORPH_OPEN, _K3))
        part = lambda a, b, c, d: self.true(piece[top + a:top + b, left + c:left + d])
        rows = []
        for c in found[:3]:
            row = list(_blob(part, raw, labels, c, raw.shape))
            row[X], row[Y], row[EDGE], row[DIAM] = row[X] + left, row[Y] + top, IN_FRONT, np.nan
            if row[SOLIDITY] > 0.8 and row[FILL] > 0.8 and row[AREA] < 0.8 * place[4] and 0 < left and right < width and 0 < top and bottom < height:
                rows.append(row)
        return rows


def detect_video(path, lower, upper, kernel, roi=None, progress=None, stills=None) -> list[np.ndarray]:
    """Blobs of every frame. `path` can also be a vid.Video, which is read much faster. `stills` is a vid.Stills that samples the background.

    `progress(frames done)` is called a few times a second. If it raises an error, such as when the user cancels, everything stops.
    """
    frames = vid.Frames(path) if isinstance(path, vid.Video) else None
    source = iter(frames) if frames else vid.iter_frames(path)
    true = frames.true if frames else lambda part: part
    finder = _Finder(lower, upper, kernel, roi, frames.table if frames else None, true)
    out, before, last = [], None, time.monotonic()
    known = deque(maxlen=2)  # brightness of the last frames: (frame, brightness)

    def light_of(frame):
        for f, value in known:
            if f is frame:
                return value
        known.append((frame, _brightness(frame, true)))
        return known[-1][1]

    threads = cv2.getNumThreads()
    cv2.setNumThreads(2)  # the pictures are small, and FFmpeg needs the other cores
    try:
        for frame in source:
            if stills is not None and len(out) % stills.every == 0:
                stills.offer(len(out), true(frame))
            blobs = finder.find(frame, before)
            if before is not None and len(blobs):
                _add_changes(blobs, out[-1], frame, before, true, light_of)
            out.append(blobs)
            before = frame
            if progress and time.monotonic() - last > 0.3:
                last = time.monotonic()
                progress(len(out))
    finally:
        cv2.setNumThreads(threads)
        source.close()
    if frames and frames.fast and len(out) != path.frames:  # not the frames that the rest of the app counts
        vid.read_slowly(path)
        return detect_video(path, lower, upper, kernel, roi, progress, stills.again() if stills else None)
    return out


def too_much(detections) -> bool:
    """Whether the color setting picks up so much that a ball could be missed."""
    return bool(detections) and float(np.median([len(b) for b in detections])) >= 0.9 * MOST_BLOBS


def ball_like(blobs, ball_px, size_range=(0.6, 1.6)) -> np.ndarray:
    """Blobs with the size and shape of a ball or its motion-blur streak.

    Blobs cut off by the border have no lower limit: they help to follow the
    ball but are never measured.
    """
    if len(blobs) == 0:
        return blobs
    minor, major, edge = blobs[:, MINOR], blobs[:, MAJOR], blobs[:, EDGE] > 0
    small = (minor >= size_range[0] * ball_px) & (blobs[:, SOLIDITY] > 0.8) & (blobs[:, FILL] > 0.8)
    return blobs[(minor <= size_range[1] * ball_px) & (major <= 8 * ball_px) & (small | edge) & (blobs[:, EDGE] != IN_FRONT)]


def without_flashes(detections, t, geom) -> list[np.ndarray]:
    """The detections without things that only seem to appear, because the light changed.

    A color close to the ball's can cross the limit for a few frames while the picture hardly changes. And a
    reflection can blink on and off at one spot. Blobs that stay in place from frame to frame form a stay, which is
    judged as a whole, so a ball that waits and is then launched is not affected. Blobs that sit still get a CHANGE of 0.
    """
    detections = [b if b.shape[1] == COLUMNS else np.column_stack([b, np.full((len(b), COLUMNS - b.shape[1]), np.nan)])
                  for b in detections]
    stays, last = [], []   # a stay: [x, y, first frame, its change, ball size, [(frame, row), ...]]
    for f, blobs in enumerate(detections):
        now, sizes = [], BALL_IN * geom.ppi_at(blobs[:, :2])
        for j, b in enumerate(blobs):
            x, y = float(b[X]), float(b[Y])
            same = min(last, key=lambda s: hypot(s[0] - x, s[1] - y), default=None)
            if same is None or not hypot(same[0] - x, same[1] - y) <= 0.3 * sizes[j]:
                same = [x, y, f, b[CHANGE], sizes[j], []]
                stays.append(same)
            same[:2] = x, y
            same[5].append((f, j))
            now.append(same)
        last = now
    # Something that stays longer does not move, or comes into view slowly, which the later checks handle.
    brief = [s for s in stays if len(s[5]) <= BRIEF]
    gone = [s for s in brief if s[3] < MIN_CHANGE] + _blinking([s for s in brief if s[3] >= MIN_CHANGE], t)
    drop = {}
    for s in gone:
        for f, j in s[5]:
            drop.setdefault(f, []).append(j)
    out = [b.copy() for b in detections]
    for s in stays:
        if len(s[5]) > 1:
            for f, j in s[5]:
                out[f][j, CHANGE] = 0  # it sits still, whatever it is, so _pairs must not use it
    return [np.delete(b, drop[f], 0) if f in drop else b for f, b in enumerate(out)]


def _blinking(short, t) -> list:
    """Short stays at a spot where something appears at least 4 times within half a second.

    A launcher can put balls through the same spot too, but not that fast.
    """
    if len(short) < 4:
        return []
    at, when = np.array([s[:2] for s in short]), t[np.minimum([s[2] for s in short], len(t) - 1)]
    out = []
    for i, s in enumerate(short):
        near = np.sort(when[np.hypot(*(at - at[i]).T) <= 0.25 * s[4]])
        first = np.searchsorted(near, when[i])
        if any(k >= 0 and k + 3 < len(near) and near[k + 3] - near[k] <= 0.5 for k in range(first - 3, first + 1)):
            out.append(s)
    return out


def too_wide(blobs, ball_px, size_range=(0.6, 1.6)) -> np.ndarray:
    """Blobs a bit larger than a ball may be, marked with EDGE = 2, and those IN_FRONT of something in the same color.

    A blurred ball looks much wider in front of something dark, such as a TV, than in front of a white wall.
    """
    if len(blobs) == 0:
        return blobs
    wide = blobs[:, MINOR] / ball_px
    front = blobs[:, EDGE] == IN_FRONT
    ok = (((wide > size_range[1]) | front & (wide >= size_range[0])) & (wide <= WIDE) & (blobs[:, MAJOR] <= 8 * ball_px) & (blobs[:, SOLIDITY] > 0.8)
          & (blobs[:, FILL] > 0.8) & ~(blobs[:, CHANGE] < MIN_CHANGE))
    out = blobs[ok].copy()
    out[out[:, EDGE] != IN_FRONT, EDGE] = 2
    return out


# ------------------------------------------------------------------ tracking
@dataclass
class Track:
    frames: list = field(default_factory=list)
    blobs: list = field(default_factory=list)
    ball: float = 0.0     # expected ball diameter in pixels at the last position
    joins: list = field(default_factory=list)  # (last frame before, first frame after) each gap
    until: int | None = None  # last frame to judge the ball by, if it was then only followed through blobs too wide for it
    left: int | None = None   # last frame before it left the picture, if it came back but not exactly enough to measure across

    def add(self, frame, blob, ball):
        self.frames.append(int(frame))
        self.blobs.append(blob)
        self.ball = float(ball)

    def join(self, other, mark=True):
        if mark:
            self.joins.append((self.frames[-1], other.frames[0]))
        self.joins += other.joins
        self.until = other.until if self.until is None else self.until
        self.left = other.left if self.left is None else self.left
        self.frames += other.frames
        self.blobs += other.blobs
        self.ball = other.ball

    @property
    def key(self):
        """Identifies the track while the user edits it."""
        return f"{self.frames[0]}:{self.blobs[0][X]:.0f}:{self.blobs[0][Y]:.0f}"

    def velocity(self, t, at_end=True):
        """Pixels per second over up to 3 steps at either end."""
        k = min(3, len(self.frames) - 1)
        i, j = (-1 - k, -1) if at_end else (0, k)
        return (self.blobs[j][:2] - self.blobs[i][:2]) / (t[self.frames[j]] - t[self.frames[i]])


def link_tracks(detections, t, geom, size_range=(0.6, 1.6), bounds=None, apart=frozenset()) -> list[Track]:
    """Follow every ball, including several at once and through short gaps.

    A track starts from three detections that agree on a velocity, which stops
    one ball's first detection from being joined to another ball. After that,
    detections are assigned to all predictions together. `bounds` is the visible
    area (x0, y0, x1, y1). `apart` holds keys of tracks that must not be joined
    to a later piece.
    """
    if not isinstance(geom, Geometry):
        geom = Geometry(float(geom))
    step = float(np.median(np.diff(t)))
    max_gap = max(MAX_GAP_S, 3.5 * step)
    detections = without_flashes(detections, t, geom)
    active, done, loose = [], [], []  # loose: unassigned (frame, blob)
    passed = []                       # detections that never became part of a track
    for f in range(min(len(detections), len(t))):
        blobs = detections[f]
        expected = BALL_IN * geom.ppi_at(blobs[:, :2])
        blobs, wide = ball_like(blobs, expected, size_range), too_wide(blobs, expected, size_range)
        normal, blobs = len(blobs), np.concatenate([blobs, wide])
        size = BALL_IN * geom.ppi_at(blobs[:, :2])  # expected ball at each blob
        done += [k for k in active if t[f] - t[k.frames[-1]] > max_gap]
        active = [k for k in active if t[f] - t[k.frames[-1]] <= max_gap]
        free = set(range(normal))  # a blob that is too wide never starts a track
        if active and len(blobs):
            cost = np.full((len(active), len(blobs)), 1e6)
            for i, k in enumerate(active):
                v, gap = k.velocity(t), t[f] - t[k.frames[-1]]
                dist = np.hypot(*(blobs[:, :2] - k.blobs[-1][:2] - v * gap).T)
                fall = [0, G / 2 * gap ** 2 * 12 * k.ball / BALL_IN]
                dist[normal:] = np.hypot(*(blobs[normal:, :2] - k.blobs[-1][:2] - v * gap - fall).T)
                near = 1.2 * k.ball + 0.45 * np.hypot(*v) * gap
                ok = dist <= near
                # One that is too wide must fit the motion better, and is taken only if there is no normal one.
                ok[normal:] = (dist[normal:] <= 0.7 * near) & (len(k.frames) > 3) & (np.hypot(*v) > k.ball / 0.2)
                cost[i, ok] = dist[ok] + near * (np.arange(len(blobs)) >= normal)[ok]
            for i, j in zip(*linear_sum_assignment(cost)):
                if cost[i, j] < 1e6:
                    active[i].add(f, blobs[j], size[j])
                    free.discard(j)
        # Start new tracks from three loose detections with a steady velocity.
        passed += [(g, b) for g, b in loose if t[f] - t[g] > 4.5 * step]
        loose = [(g, b) for g, b in loose if t[f] - t[g] <= 4.5 * step]
        for j in sorted(free, key=lambda j: abs(blobs[j][MINOR] - size[j]))[:15]:
            best, ball = None, size[j]
            for mi, (m, bm) in enumerate(loose):
                if m == f:
                    continue
                v = (blobs[j][:2] - bm[:2]) / (t[f] - t[m])
                if np.hypot(*v) > MAX_SPEED * 12 * ball / BALL_IN:
                    continue
                for ai, (a, ba) in enumerate(loose):
                    if a >= m:
                        continue
                    miss = np.hypot(*(bm[:2] - v * (t[m] - t[a]) - ba[:2]))
                    if miss < 0.35 * ball + 0.15 * np.hypot(*v) * (t[m] - t[a]):
                        score = miss + 0.5 * ball * (f - a - 2)  # prefer no gaps
                        if best is None or score < best[0]:
                            best = (score, ai, mi)
            if best:
                k = Track()
                for g, b in (loose[best[1]], loose[best[2]], (f, blobs[j])):
                    k.add(g, b, ball)
                active.append(k)
                loose = [p for i, p in enumerate(loose) if i not in best[1:]]
            else:
                loose.append((f, blobs[j]))
    whole = done + active
    for k in whole:
        while k.blobs[-1][EDGE] >= 2:  # nothing after them confirms that they were the ball
            k.frames.pop(), k.blobs.pop()
        # The ball looks different after such a stretch, so the points before it decide whether it is a ball.
        seen = [f for f, b in zip(k.frames, k.blobs) if b[EDGE] < 2]
        k.until = next((a for a, b in zip(seen, seen[1:]) if t[b] - t[a] > max_gap), None)
        if k.until is not None and k.key in apart:  # split there by the user
            n = next(i for i, (f, b) in enumerate(zip(k.frames, k.blobs)) if f > k.until and b[EDGE] < 2)
            whole.append(replace(k, frames=k.frames[n:], blobs=k.blobs[n:], joins=[], until=None, left=None))
            n = k.frames.index(k.until) + 1
            k.frames, k.blobs, k.until = k.frames[:n], k.blobs[:n], None
    tracks = _rejoin(_join(whole, t, apart), t, geom, bounds, apart)
    return tracks + [k for k in _pairs(passed + loose, t, geom) if not _came_back(tracks, k, t, bounds, apart)]


def _pairs(loose, t, geom) -> list[Track]:
    """Tracks for balls seen only twice, from the detections no track used.

    Both sightings must be in neighbouring frames, look alike, not sit still and be a plausible
    distance apart, so that specks of noise do not turn into shots. Wood or skin often stays close to the ball's
    color, and only its shape flickers between ball-like and not.
    """
    loose = [(f, b) for f, b in loose if not b[CHANGE] < MIN_CHANGE]
    options = []
    for i, (f, a) in enumerate(loose):
        for j, (g, b) in enumerate(loose):
            if not 0 < g - f <= 2 or a[EDGE] + b[EDGE] == 2 or max(a[MINOR], b[MINOR]) > 1.4 * min(a[MINOR], b[MINOR]):
                continue
            feet = np.hypot(*(geom.to_ft(b[:2]) - geom.to_ft(a[:2])))
            if feet * 12 > 1 and feet / (t[g] - t[f]) < MAX_SPEED:
                options.append((g - f, feet, i, j))
    out, taken = [], set()
    for _, _, i, j in sorted(options):
        if not taken & {i, j}:
            taken |= {i, j}
            k = Track()
            for f, b in (loose[i], loose[j]):
                k.add(f, b, BALL_IN * geom.ppi_at(b[:2]))
            out.append(k)
    return out


def _join(tracks, t, apart=frozenset()) -> list[Track]:
    """Reconnect pieces of one flight split by a bounce or a longer gap.

    A ball leaving the picture and another one entering at the same place must
    stay separate, so pieces are not joined across the border, nor when the
    second piece is faster (a bounce only slows a ball down).
    """
    tracks = sorted(tracks, key=lambda k: k.frames[0])
    out = []
    for k in tracks:
        best = None
        for p in out:
            still = 3 * 12 * p.ball / BALL_IN  # 3 ft/s in pixels per second
            if p.key in apart:
                continue
            gap = t[k.frames[0]] - t[p.frames[-1]]
            if not 0 < gap <= 0.12:
                continue
            if p.blobs[-1][EDGE] or k.blobs[0][EDGE]:
                continue
            v0, v1 = np.hypot(*p.velocity(t)), np.hypot(*k.velocity(t, at_end=False))
            most = v0
            if p.velocity(t)[1] > 0:  # already falling, so it gets faster while it is hidden
                span = lambda x, i, j: (t[x.frames[i]] + t[x.frames[j]]) / 2
                later = span(k, 0, min(3, len(k.frames) - 1)) - span(p, -1 - min(3, len(p.frames) - 1), -1)
                most = np.hypot(*(p.velocity(t) + [0, G * 12 * p.ball / BALL_IN * later]))
            if v0 > still and v1 > 1.3 * most:
                continue
            speed = max(v0, v1)
            dist = np.hypot(*(k.blobs[0][:2] - p.blobs[-1][:2]))
            if dist <= p.ball + 1.3 * speed * gap and (best is None or dist < best[0]):
                best = (dist, p, v0 > still)
        if best:
            best[1].join(k, mark=best[2])  # a ball waiting to be launched is not a gap
        else:
            out.append(k)
    return out


MAX_AWAY_S = 1.6      # longest time out of the picture that can be bridged
MAX_HIDDEN_S = 0.35   # longest time unseen inside the picture
SURE_IN = 1.0         # inches: if every point near a gap is this close to one curve, it is surely the same ball


def _rejoin(tracks, t, geom, bounds, apart) -> list[Track]:
    """Reconnect a ball that left the picture, or was hidden, and came back.

    The first piece's motion is continued with gravity and drag. The later piece
    must be where, and move as, that prediction says.
    """
    tracks = sorted(tracks, key=lambda k: k.frames[0])
    clear = {}
    for k in tracks:
        whole = [i for i, b in enumerate(k.blobs) if not b[EDGE]]
        clear[id(k)] = whole if len(whole) > 2 or len(k.blobs) > 4 else list(range(len(k.blobs)))
    motion = {}

    def last_motion(p):
        """Drag fit of the final free-flight stretch of p, as (start time, params)."""
        i = [i for i, b in enumerate(p.blobs) if b[EDGE] not in (1, IN_FRONT)]
        while len(i) >= 6:
            tt, xy = t[[p.frames[j] for j in i]], geom.to_ft(np.array([p.blobs[j][:2] for j in i]))
            start, end, _ = _flight(tt, xy)
            if end < len(i):
                i = i[end:]
                continue
            i, tt, xy = i[start:], tt[start:], xy[start:]
            if len(i) < 6 or np.ptp(xy, axis=0).max() < 0.5 or tt[-1] - tt[0] > MAX_FLIGHT:
                return None
            quad = fit_quadratic(tt - tt[0], xy, 0.03)
            fit = fit_drag(tt - tt[0], xy, quad, 0.03)
            return (tt[0], fit.params) if fit and fit.speed > 3 else None
        return None

    out = []
    for k in tracks:
        best, idx = None, clear[id(k)][:6]
        if len(idx) >= 2:
            when = t[[k.frames[i] for i in idx]]
            seen = geom.to_ft(np.array([k.blobs[i][:2] for i in idx]))
            v_seen = np.array([np.polyfit(when - when[0], seen[:, a], 1)[0] for a in (0, 1)])
            for p in out:
                gap = t[k.frames[0]] - t[p.frames[-1]]
                if not 0 < gap <= MAX_AWAY_S or p.key in apart or np.hypot(*v_seen) < 3:
                    continue
                if (id(p), len(p.frames)) not in motion:
                    motion[id(p), len(p.frames)] = last_motion(p)
                m = motion[id(p), len(p.frames)]
                if m is None:
                    continue
                if gap > MAX_HIDDEN_S:  # only plausible if it was out of the picture
                    middle = geom.to_px(drag_path(m[1], [(t[k.frames[0]] + t[p.frames[-1]]) / 2 - m[0]])[0])
                    if bounds is None or (bounds[0] <= middle[0] <= bounds[2] and bounds[1] <= middle[1] <= bounds[3]):
                        continue
                path = drag_path(m[1], when - m[0])
                v_path = (path[-1] - path[0]) / (when[-1] - when[0])
                miss = np.hypot(*(path - seen).mean(0))
                dv = np.hypot(*(v_path - v_seen))
                if miss < 0.4 + 0.9 * gap and dv < max(4.0, 0.25 * np.hypot(*v_path)):
                    score = miss + 0.1 * dv
                    if best is None or score < best[0]:
                        best = (score, p)
        if best:
            best[1].join(k)
        elif not _came_back(out, k, t, bounds, apart):
            out.append(k)
    return out


def _came_back(tracks, k, t, bounds, apart) -> bool:
    """If k is one of the tracks coming back over the top of the picture, joins it to that track."""
    back = [(abs(np.log(r)), i) for i, p in enumerate(tracks) if p.key not in apart and (r := _over_the_top(p, k, t, bounds))]
    if not back:
        return False
    p = tracks[min(back)[1]]
    p.until = p.frames[-1] if p.until is None else p.until
    p.left = p.frames[-1] if p.left is None else p.left
    p.join(k)
    return True


def _over_the_top(p, k, t, bounds) -> float | None:
    """If k can be ball p coming back down after it left over the top of the picture: its time away, relative to a free
    flight straight up and down. None if not.

    A ball that also flies toward the camera or away from it does not follow the predicted path closely, so this only
    checks the edge, the direction and roughly the time and speed.
    """
    gap = t[k.frames[0]] - t[p.frames[-1]]
    if bounds is None or bounds[1] > 0 or not 0 < gap <= MAX_AWAY_S or len(p.frames) < MIN_POINTS or k.blobs[0][EDGE] >= 2:
        return None
    whole = [i for i, b in enumerate(p.blobs) if b[EDGE] != 1][-6:]  # a ball cut off by the edge seems to slow down
    ends = [i for i, b in enumerate(k.blobs) if b[EDGE] != 1][:6]
    ends = ends if len(ends) > 1 else list(range(min(len(k.blobs), 6)))
    if len(whole) < 3 or len(ends) < 2:  # one sighting has no direction
        return None

    def motion(track, idx):
        tt, xy = t[[track.frames[i] for i in idx]], np.array([track.blobs[i][:2] for i in idx])
        return np.polyfit(tt - tt[0], xy, 1)[0], xy, tt
    (out_v, xy, tt), (in_v, seen, when) = motion(p, whole), motion(k, ends)
    pull = G * 12 * p.ball / BALL_IN                       # gravity in pixels
    up = -out_v[1] - pull * (tt[-1] - tt[0]) / 2           # speed upward at the last whole sighting
    if up <= 0 or in_v[1] <= 0 or in_v[0] * out_v[0] <= 0:
        return None
    away = when[0] - tt[-1]
    if (xy[-1, 1] - up * (t[p.frames[-1]] - tt[-1]) > 3 * p.ball or seen[0, 1] > 6 * k.ball or seen[-1, 0] == xy[-1, 0]):
        return None
    ratio = away / (2 * up / pull)
    across = (seen[0, 0] - xy[-1, 0]) / (out_v[0] * away)
    return float(ratio) if 0.4 < ratio < 1.6 and 0.5 < across < 2 and 0.4 < in_v[1] / up < 2.5 else None


# ------------------------------------------------------------------- fitting
@dataclass
class Fit:
    params: np.ndarray    # quadratic: ax, vx, x0, ay, vy, y0.  drag: x0, y0, vx, vy, k
    vx: float
    vy: float
    rms_in: float
    used: np.ndarray      # mask over the shot's points
    speed_err: float = float("nan")  # ft/s, the likely error (see likely_error)
    angle_err: float = float("nan")  # degrees
    gravity: bool = False  # the curve was given gravity, because too few points show it

    @property
    def speed(self):
        return float(np.hypot(self.vx, self.vy))

    @property
    def angle(self):
        return float(np.degrees(np.arctan2(self.vy, abs(self.vx))))


def _inliers(err, used, floor_ft):
    return err <= max(floor_ft, 4 * np.median(err[used]))


def fit_quadratic(t, xy, floor_ft) -> Fit:
    """Separate x(t) and y(t) quadratics with outlier rejection.

    Starts from the three-point curve with the smallest median error, so even a
    couple of bad points in a short track cannot pull the fit.
    """
    n = len(t)
    A = np.column_stack([t ** 2, t, np.ones(n)])
    rng = np.random.default_rng(0)
    best, used = np.inf, np.ones(n, bool)
    for _ in range(120 if n >= 6 else 0):
        i = rng.choice(n, 3, replace=False)
        if np.ptp(t[i]) < 0.4 * np.ptp(t):
            continue
        err = np.hypot(*(A @ np.linalg.solve(A[i], xy[i]) - xy).T)
        if np.median(err) < best:
            best, used = np.median(err), err <= max(2 * floor_ft, 5 * np.median(err))
    for _ in range(6):
        c = np.linalg.lstsq(A[used], xy[used], rcond=None)[0]
        err = np.hypot(*(A @ c - xy).T)
        new = _inliers(err, used, floor_ft)
        if (new == used).all() or new.sum() < MIN_POINTS:
            break
        used = new
    return Fit(np.concatenate([c[:, 0], c[:, 1]]), float(c[1, 0]), float(c[1, 1]),
               float(np.sqrt(np.mean(err[used] ** 2)) * 12), used)


def fit_gravity(t, xy) -> Fit:
    """A straight line plus gravity, which needs only two points."""
    fall = np.column_stack([np.zeros(len(t)), -G / 2 * t ** 2])
    c = np.linalg.lstsq(np.column_stack([t, np.ones(len(t))]), xy - fall, rcond=None)[0]
    err = np.hypot(*(np.outer(t, c[0]) + c[1] + fall - xy).T)
    return Fit(np.array([0, *c[:, 0], -G / 2, *c[:, 1]]), float(c[0, 0]), float(c[0, 1]),
               float(np.sqrt(np.mean(err ** 2)) * 12), np.ones(len(t), bool), gravity=True)


STEP_S = 0.02  # seconds between the computed points of a flight


def drag_path(params, t):
    """Positions for one or many (x0, y0, vx, vy, k) rows, by RK4. t starts >= 0.

    The path is computed every STEP_S and is smooth in between, so the times in `t` cost almost nothing. Both together are
    exact to about a hundred-thousandth of a foot.
    """
    rows = np.atleast_2d(np.asarray(params, float)).tolist()
    t = np.asarray(t, float)
    n = max(1, int(np.ceil(t.max() / STEP_S - 1e-9))) if len(t) else 1
    h, half, sixth, track = STEP_S, STEP_S / 2, STEP_S / 6, []  # x, y, their speeds and their accelerations
    for x, y, u, v, k in rows:  # plain numbers are faster here than short arrays
        for i in range(n + 1):
            d = -k * sqrt(u * u + v * v)
            a1, b1 = d * u, d * v - G
            track.append((x, y, u, v, a1, b1))
            u2, v2 = u + half * a1, v + half * b1
            d = -k * sqrt(u2 * u2 + v2 * v2)
            a2, b2 = d * u2, d * v2 - G
            u3, v3 = u + half * a2, v + half * b2
            d = -k * sqrt(u3 * u3 + v3 * v3)
            a3, b3 = d * u3, d * v3 - G
            u4, v4 = u + h * a3, v + h * b3
            d = -k * sqrt(u4 * u4 + v4 * v4)
            x += sixth * (u + 2 * (u2 + u3) + u4)
            y += sixth * (v + 2 * (v2 + v3) + v4)
            u, v = u + sixth * (a1 + 2 * (a2 + a3) + d * u4), v + sixth * (b1 + 2 * (b2 + b3) + d * v4 - G)
    track = np.array(track).reshape(len(rows), n + 1, 6).transpose(1, 2, 0)
    at = np.minimum((t / h).astype(int), n - 1)
    s = (t / h - at)[:, None, None]
    a, b = track[at], track[at + 1]
    # Quintic Hermite: the curve with the right places, speeds and accelerations at both ends.
    s3, s4, s5 = s ** 3, s ** 4, s ** 5
    out = ((1 - 10 * s3 + 15 * s4 - 6 * s5) * a[:, :2] + (10 * s3 - 15 * s4 + 6 * s5) * b[:, :2]
           + h * ((s - 6 * s3 + 8 * s4 - 3 * s5) * a[:, 2:4] + (-4 * s3 + 7 * s4 - 3 * s5) * b[:, 2:4])
           + h * h / 2 * ((s ** 2 - 3 * s3 + 3 * s4 - s5) * a[:, 4:] + (s3 - 2 * s4 + s5) * b[:, 4:])).transpose(2, 0, 1)
    return out if np.ndim(params) == 2 else out[0]


DRAG_PRIOR = 0.003 / 0.03


def fit_drag(t, xy, start: Fit, floor_ft) -> Fit | None:
    """Gravity plus drag proportional to speed squared, over the whole flight."""
    if len(t) < MIN_POINTS + 1:
        return None
    p = np.array([start.params[2], start.params[5], start.vx, start.vy, NOMINAL_K])
    used = np.ones(len(t), bool)
    eps = np.array([1e-4, 1e-4, 1e-3, 1e-3, 1e-5])
    # A short flight barely constrains drag, so it leans gently on a typical value.
    prior = DRAG_PRIOR

    last = [None, None]  # the parameters tried last, and their paths

    def paths(q):
        """The path for q, and for a small change of each parameter. Together they take no longer than one."""
        if last[0] is None or not np.array_equal(last[0], q):
            last[:] = q.copy(), drag_path(np.vstack([q, q + np.diag(eps)]), t[used])
        return last[1]

    def residuals(q):
        return np.append((paths(q)[0] - xy[used]).ravel(), prior * (q[4] - NOMINAL_K))

    def jacobian(q):
        some = paths(q)
        J = ((some[1:] - some[0]).reshape(5, -1) / eps[:, None]).T
        return np.vstack([J, [0, 0, 0, 0, prior]])

    p[4] = NOMINAL_K
    for _ in range(4):
        p = least_squares(residuals, p, jacobian, loss="soft_l1", f_scale=0.02, x_scale=[1, 1, 10, 10, 0.02],
                          bounds=([-np.inf] * 4 + [0], [np.inf] * 4 + [0.3])).x
        err = np.hypot(*(drag_path(p, t) - xy).T)
        new = _inliers(err, used, floor_ft)
        if (new == used).all() or new.sum() < MIN_POINTS + 1:
            break
        used, last[0] = new, None
    return Fit(p, float(p[2]), float(p[3]), float(np.sqrt(np.mean(err[used] ** 2)) * 12), used)


def size_off(width_in, blur=1.0) -> float:
    """How far off the scale likely is, as a part of the speed, if the ball looks `width_in` wide. 0 if that is about right."""
    ratio = width_in / (BALL_IN * LOOKS)
    off = max(ratio, 1 / ratio) - 1
    return off if off > SIZE_SLACK + 0.1 * (blur - 1) else 0.0


def _scatter(fit, unknowns, jitter_ft):
    """(typical error of a point in feet, how sure that is in degrees of freedom).

    A few points can lie on a curve by luck, so the scatter seen is mixed with the scatter to expect.
    """
    free = max(2 * int(fit.used.sum()) - unknowns, 0)
    seen = 2 * (fit.rms_in / 12) ** 2 * fit.used.sum() / 2
    return float(np.sqrt((seen + 4 * jitter_ft ** 2) / (free + 4))), free + 4


def likely_error(t, xy, fit: Fit, jitter_ft, scale_off=0.0) -> Fit:
    """`fit` with its likely error in speed and angle, 9 times in 10.

    The error comes from the number of points, the time they cover, their scatter and the blur (in `jitter_ft`).
    `scale_off` is the likely relative error of the scale, which changes the speed but not the angle.
    """
    used, away, v = fit.used, np.zeros(2), np.array([fit.vx, fit.vy])
    if len(fit.params) == 6:
        sigma, free = _scatter(fit, 4 if fit.gravity else 6, jitter_ft)
        A = np.column_stack([t, np.ones(len(t))] if fit.gravity else [t, t ** 2, np.ones(len(t))])[used]
        slope = np.linalg.pinv(A)[0]
        cov = np.eye(2) * (sigma * np.linalg.norm(slope)) ** 2
        # A parabola cannot follow drag exactly: the miss on the path of a ball with high drag.
        path = drag_path([0, 0, *v, MOST_K], t[used])
        away = slope @ (path + [0, G / 2] * t[used, None] ** 2 if fit.gravity else path) - v
    else:
        sigma, free = _scatter(fit, 5, jitter_ft)
        eps = np.array([1e-4, 1e-4, 1e-3, 1e-3, 1e-5])
        paths = drag_path(np.vstack([fit.params, fit.params + np.diag(eps)]), t[used])
        J = np.vstack([((paths[1:] - paths[0]).reshape(5, -1) / eps[:, None]).T, [0, 0, 0, 0, DRAG_PRIOR]])
        # Neighbouring points that miss the curve together count as fewer points.
        miss = xy[used] - paths[0]
        alike = float(np.clip((miss[1:] * miss[:-1]).sum() / max((miss ** 2).sum(), 1e-12), 0, 0.9))
        cov = np.linalg.pinv(J.T @ J)[2:4, 2:4] * sigma ** 2 * (1 + alike) / (1 - alike)
    speed = max(fit.speed, 1e-6)
    along = v / speed
    across = np.array([-along[1], along[0]])
    times = student_t.ppf(0.95, free)
    speed_err = np.sqrt(times ** 2 * along @ cov @ along + (along @ away) ** 2 + (scale_off * speed) ** 2 + (FLOOR_SPEED * speed) ** 2)
    angle_err = np.sqrt(times ** 2 * across @ cov @ across + (across @ away) ** 2) / speed
    angle_err = np.hypot(angle_err, np.radians(FLOOR_ANGLE))
    return replace(fit, speed_err=float(speed_err), angle_err=float(np.degrees(min(angle_err, np.pi))))


# --------------------------------------------------------------------- shots
@dataclass(frozen=True)
class Limits:
    """How accurate a measurement must be for each level. The defaults of Advanced Settings."""
    good_speed: float = 5.0    # percent
    good_angle: float = 2.0    # degrees
    fair_speed: float = 10.0
    fair_angle: float = 4.0
    differ_note: float = 7.0   # percent between the two fits' speeds
    differ_low: float = 15.0


@dataclass
class Grade:
    """How accurate a shot's measurement is. This never decides whether it is a shot."""
    level: str
    problems: dict  # kind -> text, reasons for Low Confidence, or for Fair the main one
    notes: dict     # kind -> text, worth knowing


@dataclass
class Shot:
    track: Track
    frames: np.ndarray       # usable flight points, first one is the release point
    px: np.ndarray
    t: np.ndarray            # seconds since the first clear point
    xy: np.ndarray           # feet from the first clear point
    blobs: np.ndarray
    early: Fit | None        # quadratics over the early window; None if there are too few points
    n_early: int
    drag: Fit | None         # drag model over the whole flight
    warnings: list[str]      # problems that the likely error does not include
    origin: np.ndarray       # pixel position of xy = (0, 0)
    travel_in: float = 0.0   # larger of the horizontal and vertical extents
    added: bool = False      # rejected by the checks, then added back by the user
    note: str = ""           # why a shot without a measurement needs review
    was: Rejected | None = None  # for an added shot: how it was rejected
    extended: float = 0.0    # seconds the early window was lengthened to reach enough points
    blur: float = 1.0        # typical length to width ratio of the ball in the early window
    size_in: float = BALL_IN  # typical apparent width of the ball in the early window
    ramp: bool = False       # its speed changed suddenly without a change of direction
    unsure: str = ""         # why its motion cannot show that it is a ball
    rough: bool = False      # few points that jitter could change a lot, so other checks decide if it is a shot
    normal: np.ndarray | None = None  # mask over the points: those where the ball has its usual size
    span: tuple | None = None  # (first, last) frame of the flight, if it is longer than the measured points
    why: dict = field(default_factory=dict)  # frame -> why that point of the track is not measured

    @property
    def key(self):
        return self.track.key

    @property
    def came_back(self) -> bool:
        """Whether the ball left the picture and came back. Only the first part is measured."""
        return any(f > last_measured(self.track) and not b[EDGE] for f, b in zip(self.track.frames, self.track.blobs))

    def in_flight(self, frame) -> bool:
        """Whether a point is part of the flight, even if its place is too uncertain to be measured."""
        first, last = self.span or (self.frames[0], self.frames[-1])
        return bool(first <= frame <= last)

    def reason(self, frame) -> str:
        """Why a point of the track is not measured."""
        return self.why.get(int(frame)) or (BEFORE if frame < self.frames[0] else AFTER if frame > self.frames[-1] else SHIFTED)

    @property
    def joins(self):
        """Gaps bridged inside the measured flight."""
        return [j for j in self.track.joins if self.frames[0] <= j[0] and j[1] <= self.frames[-1]]

    @property
    def unsure_joins(self):
        """The joins that a person should check. The others are clear: The ball was unseen for a moment, and the points right before and
        after that lie on one smooth curve. The fit of the whole flight would not do, because it can drift away near the end of a long one.
        """
        out = []
        for a, b in self.joins:
            i, j = np.searchsorted(self.frames, [a + 1, b])  # the first point after the gap is j, the last before it is i - 1
            near = np.r_[max(0, i - 6):i, j:min(len(self.t), j + 6)]
            if i >= 3 and len(self.t) - j >= 3 and len(near) >= 8 and self.t[j] - self.t[i - 1] <= MAX_HIDDEN_S:
                when = self.t[near] - self.t[j]
                miss = [np.polyval(np.polyfit(when, v, 2), when) - v for v in self.xy[near].T]
                if np.hypot(*miss).max() * 12 <= SURE_IN:
                    continue
            out.append((a, b))
        return out

    def curve_px(self, geom, model) -> np.ndarray:
        return geom.to_px(geom.to_ft(self.origin) + self.curve(model))

    def fit(self, model) -> Fit | None:
        return self.drag if model == "drag" and self.drag else self.early

    @property
    def full_flight(self) -> np.ndarray | None:
        """The drag model's path in feet, for drawing, or None if it does not follow the ball well.

        It does if 9 of 10 points, including those that the fit ignored, are within a ball's width of it.
        """
        if self.early is None or not self.drag:
            return None
        miss = np.hypot(*(drag_path(self.drag.params, self.t) - self.xy).T) * 12
        return self.curve("drag") if np.percentile(miss, 90) <= BALL_IN else None

    @property
    def differ(self) -> float:
        """How much higher the speed of the drag model is than that of the early window, in percent."""
        if not self.drag or self.early.speed < 1:  # hardly moves, which only an added track can do
            return 0.0
        return (self.drag.speed / self.early.speed - 1) * 100

    def grade(self, model="early", limits=Limits()) -> Grade:
        fit = self.fit(model)
        if fit is None:
            return Grade(NEEDS_REVIEW, {}, {})
        speed, angle = fit.speed_err / max(fit.speed, 1e-6) * 100, fit.angle_err
        level = (GOOD if speed <= limits.good_speed and angle <= limits.good_angle else
                 FAIR if speed <= limits.fair_speed and angle <= limits.fair_angle else LOW)
        problems = {} if level == GOOD else dict([self._cause(fit)])
        notes, gap = {}, abs(self.differ)
        if gap > limits.differ_note:
            words = f"The whole-flight fit gives a {gap:.0f}% {'higher' if self.differ > 0 else 'lower'} speed than the early window"
            (problems if gap > limits.differ_low else notes)["differ"] = words
        problems.update({f"other {w}": w for w in self.warnings})
        if self.warnings or gap > limits.differ_low:
            level = LOW
        still = self.was is not None and (self.was.reason == "Did not move" or fit.speed < 1)
        if self.added and (still or fit.speed_err > MOST_ERROR * fit.speed):  # shown on request, but never averaged
            level = NEEDS_REVIEW
            problems = ({"still": "It hardly moved"} if still else
                        {"error": "The likely error is more than half of the speed", **problems})
        if self.unsure and not self.added:
            level, problems = NEEDS_REVIEW, {"motion": self.unsure, **problems}
        if self.extended:
            notes["extended"] = f"Early window extended by {self.extended:.2f} s to use {self.n_early} points"
        if self.size_off and "size" not in problems:
            notes["size"] = self._size_words()
        return Grade(level, problems, notes)

    @property
    def size_off(self) -> float:
        return size_off(self.size_in, self.blur)

    def _size_words(self):
        near = self.size_in > BALL_IN
        return (f"The ball looks {self.size_in:.1f} in wide instead of {BALL_IN}, so the speed may read too "
                + ("high" if near else "low"))

    def _cause(self, fit):
        """(kind, text) of the main reason for a large error."""
        n, span = int(fit.used.sum()), float(np.ptp(self.t[:len(fit.used)][fit.used]))
        if self.size_off * fit.speed > 0.7 * fit.speed_err:
            return "size", self._size_words()
        if fit.rms_in > 0.25:
            return "scatter", f"The points miss the curve by {fit.rms_in:.1f} in"
        if self.blur > HEAVY_BLUR and n >= FEW_POINTS:
            return "blur", f"Motion blur: The ball looks {self.blur:.1f}× as long as wide"
        return "points", f"Only {n} points over {span:.2f} s"

    def curve(self, model, n=80) -> np.ndarray:
        """Fitted path in feet, over the span the model was fitted to."""
        if self.early is None:
            return self.xy
        if model == "drag" and self.drag:
            return drag_path(self.drag.params, np.linspace(0, self.t[-1], n))
        t = np.linspace(0, self.t[self.n_early - 1], n)
        p = self.early.params
        return np.column_stack([np.polyval(p[:3], t), np.polyval(p[3:], t)])


BEFORE = "It comes before the release: The ball was not flying freely yet"
AFTER = "It comes after the ball landed, bounced or hit something"
LEFT = "The ball had left the picture before this, so the flight was already over"
SHIFTED = ("The ball looks the wrong size here and its center is off the flight path, so it is probably partly hidden or touching "
           "something of the same color")
SAME_COLOR = "The ball is in front of something in almost the same color, so its center is less exact"
CUT_OFF = "The ball is cut off by the edge of the picture, so its center cannot be measured"
BY_HAND = {"release": "It comes before the first flight point that you set", "last": "It comes after the last flight point that you set"}


def _curve_miss(t, xy, at, where) -> np.ndarray:
    """Distance in feet of the points `where` (at the times `at`) from a robust curve through t, xy."""
    t0 = t[0]
    if len(t) >= 6:
        fit = fit_quadratic(t - t0, xy, 0.12 * BALL_IN / 12)
    else:
        fit = fit_gravity(t - t0, xy)
    p = fit.params
    return np.hypot(np.polyval(p[:3], at - t0) - where[:, 0], np.polyval(p[3:], at - t0) - where[:, 1])


def _on_path(t, xy, i) -> bool:
    """Whether point i lies on the smooth path of the points around it.

    A blob of the wrong size can still be a whole ball: blur and a dark or bright background change how large it
    looks, but not where its center is. A ball that is partly hidden or touches another one has a shifted center.
    """
    near = np.array([j for j in np.argsort(np.abs(t - t[i]), kind="stable")[:20] if j != i and abs(t[j] - t[i]) < 0.35], int)
    # The points of one side alone count too: at the launch and at a bounce, the other side is on a different path.
    for group in (near[:8], near[near > i][:8], near[near < i][:8]):
        if len(group) < 4:
            continue
        group = np.sort(group)
        side = group[np.abs(group - i).argmin()]
        step = np.hypot(*(xy[i] - xy[side])) / abs(i - side)
        if _curve_miss(t[group], xy[group], t[i:i + 1], xy[i:i + 1])[0] <= 0.1 * BALL_IN / 12 + 0.06 * step:
            return True
    return False


def _flight(t, xy, release=None):
    """(first, end, note) indices of free flight: launch to first impact."""
    n = len(t)
    v = np.diff(xy, axis=0) / np.diff(t)[:, None]
    speed = np.hypot(*v.T)
    smooth = np.array([np.median(speed[max(0, i - 1):i + 2]) for i in range(n - 1)])
    peak = smooth.max()
    start = int(np.argmax(smooth >= 0.5 * peak)) if release is None else release
    w = 3 if np.median(np.diff(t)) < 0.01 else 2

    def leads_in(i):
        """Whether point i continues the path of the points after it backward. None if there are too few to tell."""
        ahead = slice(i + 1, min(n, i + 9))
        if len(t[ahead]) < 5 or t[ahead][-1] - t[i] > 0.35:
            return None
        return bool(_curve_miss(t[ahead], xy[ahead], t[i:i + 1], xy[i:i + 1])[0] <= 0.2 * BALL_IN / 12 + 0.06 * speed[i] * (t[i + 1] - t[i]))

    if release is None:
        # The last points of a ball that waits can seem to belong to its launch.
        for _ in range(2):
            if start + 1 < n - 1 and speed[start] < 0.7 * speed[start + 1] and leads_in(start) is False:
                start += 1
        # A ball that falls faster than it was launched reaches half of its top speed late. Go back as long as it flew freely.
        while start > 0 and speed[start - 1] > 0.2 * peak and leads_in(start - 1):
            start -= 1
    jump = np.zeros(n)
    usual = float(np.median(np.diff(t)))
    for i in range(start + w, n - w):
        if t[i + w] - t[i - w] > 2 * w * usual + 0.125:
            continue  # spans a long gap, where speed changes for good reason
        before = (xy[i] - xy[i - w]) / (t[i] - t[i - w])
        after = (xy[i + w] - xy[i]) / (t[i + w] - t[i])
        # Remove the change that gravity and typical drag explain.
        drift = np.array([0, -G]) - NOMINAL_K * np.hypot(*before) * before
        jump[i] = np.hypot(*(after - before - drift * (t[i + w] - t[i - w]) / 2))
    over = np.nonzero(jump > max(5.0, 0.3 * peak))[0]
    while len(over):
        i = over[0] + int(np.argmax(jump[over[0]:over[0] + 2 * w]))
        back = _goes_on(t, xy, start, over[0], w)
        if back is None:
            break
        over = over[over >= back]
    if not len(over):
        return start, n, None
    note = None
    a, b = xy[i] - xy[i - w], xy[i + w] - xy[i]
    turn = np.degrees(np.arccos(np.clip(a @ b / (np.hypot(*a) * np.hypot(*b) + 1e-9), -1, 1)))
    ratio = np.hypot(*b) / (t[i + w] - t[i]) / (np.hypot(*a) / (t[i] - t[i - w]) + 1e-9)
    if turn < 15 and not 1 / 1.7 < ratio < 1.7:
        note = "Speed changed suddenly without a change of direction: A speed ramp in the clip, or the ball hit something"
    return start, i + 1, note


def _goes_on(t, xy, start, i, w) -> int | None:
    """If the ball is back on its old path after a sudden change at point i, where it is so again. None if not.

    One or two wrong points look like a sudden change too, but after an impact the ball never returns to its path.
    """
    old = np.arange(max(start, i - 9), i + 1)
    new = np.arange(i + 1, min(len(t), i + 2 * w + 5))
    new = new[t[new] - t[i] < 0.35]
    if len(old) < 4 or len(new) < 4:
        return None
    miss = _curve_miss(t[old], xy[old], t[new], xy[new])
    far = np.hypot(*(xy[new] - xy[i]).T)
    good = miss <= 0.35 * BALL_IN / 12 + 0.06 * far
    last_bad = int(np.nonzero(~good)[0][-1]) + 1 if not good.all() else 0
    return int(new[last_bad]) + w + 1 if last_bad <= 3 and len(new) - last_bad >= 3 else None


def _whole_span(seen, frames, t, xy, why) -> tuple[int, int]:
    """First and last frame of the flight, with the points at its ends that are only roughly on its path.

    They show the ball in midair, but partly hidden, so they are never measured.
    """
    ends = [int(frames[0]), int(frames[-1])]
    for k, near, step in ((0, slice(0, 8), -1), (1, slice(-8, None), 1)):
        i = int(np.searchsorted(seen[0], ends[k])) + step
        while 0 <= i < len(seen[0]) and why.get(int(seen[0][i])) == SHIFTED:
            far = np.hypot(*(seen[2][i] - xy[-k]))  # from the last measured point, as the curve gets less certain away from it
            if np.hypot(*(seen[2][i] - seen[2][i - step])) < 0.02 or _curve_miss(t[near], xy[near], seen[1][i:i + 1], seen[2][i:i + 1])[0] > 0.7 * BALL_IN / 12 + 0.1 * far:
                break
            ends[k], i = int(seen[0][i]), i + step
    return ends[0], ends[1]


def _uncertain(t, xy, ppi) -> bool:
    """Whether 0.3 pixels of tracking jitter could change the exit speed by over 8%."""
    A = np.column_stack([t ** 2, t, np.ones(len(t))])
    jitter = 0.3 / (12 * ppi) * np.linalg.norm(np.linalg.pinv(A)[1])
    speed = np.hypot(*np.diff(xy, axis=0).T).sum() / (t[-1] * (len(xy) - 1) / (len(t) - 1))
    return bool(jitter > 0.08 * speed)


def unmeasured(track, t_all, geom, note) -> Shot:
    """A shot that counts, but has too little to give a speed or an angle."""
    frames, blobs = np.array(track.frames), np.array(track.blobs)
    ok = (blobs[:, EDGE] == 0) & (frames <= last_measured(track))
    if ok.any():
        frames, blobs = frames[ok], blobs[ok]
    xy, t = geom.to_ft(blobs[:, :2]), t_all[frames]
    return Shot(track, frames, blobs[:, :2], t - t[0], xy - xy[0], blobs, None, len(t), None, [], blobs[0, :2].copy(),
                float(np.ptp(xy, axis=0).max() * 12), note=note)


def _looks(blobs, ppi):
    """(apparent width in inches, length to width ratio, expected error of a point in feet) of a ball."""
    smear = np.maximum(blobs[:, MAJOR] - blobs[:, MINOR], 0)
    return (float(np.median(blobs[:, MINOR] / ppi)), float(np.median(blobs[:, MAJOR] / blobs[:, MINOR])),
            float(np.median(np.hypot(JITTER_PX, JITTER_BLUR * smear) / ppi)) / 12)


def last_measured(track) -> float:
    """The last frame of a track that may be measured."""
    return np.inf if track.left is None else track.left


def launch_part(track) -> Track:
    """The part of a track that decides whether it is a shot. What follows shows where the same ball went."""
    if track.until is None:
        return track
    n = sum(f <= track.until for f in track.frames)
    return replace(track, frames=track.frames[:n], blobs=track.blobs[:n], until=None, left=None,
                   joins=[j for j in track.joins if j[1] <= track.until])


def percent_of(sd, average, n) -> float | None:
    """A standard deviation as a percent of the average. None with fewer than 2 shots, or if the average is so close to 0
    (in degrees or ft/s) that the percent would mean nothing."""
    if n < 2 or not np.isfinite(sd) or abs(average) < 1:
        return None
    return float(sd / abs(average) * 100)


ERROR_HELP = ("The ± number is the likely measurement error for this one shot. It is not the standard deviation, which shows how "
              "much your shots vary from each other.")


def speed_text(speed, error) -> str:
    return f"{speed:.1f} ± {error:.1f} ft/s"


def angle_text(angle, error) -> str:
    return f"{angle:.1f}° ± {error:.1f}°"


def spread_text(sd, average, n, unit) -> tuple[str, str]:
    """A standard deviation and its percent of the average, such as ("± 1.2 ft/s", "4.8%")."""
    percent = percent_of(sd, average, n)
    return "Not Available" if n < 2 else f"± {sd:.1f}{unit}", "Not Available" if percent is None else f"{percent:.1f}%"


def fit_track(track, t_all, geom: Geometry, window=0.15, release_frame=None, deleted=frozenset(),
              min_travel_in=12.0, min_speed=8.0, last_frame=None) -> Shot | None:
    """Turn a track into a Shot, or None if it is not a launched ball.

    `release_frame` and `last_frame` are the first and last flight points, if the user set them.
    """
    frames, blobs = np.array(track.frames), np.array(track.blobs)
    why = {int(f): LEFT for f in frames[frames > last_measured(track)]}
    why |= {int(f): CUT_OFF for f in frames[blobs[:, EDGE] == 1]}
    why |= {int(f): SAME_COLOR for f in frames[blobs[:, EDGE] == IN_FRONT]}
    ok = ~np.isin(blobs[:, EDGE], (1, IN_FRONT)) & ~np.isin(frames, list(deleted)) & (frames <= last_measured(track))
    if release_frame is not None:
        why |= {int(f): BY_HAND["release"] for f in frames[ok & (frames < release_frame)]}
    if last_frame is not None:
        why |= {int(f): BY_HAND["last"] for f in frames[ok & (frames > last_frame)]}
        ok &= frames <= last_frame
    frames, blobs = frames[ok], blobs[ok]
    whole = blobs[:, EDGE] == 0
    if whole.sum() < MIN_POINTS:
        return None
    t, xy = t_all[frames], geom.to_ft(blobs[:, :2])
    # A partly hidden ball (leaving the launcher) has a shifted centre. Two balls
    # merged into one blob do too. Both have an unusual size.
    size = geom.ppi_at(blobs[:, :2]) / geom.ppi  # 1 everywhere in the side view
    minor, area = blobs[:, MINOR] / size, blobs[:, AREA] / size ** 2
    odd = ~whole | (area < 0.75 * np.median(area[whole])) | (np.abs(minor / np.median(minor[whole]) - 1) >= 0.25)
    good = np.array([not o or _on_path(t, xy, i) for i, o in enumerate(odd)])
    why |= {int(f): SHIFTED for f in frames[~good]}
    seen = frames, t, xy
    frames, blobs, t, xy, odd = frames[good], blobs[good], t[good], xy[good], odd[good]
    if len(frames) < MIN_POINTS:
        return None
    release = None
    if release_frame is not None:
        release = int(np.searchsorted(frames, release_frame))
        if len(frames) - release < MIN_POINTS:
            return None
    repeated = 0
    if len(t) > 2:
        steps = np.hypot(*np.diff(xy, axis=0).T)
        moving = steps > 0.3 * np.max(steps)
        inside = slice(int(np.argmax(moving)), len(moving) - int(np.argmax(moving[::-1])))
        repeated = int((steps[inside] < 0.03 * np.median(steps[inside])).sum())
    start, end, note = _flight(t, xy, release)
    if last_frame is not None:  # the user knows better
        end, note = len(t), None
    why |= {int(f): AFTER for f in frames[end:]}
    why = {int(f): BEFORE for f in frames[:start]} | why
    part = slice(start, end)
    frames, blobs, t, xy = frames[part], blobs[part], t[part], xy[part]
    if len(t) < MIN_POINTS:
        return None
    span = _whole_span(seen, frames, t, xy, why)
    travel = float(np.ptp(xy, axis=0).max() * 12)
    if travel < min_travel_in:
        return None
    t, origin, xy = t - t[0], blobs[0, :2].copy(), xy - xy[0]
    floor = 0.12 * BALL_IN / 12
    n_early = min(len(t), max(6, int(np.searchsorted(t, window + 1e-9, "right"))))
    ppi = geom.ppi_at(blobs[:, :2])

    def measure(n):
        width, blur, jitter = _looks(blobs[:n], ppi[:n])
        off = size_off(width, blur)
        return width, jitter, off, likely_error(t[:n], xy[:n], fit_quadratic(t[:n], xy[:n], floor), jitter, off)

    width, jitter, off, early = measure(n_early)
    extended = 0.0
    if early.used.sum() < FEW_POINTS:
        # Lengthen a short window a little, but only if that makes the result more certain.
        most = int(np.searchsorted(t, STRETCH * window + 1e-9, "right"))
        for n in range(n_early + 1, min(n_early + FEW_POINTS - int(early.used.sum()), most) + 1):
            longer = measure(n)
            if longer[3].used[-1] and longer[3].speed_err < early.speed_err and longer[3].angle_err < early.angle_err:
                extended, n_early, (width, jitter, off, early) = float(t[n - 1] - window), n, longer
    if early.speed < min_speed:
        return None
    drag = fit_drag(t, xy, early, floor) if t[-1] < MAX_FLIGHT else None
    if drag:
        drag = likely_error(t, xy, drag, jitter, off)
        # The early fit assumes less. If it rules out the drag model's result, the difference counts as error of that model.
        gaps = [(abs(drag.speed - early.speed), early.speed_err), (abs(drag.angle - early.angle), early.angle_err)]
        dv, da = (gap if gap > err else 0.0 for gap, err in gaps)
        drag = replace(drag, speed_err=float(np.hypot(drag.speed_err, dv)), angle_err=float(np.hypot(drag.angle_err, da)))
    rough = len(t) < FEW_POINTS and _uncertain(t[:n_early], xy, geom.ppi)

    warnings = []
    blur = float(np.median(blobs[:n_early, MAJOR] / blobs[:n_early, MINOR]))
    if repeated > 1:
        warnings.append(f"{repeated} repeated frames: The clip was probably re-exported")
    if note:
        warnings.append(note)
    if geom.homography and np.median(geom.outside(blobs[:n_early, :2])) > 1:
        warnings.append("Measured far outside the calibration rectangle, where the angled view is less accurate")
    return Shot(track, frames, blobs[:, :2], t, xy, blobs, early, n_early, drag, warnings, origin, travel,
                extended=max(extended, 0.0), blur=blur, size_in=width, rough=rough, ramp=bool(note), normal=~odd[part],
                span=span, why=why)


def fit_added(shot, track, t_all, geom, window=0.15, release_frame=None, deleted=frozenset(), last_frame=None) -> Shot | None:
    """Measure a track that the user calls a shot, with as few as two clear points. None if there are fewer.

    Such a track often fails the usual measurement because the ball waited in the launcher or a hand first,
    so its slow start is cut off here. With very few points, the curve is given normal gravity.
    `shot` is the usual measurement or None. It is kept if it is good.
    """
    rough = lambda s: s.early.speed_err / max(s.early.speed, 1e-6)
    fine = shot is not None and rough(shot) <= MOST_ERROR
    if fine and shot.travel_in >= 0.5 * _moved(launch_part(track), geom):
        return shot
    keep = [i for i, (f, b) in enumerate(zip(track.frames, track.blobs))
            if not b[EDGE] and f <= last_measured(track) and f not in deleted and (release_frame is None or f >= release_frame)
            and (last_frame is None or f <= last_frame)]
    if len(keep) < 2:
        return shot
    frames = np.array(track.frames)[keep]
    xy, t = geom.to_ft(np.array(track.blobs)[keep][:, :2]), t_all[frames]
    if release_frame is None:
        speed = np.hypot(*np.diff(xy, axis=0).T) / np.diff(t)
        smooth = np.array([np.median(speed[max(0, i - 1):i + 2]) for i in range(len(speed))])
        keep = keep[int(np.argmax(smooth >= 0.5 * smooth.max())):]
    part = replace(track, frames=[track.frames[i] for i in keep], blobs=[track.blobs[i] for i in keep])
    moving = fit_track(part, t_all, geom, window, None if release_frame is None else part.frames[0], frozenset(), 0, 0, last_frame)
    if moving:
        moving = replace(moving, track=track)
        if rough(moving) <= MOST_ERROR and not (fine and moving.early.speed < 1.5 * shot.early.speed):
            return moving
    if fine:
        return shot

    found = [s for s in (shot, moving) if s is not None]
    if found and len(keep) >= FEW_POINTS:  # enough points to show that it does not fly freely
        return min(found, key=rough)
    frames, blobs = np.array(part.frames), np.array(part.blobs)
    xy, t = geom.to_ft(blobs[:, :2]), t_all[frames]
    t, xy, ppi = t - t[0], xy - xy[0], geom.ppi_at(blobs[:, :2])
    n = max(2, int(np.searchsorted(t, window + 1e-9, "right")))
    width, blur, jitter = _looks(blobs[:n], ppi[:n])
    early = likely_error(t[:n], xy[:n], fit_gravity(t[:n], xy[:n]), jitter, size_off(width, blur))
    few = Shot(track, frames, blobs[:, :2], t, xy, blobs, early, n, None,
               ["Normal gravity was assumed, because there are too few points to see the curve"], blobs[0, :2].copy(),
               float(np.ptp(xy, axis=0).max() * 12), blur=blur, size_in=width, rough=True)
    return min([*found, few], key=rough)


# --------------------------------------------------------- does it fly like a ball?
def _gravity(t, xy, jitter_ft) -> tuple[float, float]:
    """(lowest, highest) likely downward acceleration in ft/s^2, for no drag up to high drag."""
    t = t - t[0]
    A = np.column_stack([t * t / 2, t, np.ones(len(t))])
    inverse, found = np.linalg.pinv(A), []
    plain = inverse @ xy
    v = np.outer(t, plain[0]) + plain[1]
    for k in (0, NOMINAL_K, MOST_K):
        path = -k * np.hypot(*v.T)[:, None] * v
        for _ in range(2):  # from the acceleration by drag to the path that it adds
            path = np.vstack([[0, 0], np.cumsum((path[1:] + path[:-1]) / 2 * np.diff(t)[:, None], 0)])
        c = inverse @ (xy - path)
        # The scatter of a few points says little, so the expected error counts as 8 more values.
        sigma = np.sqrt((8 * jitter_ft ** 2 + ((xy - path - A @ c) ** 2).sum()) / (2 * len(t) + 2))
        error = 2 * sigma * np.linalg.norm(inverse[0])
        found += [-c[0, 1] - error, -c[0, 1] + error]
    return min(found), max(found)


def _jumps(track, t, geom) -> str | None:
    """What makes a track too jumpy for a ball, or None. A bounce or a moment behind something is allowed."""
    blobs = np.array(track.blobs)
    ok = blobs[:, EDGE] == 0
    blobs, tt = blobs[ok], t[np.array(track.frames)[ok]]
    if len(blobs) < ENOUGH:
        return None
    ppi = geom.ppi_at(blobs[:, :2])
    size = np.abs(np.diff(np.log(blobs[:, MINOR] / ppi)))
    if (size > np.log(1.5)).sum() >= max(3, 0.3 * len(size)):
        return "Its size jumps"
    xy, ball = geom.to_ft(blobs[:, :2]), BALL_IN / 12
    a, b = np.diff(tt)[:-1], np.diff(tt)[1:]
    between = (xy[:-2] * b[:, None] + xy[2:] * a[:, None]) / (a + b)[:, None] + np.column_stack([0 * a, G / 2 * a * b])
    miss = np.hypot(*(xy[1:-1] - between).T)
    step = np.hypot(*np.diff(xy, axis=0).T)
    if (miss > 0.3 * ball + 0.15 * np.maximum(step[:-1], step[1:])).sum() >= max(3, 0.3 * len(miss)):
        return "Its path is not smooth"
    return None


def flies_like_a_ball(track, shot, t, geom) -> tuple[bool | None, str]:
    """(True, False, or None if there are too few points to tell; why not).

    The curve must be impossible for gravity both in the early window and over the whole flight, because each can be
    off for a real ball: one by its few points, the other by a flight toward or away from the camera.
    """
    jumps = _jumps(track, t, geom)
    if jumps:
        return False, jumps
    if shot is None or len(shot.t) < MIN_POINTS:
        return None, ""
    jitter = _looks(shot.blobs, geom.ppi_at(shot.px))[2]
    ranges = [_gravity(shot.t[:n], shot.xy[:n], jitter) for n in sorted({max(shot.n_early, MIN_POINTS), len(shot.t)})]
    # Where the ball looks an unusual size, its center is a bit less exact. Such points must not make a real ball fail.
    sure = len(shot.t)
    if shot.normal is not None and not shot.normal.all():
        sure, tt, xy = int(shot.normal.sum()), shot.t[shot.normal], shot.xy[shot.normal]
        if sure >= MIN_POINTS:
            early = max(MIN_POINTS, min(sure, max(6, int(shot.normal[:shot.n_early].sum()))))
            ranges += [_gravity(tt[:n], xy[:n], jitter) for n in sorted({early, sure})]
    low, high = G_RANGE
    if any(low <= (a + b) / 2 <= high and b - a < 2 * G for a, b in ranges):
        return True, ""
    if sure >= ENOUGH:
        if shot.ramp:  # the clip's speed changes, which bends the curve of a real ball
            return None, ""
        if all(b < low for a, b in ranges):
            return False, FLAT
        if all(a > high for a, b in ranges):
            return False, CURVED
    return None, ""


@dataclass
class Rejected:
    """A track that is not counted, and why. `shot` is None if it cannot be measured."""
    track: Track
    reason: str
    shot: Shot | None
    travel_in: float = 0.0
    speed: float = float("nan")  # ft/s: measured, or a rough value if there is no measurement

    @property
    def key(self):
        return self.track.key

    @property
    def kind(self):
        """The reason without its numbers."""
        return "Traveled too little" if self.reason.startswith("Traveled") else self.reason.split(":")[0].split(",")[0]


def starts_in(zone, track, shot, t) -> bool:
    """Whether a flight begins in the zone (x0, y0, x1, y1).

    A fast ball can already be past the zone in the first frame that shows it, so
    up to one frame of travel before the first sighting counts as well.
    """
    def inside(p):
        return zone[0] <= p[0] <= zone[2] and zone[1] <= p[1] <= zone[3]

    if inside(track.blobs[0][:2]) or (shot is not None and inside(shot.px[0])):
        return True
    v = track.velocity(t, at_end=False) * float(np.median(np.diff(t)))
    return any(inside(track.blobs[0][:2] - v * s) for s in np.linspace(0, 1, 9))


def _pieces(track) -> list[Track]:
    """The parts of a track between its joins and its longer gaps."""
    joined = {a for a, _ in track.joins}
    ends = [i + 1 for i, (a, b) in enumerate(zip(track.frames, track.frames[1:])) if a in joined or b - a > 3]
    return [replace(track, frames=track.frames[i:j], blobs=track.blobs[i:j], joins=[])
            for i, j in zip([0, *ends], [*ends, len(track.frames)])]


def _near_another(k, tracks, t, geom) -> bool:
    """Whether a scrap of motion touches the end of another flight, in time and place."""
    first, last = np.array(k.blobs[0][:2]), np.array(k.blobs[-1][:2])
    for o in tracks:
        if o.key == k.key or len(o.frames) < max(MIN_POINTS, len(k.frames) + 1) or _moved(o, geom) < 2:
            continue
        after, before = t[k.frames[0]] - t[o.frames[-1]], t[o.frames[0]] - t[k.frames[-1]]
        for gap, spot, end, v in ((after, first, o.blobs[-1][:2], o.velocity(t)),
                                  (before, last, o.blobs[0][:2], o.velocity(t, at_end=False))):
            if 0 < gap <= 0.12 and np.hypot(*(spot - end)) <= 1.5 * o.ball + 1.3 * np.hypot(*v) * gap:
                return True
    return False


def _moved(track, geom) -> float:
    """Larger of the horizontal and vertical extents of a track, in inches."""
    return float(np.nanmax(np.ptp(geom.to_ft(np.array(track.blobs)[:, :2]), axis=0)) * 12)


def _rough_motion(track, t, geom) -> tuple[float, float]:
    """(typical ft/s between sightings, net distance over path length)."""
    xy, tt = geom.to_ft(np.array(track.blobs)[:, :2]), t[track.frames]
    steps = np.hypot(*np.diff(xy, axis=0).T)
    return float(np.median(steps / np.diff(tt))), float(np.hypot(*(xy[-1] - xy[0])) / max(steps.sum(), 1e-9))


def sort_tracks(tracks, t, geom, window=0.15, edits=None, min_travel_in=12.0, min_speed=8.0, zone=None,
                added=(), fits=None) -> tuple[list[Shot], list[Rejected]]:
    """Split all tracks into counted shots and rejected ones with a reason.

    Having few points or a large likely error is never a reason: such shots count, or stay
    without a speed and angle if there is too little to measure (Needs Review).
    `edits` maps a track key to {"release": first flight point or None, "last": last one or None, "deleted": set}. Points are
    given by their frame.
    `added` holds the keys the user wants counted despite the checks. They are measured from as few as 2 points.
    `fits` is an optional dict that keeps the slow fits from one call to the next. Use a new
    one if the tracks, times, geometry or window change.
    """
    fits = {} if fits is None else fits

    def once(k, by_user, release, deleted, last):
        name = k.key, len(k.frames), by_user, release, deleted, last  # a piece has the same key as the whole
        if name not in fits:
            fits[name] = (fit_added(once(k, False, release, deleted, last), k, t, geom, window, release, deleted, last) if by_user else
                          fit_track(k, t, geom, window, release, deleted, 0, 0, last))
        return fits[name]

    def fit(k, e, by_user=False):
        for use in (e, {}) if e else ({},):  # edits that leave too little are ignored, so that they can be undone on screen
            got = once(k, by_user, use.get("release"), frozenset(use.get("deleted", ())), use.get("last"))
            if got:
                ignored = ["Manual edits ignored: They leave too few points"] if e and not use else []
                return replace(got, warnings=ignored + got.warnings)  # a copy, because the caller may change it
        return None

    def judge(k, e):
        """(shot or None, reason to reject it or None, its uncertain measurement or None, inches moved, rough ft/s, whether it flies like a ball)."""
        k, whole = launch_part(k), k
        moved = _moved(k, geom)
        speed, straight = _rough_motion(k, t, geom)
        # A ball seen in only a few frames has a short path because of that.
        few = len(k.frames) < FEW_POINTS and speed >= min_speed and straight > 0.7
        shot, reason, rough = None, "Did not move" if moved < (1 if few else 2) else None, None
        if not reason:
            shot = fit(whole, e)
        if shot and shot.rough:  # its speed is too uncertain to decide whether it is a shot
            shot, rough = None, shot
        if reason:
            pass
        elif zone and not starts_in(zone, k, shot, t):
            reason = "Started outside the launch zone"
        elif shot is None:
            if moved < min_travel_in and not few:
                reason = "Barely moved"
            elif speed < min_speed:
                reason = f"Too slow: About {speed:.1f} ft/s (minimum {min_speed:g})"
            elif straight <= 0.7:
                reason = "Moved back and forth, not along a flight path"
            elif _near_another(k, tracks, t, geom):
                reason = "Looks like a piece of another flight"
        elif shot.travel_in < min_travel_in and not few:
            reason = f"Traveled only {shot.travel_in:.0f} in (minimum {min_travel_in:g})"
        elif shot.early.speed < min_speed:
            reason = f"Too slow: {shot.early.speed:.1f} ft/s (minimum {min_speed:g})"
        flies = None
        if not reason:
            flies, why = flies_like_a_ball(k, shot or rough, t, geom)
            if flies is False:
                reason = f"{NOT_A_BALL}: {why}"
        return shot, reason, rough, moved, speed, flies

    shots, rejected = [], []
    judged = {k.key: judge(k, (edits or {}).get(k.key, {})) for k in tracks}
    failed = {k.key for k in tracks if (judged[k.key][1] or "").startswith(NOT_A_BALL) and len(_pieces(k)) > 1}
    if failed:  # a real ball may have been joined to a reflection, so each piece is judged by itself
        tracks = [p for k in tracks for p in (_pieces(k) if k.key in failed else [k])]
        judged |= {k.key: judge(k, (edits or {}).get(k.key, {})) for k in tracks if k.key in failed or k.key not in judged}
    # With a wrong frame rate or scale, gravity looks wrong for every real ball. That must not reject them all.
    wrong = [k for k, j in judged.items() if j[1] in (f"{NOT_A_BALL}: {FLAT}", f"{NOT_A_BALL}: {CURVED}")]
    settings = len(wrong) > 1 and not any(j[5] for j in judged.values())
    for k in tracks:
        e = (edits or {}).get(k.key, {})
        shot, reason, rough, moved, speed, flies = judged[k.key]
        if settings and k.key in wrong:
            reason = flies = None
        if e and not reason and k.key in added:  # an edit does not turn an added shot into a normal one
            plain = judge(k, {})
            if plain[1]:
                shot, reason, rough, moved, speed, flies = plain
        was = Rejected(k, reason, shot, shot.travel_in if shot else moved, shot.early.speed if shot else speed) if reason else None
        if was and k.key not in added:
            rejected.append(was)
            continue
        if was:
            shot = fit(k, e, True)
        elif rough and rough.early.speed_err <= MOST_ERROR * rough.early.speed:
            shot = rough
        if shot is None:
            n = sum(not b[EDGE] for b in launch_part(k).blobs)
            shot = unmeasured(k, t, geom, "The whole ball was seen in fewer than 2 frames, so there is no speed or angle" if reason else
                              f"Only {n} clear point{'' if n == 1 else 's'}: Too few for a reliable speed or angle" if n < MIN_POINTS else
                              f"Seen in {n} frames, but the ball's size or motion changes too much between them for a reliable "
                              "speed or angle")
        if was:
            shot = replace(shot, added=True, was=was)
        elif flies is None and shot.early:
            shot = replace(shot, unsure=WRONG_SETTINGS if settings and k.key in wrong else UNSURE)
        shots.append(shot)
    return sorted(shots, key=lambda s: s.frames[0]), sorted(rejected, key=lambda r: r.track.frames[0])


def find_shots(*args, **kw) -> list[Shot]:
    return sort_tracks(*args, **kw)[0]


def measured_diameter(shots, geom) -> tuple[float, int]:
    """(median ball diameter in inches, number of sharp frames it came from)."""
    d = np.concatenate([s.blobs[:, DIAM] / geom.ppi_at(s.px) for s in shots]) if shots else np.array([])
    d = d[np.isfinite(d)]
    return (float(np.median(d)) if len(d) else float("nan")), len(d)


TOO_SMEARED = 2.0    # beyond this length to width ratio, the narrow width reads too small


@dataclass
class SizeCheck:
    """The ball's measured diameter, from the most typical clear frame."""
    inches: float
    px: float             # working-frame pixels
    ppi: float            # working-frame pixels per inch at the ball's position
    count: int            # frames measured
    blurred: bool         # narrow widths of blurred balls were used

    @property
    def error(self):
        return self.inches / BALL_IN - 1


def moving_blobs(blobs, others) -> np.ndarray:
    """Clear, ball-shaped blobs that are not at the same place in another frame.

    The expected size is not used, because this serves to check the scale.
    """
    ok = ((blobs[:, EDGE] == 0) & (blobs[:, SOLIDITY] > 0.88) & (blobs[:, FILL] > 0.88) & (blobs[:, MINOR] >= 5)
          & (blobs[:, MAJOR] < TOO_SMEARED * blobs[:, MINOR]))
    blobs = blobs[ok]
    if not len(others) or not len(blobs):
        return blobs
    near = np.hypot(*(blobs[:, None, :2] - others[None, :, :2]).transpose(2, 0, 1)).min(1)
    return blobs[near > 0.25 * blobs[:, MINOR]]


def size_check(blobs, geom) -> SizeCheck | None:
    """Median ball diameter. Sharp balls are preferred; blurred ones use their narrow side."""
    if not len(blobs):
        return None
    sharp = np.isfinite(blobs[:, DIAM])
    blurred = sharp.sum() < min(3, len(blobs))
    blobs = blobs if blurred else blobs[sharp]
    px = np.where(np.isfinite(blobs[:, DIAM]), blobs[:, DIAM], blobs[:, MINOR])
    ppi = geom.ppi_at(blobs[:, :2])
    ok = np.isfinite(ppi) & (ppi > 0)
    if not ok.any():
        return None
    px, ppi = px[ok], ppi[ok]
    i = np.argsort(px / ppi)[(len(px) - 1) // 2]
    return SizeCheck(float(px[i] / ppi[i]), float(px[i]), float(ppi[i]), len(px), bool(blurred))


# ----------------------------------------------------------------- drop test
@dataclass
class Drop:
    g: float              # early acceleration, ft/s^2
    frames: np.ndarray
    px: np.ndarray
    t: np.ndarray
    fall: np.ndarray      # feet fallen
    release: float        # time of release on the t axis
    model: np.ndarray     # fitted fall at t
    rms_in: float


def _fall(t, y0, tr, g, k):
    s = np.clip(t - tr, 0, None)
    return y0 + np.log(np.cosh(np.sqrt(g * k) * s)) / k


def drop_test(tracks, t_all, geom) -> Drop | None:
    """Acceleration of a ball dropped from rest, with drag accounted for."""
    best = None
    for k in tracks:
        blobs, frames = np.array(k.blobs), np.array(k.frames)
        ok = blobs[:, EDGE] == 0
        blobs, frames = blobs[ok], frames[ok]
        if len(frames) < 6:
            continue
        xy = geom.to_ft(blobs[:, :2])
        fall = xy[0, 1] - xy[:, 1]
        end = int(np.argmax(fall)) + 1
        side = np.ptp(xy[:end, 0])
        if end >= 6 and fall[end - 1] > 0.5 and side < 0.35 * fall[end - 1] and (best is None or fall[end - 1] > best[0]):
            best = (fall[end - 1], frames[:end], blobs[:end, :2], fall[:end])
    if best is None:
        return None
    _, frames, px, fall = best
    t = t_all[frames]
    # Keep at most 0.3 s of rest before the fall, and drop the impact itself.
    moved = int(np.argmax(fall > 0.04))
    keep = t >= t[moved] - 0.3
    frames, px, fall, t = frames[keep], px[keep], fall[keep], t[keep]
    t = t - t[0]
    use = np.ones(len(t), bool)
    use[-1] = len(t) < 7
    span = fall[-1] - fall[0]
    guess = [fall[0], max(0.0, t[-1] - np.sqrt(2 * span / G)), G, NOMINAL_K]

    def residuals(p):
        return np.append(_fall(t[use], *p) - fall[use], 0.003 * (p[3] - NOMINAL_K) / 0.01)

    fit = least_squares(residuals, guess, loss="soft_l1", f_scale=0.01, x_scale=[0.1, 0.05, 10, 0.02],
                        bounds=([-1, -0.5, 0.5, 1e-5], [np.inf, t[-1], 3000, 0.2]))
    model = _fall(t, *fit.x)
    return Drop(float(fit.x[2]), frames, px, t, fall, float(fit.x[1]), model,
                float(np.sqrt(np.mean((model - fall)[use] ** 2)) * 12))
