"""Closed autocross-style track built from a polygon with filleted corners."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# (x, y, corner_radius) in metres. Overall CCW lap, 12 corners, 200 m main straight.
DEFAULT_LAYOUT = [
    (60, 0, 10), (260, 0, 22), (260, 90, 12), (200, 90, 10),
    (200, 150, 9), (130, 150, 9), (130, 100, 9), (80, 100, 9),
    (80, 150, 9), (20, 150, 10), (20, 50, 12), (60, 50, 9),
]


@dataclass(frozen=True)
class Track:
    s: np.ndarray        # arc length [m], uniform spacing ds
    x: np.ndarray        # [m]
    y: np.ndarray        # [m]
    k: np.ndarray        # signed curvature [1/m], + = left turn
    heading: np.ndarray  # [rad]
    ds: float
    length: float

    @property
    def min_radius(self) -> float:
        return float(1.0 / np.max(np.abs(self.k)))

    @classmethod
    def default(cls, ds: float = 1.0) -> "Track":
        return cls.from_layout(DEFAULT_LAYOUT, ds=ds, start_xy=(160.0, 0.0))

    @classmethod
    def from_layout(cls, layout, ds: float = 1.0, start_xy=None, smooth_m: float = 9.0) -> "Track":
        pts = np.array([(x, y) for x, y, _ in layout], dtype=float)
        radii = [r for _, _, r in layout]
        n = len(pts)
        poly: list[np.ndarray] = []
        for i in range(n):
            p_prev, p, p_next = pts[i - 1], pts[i], pts[(i + 1) % n]
            u1 = (p_prev - p) / np.linalg.norm(p_prev - p)
            u2 = (p_next - p) / np.linalg.norm(p_next - p)
            alpha = np.arccos(np.clip(u1 @ u2, -1, 1))
            t = radii[i] / np.tan(alpha / 2)
            if t > 0.5 * min(np.linalg.norm(p_prev - p), np.linalg.norm(p_next - p)) + 1e-9:
                raise ValueError(f"corner {i}: radius {radii[i]} too large for adjacent segments")
            a, b = p + u1 * t, p + u2 * t
            centre = p + (u1 + u2) / np.linalg.norm(u1 + u2) * radii[i] / np.sin(alpha / 2)
            a0 = np.arctan2(*(a - centre)[::-1])
            a1 = np.arctan2(*(b - centre)[::-1])
            turn_left = (-u1[0] * u2[1] + u1[1] * u2[0]) > 0
            da = (a1 - a0 + np.pi) % (2 * np.pi) - np.pi  # shortest signed sweep
            if turn_left != (da > 0):
                da = da - np.sign(da) * 2 * np.pi
            steps = max(int(abs(da) * radii[i] / 0.25), 2)
            ang = a0 + da * np.linspace(0, 1, steps)
            poly.append(centre + radii[i] * np.column_stack([np.cos(ang), np.sin(ang)]))
        dense = np.vstack(poly)
        dense = np.vstack([dense, dense[:1]])
        seg = np.linalg.norm(np.diff(dense, axis=0), axis=1)
        cum = np.concatenate([[0], np.cumsum(seg)])
        length = cum[-1]
        s = np.arange(0, length, ds)
        x = np.interp(s, cum, dense[:, 0])
        y = np.interp(s, cum, dense[:, 1])
        if start_xy is not None:
            i0 = int(np.argmin((x - start_xy[0]) ** 2 + (y - start_xy[1]) ** 2))
            x, y = np.roll(x, -i0), np.roll(y, -i0)
        dx = (np.roll(x, -1) - np.roll(x, 1)) / (2 * ds)
        dy = (np.roll(y, -1) - np.roll(y, 1)) / (2 * ds)
        heading = np.unwrap(np.arctan2(dy, dx))
        h_next, h_prev = np.roll(heading, -1), np.roll(heading, 1)
        dtheta = (h_next - h_prev + np.pi) % (2 * np.pi) - np.pi
        k = dtheta / (2 * ds)
        w = max(int(smooth_m / ds) | 1, 1)  # odd window
        kernel = np.ones(w) / w
        pad = w // 2
        k = np.convolve(np.concatenate([k[-pad:], k, k[:pad]]), kernel, mode="valid") if pad else k
        return cls(s=s, x=x, y=y, k=k, heading=heading, ds=ds, length=float(length))
