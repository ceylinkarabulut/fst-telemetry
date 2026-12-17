"""Read/write candump-style logs and decode them into a time-aligned DataFrame.

Format (compatible with `candump -L`, SavvyCAN, python-can's CanutilsLogReader):
    (1699999999.123456) can0 100#AABBCCDD11223344

Remote frames, CAN FD frames and unreadable lines are skipped (with a warning), not fatal.
"""
from __future__ import annotations

import warnings
from pathlib import Path

import numpy as np
import pandas as pd

from .signals import SignalDB


def write_log(path, ts, ids, words, channel: str = "can0") -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = np.asarray(words, dtype="<u8").tobytes().hex().upper()
    with path.open("w", encoding="ascii", newline="\n") as f:
        f.writelines(
            f"({t:.6f}) {channel} {i:03X}#{payload[16 * k:16 * k + 16]}\n"
            for k, (t, i) in enumerate(zip(ts, ids))
        )
    return len(ids)


def _parse_line(line: str):
    """One log line -> (t, id, 8-byte payload), or None if it is not a classic data frame."""
    parts = line.split()
    if len(parts) < 3 or "#" not in parts[2]:
        return None
    cid, data = parts[2].split("#", 1)
    if data.startswith(("#", "R")):          # CAN FD (id##flags...) / remote frame
        return None
    payload = bytes.fromhex(data)
    if len(payload) > 8:
        return None
    return float(parts[0].strip("()")), int(cid, 16), payload.ljust(8, b"\x00")


def read_log(path):
    ts, ids, words = [], [], []
    skipped = 0
    with Path(path).open("r", encoding="ascii", errors="replace") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                frame = _parse_line(line)
            except ValueError:
                frame = None
            if frame is None:
                skipped += 1
                continue
            ts.append(frame[0])
            ids.append(frame[1])
            words.append(frame[2])
    if skipped:
        warnings.warn(f"{path}: skipped {skipped} line(s) that are not classic CAN data frames")
    ts = np.array(ts)
    order = np.argsort(ts, kind="stable")    # candump on several interfaces is not always sorted
    return (
        ts[order],
        np.array(ids, dtype=np.int64)[order],
        np.frombuffer(b"".join(words), dtype="<u8")[order].copy(),
    )


def decode(db: SignalDB, ts, ids, words, hz: int = 100, t_end: float | None = None) -> pd.DataFrame:
    """Zero-order-hold every signal onto a common `hz` grid (what a logger/analysis tool shows).

    A value is only held for the message's timeout. When a message stops arriving (or has not
    arrived yet) the signal is NaN, so a dead sensor never shows its last value as current.
    `t_end` extends the grid past the last frame (live view: the bus may have gone quiet).
    """
    ts = np.asarray(ts)
    t0 = ts.min()
    end = ts.max() if t_end is None else max(t_end, ts.max())
    grid = np.arange(0.0, end - t0, 1.0 / hz)
    cols: dict[str, np.ndarray] = {"t": grid}
    for m in db.messages:
        sel = ids == m.id
        if not sel.any():
            continue
        tm = ts[sel] - t0
        last = np.searchsorted(tm, grid, side="right") - 1
        idx = np.clip(last, 0, tm.size - 1)
        lost = np.abs(grid - tm[idx]) > m.timeout    # also covers the time before the first frame
        for name, vals in m.decode(words[sel]).items():
            sig = db.signals[name]
            col = vals[idx].astype(float)
            col[lost] = np.nan
            if sig.scale == 1 and sig.offset == 0 and not lost.any():
                col = col.astype(np.int64)
            cols[name] = col
    df = pd.DataFrame(cols)
    df.attrs["hz"] = hz
    return df


def load(path, db: SignalDB | None = None, hz: int = 100) -> pd.DataFrame:
    db = db or SignalDB.load()
    ts, ids, words = read_log(path)
    return decode(db, ts, ids, words, hz=hz)
