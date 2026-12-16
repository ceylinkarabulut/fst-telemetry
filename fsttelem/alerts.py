"""Threshold alerts driven by the limits declared in signals.yaml."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import numpy as np
import pandas as pd

from .signals import OPS, Signal, SignalDB, parse_when

LEVELS = {"WARN": 1, "STALE": 2, "CRIT": 3}


@dataclass(frozen=True)
class Alert:
    signal: str
    level: str     # "WARN" | "CRIT" | "STALE" (no data)
    value: float
    limit: float
    unit: str

    def __str__(self) -> str:
        if self.level == "STALE":
            return f"STALE {self.signal}: no data"
        return f"{self.level} {self.signal} = {self.value:.1f} {self.unit} (limit {self.limit:g})"


def _level_arrays(sig: Signal, x: np.ndarray) -> np.ndarray:
    """0 = ok, 1 = warn, 2 = critical for each sample."""
    lvl = np.zeros(x.shape, dtype=np.int8)
    if sig.warn_hi is not None:
        lvl[x > sig.warn_hi] = 1
    if sig.warn_lo is not None:
        lvl[x < sig.warn_lo] = 1
    if sig.crit_hi is not None:
        lvl[x > sig.crit_hi] = 2
    if sig.crit_lo is not None:
        lvl[x < sig.crit_lo] = 2
    return lvl


def _active(sig: Signal, data: Mapping) -> np.ndarray | bool:
    """Where the signal's limits apply. A `when` condition on a missing/lost signal counts as false."""
    if not sig.when:
        return True
    other, op, value = parse_when(sig.when)
    if other not in data:
        return False
    return OPS[op](np.asarray(data[other], dtype=float), value)


def _has_limits(sig: Signal) -> bool:
    return any(getattr(sig, a) is not None for a in ("warn_lo", "warn_hi", "crit_lo", "crit_hi"))


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    edges = np.diff(np.concatenate([[0], mask.astype(np.int8), [0]]))
    return list(zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)))


def evaluate(db: SignalDB, values: Mapping[str, float]) -> list[Alert]:
    """Alerts for one snapshot of signal values (live use). NaN means the signal is lost."""
    out = []
    for name, val in values.items():
        sig = db.signals.get(name)
        if sig is None:
            continue
        if np.isnan(val):
            out.append(Alert(name, "STALE", float("nan"), float("nan"), sig.unit))
            continue
        if not _active(sig, values):
            continue
        lvl = int(_level_arrays(sig, np.array([val]))[0])
        if lvl == 0:
            continue
        if lvl == 2:
            limit = sig.crit_hi if sig.crit_hi is not None and val > sig.crit_hi else sig.crit_lo
        else:
            limit = sig.warn_hi if sig.warn_hi is not None and val > sig.warn_hi else sig.warn_lo
        out.append(Alert(name, "CRIT" if lvl == 2 else "WARN", float(val), float(limit), sig.unit))
    return sorted(out, key=lambda a: -LEVELS[a.level])


def scan(db: SignalDB, df: pd.DataFrame, min_duration: float = 0.3) -> pd.DataFrame:
    """Alert episodes over a whole session. Runs shorter than `min_duration` s are ignored (debounce).

    One limit excursion is one episode, reported at its worst level (a WARN that turns CRIT is a
    single CRIT episode). Stretches with no data are reported as STALE.
    """
    hz = df.attrs.get("hz", 100)
    t = df["t"].to_numpy()
    rows = []
    for name, sig in db.signals.items():
        if name not in df.columns:
            continue
        x = df[name].to_numpy(dtype=float)
        episodes = [(a, b, "STALE") for a, b in _runs(np.isnan(x))]
        if _has_limits(sig):
            lvl = np.where(_active(sig, df), _level_arrays(sig, x), 0)
            episodes += [(a, b, "CRIT" if (lvl[a:b] == 2).any() else "WARN") for a, b in _runs(lvl > 0)]
        for a, b, level in episodes:
            if (b - a) / hz < min_duration:
                continue
            seg = x[a:b]
            if level == "STALE":
                worst = float("nan")
            else:
                worst = seg[np.argmax(np.abs(seg - np.nanmedian(x)))]  # sample furthest from normal
            rows.append({
                "signal": name, "level": level, "t_start": t[a], "t_end": t[b - 1],
                "duration_s": (b - a) / hz, "peak": float(worst), "unit": sig.unit,
            })
    cols = ["signal", "level", "t_start", "t_end", "duration_s", "peak", "unit"]
    out = pd.DataFrame(rows, columns=cols)
    return out.sort_values(["t_start", "signal"]).reset_index(drop=True) if len(out) else out
