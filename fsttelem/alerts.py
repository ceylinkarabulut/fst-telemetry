"""Threshold alerts driven by the limits declared in signals.yaml."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import numpy as np
import pandas as pd

from .signals import Signal, SignalDB

LEVELS = {"WARN": 1, "CRIT": 2}


@dataclass(frozen=True)
class Alert:
    signal: str
    level: str     # "WARN" | "CRIT"
    value: float
    limit: float
    unit: str

    def __str__(self) -> str:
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


def evaluate(db: SignalDB, values: Mapping[str, float]) -> list[Alert]:
    """Alerts for one snapshot of signal values (live use)."""
    out = []
    for name, val in values.items():
        sig = db.signals.get(name)
        if sig is None:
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
    """Alert episodes over a whole session. Runs shorter than `min_duration` s are ignored (debounce)."""
    hz = df.attrs.get("hz", 100)
    t = df["t"].to_numpy()
    rows = []
    for name, sig in db.signals.items():
        if name not in df.columns or all(
            getattr(sig, a) is None for a in ("warn_lo", "warn_hi", "crit_lo", "crit_hi")
        ):
            continue
        x = df[name].to_numpy(dtype=float)
        lvl = _level_arrays(sig, x)
        for level_name, level in (("CRIT", 2), ("WARN", 1)):
            mask = lvl >= level if level_name == "WARN" else lvl == 2
            if not mask.any():
                continue
            edges = np.diff(np.concatenate([[0], mask.astype(np.int8), [0]]))
            starts, ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)
            for a, b in zip(starts, ends):
                if (b - a) / hz < min_duration:
                    continue
                seg = x[a:b]
                worst = seg[np.argmax(np.abs(seg - np.median(x)))]  # sample furthest from normal
                rows.append({
                    "signal": name, "level": level_name, "t_start": t[a], "t_end": t[b - 1],
                    "duration_s": (b - a) / hz, "peak": float(worst), "unit": sig.unit,
                })
    cols = ["signal", "level", "t_start", "t_end", "duration_s", "peak", "unit"]
    out = pd.DataFrame(rows, columns=cols)
    return out.sort_values(["t_start", "signal"]).reset_index(drop=True) if len(out) else out
