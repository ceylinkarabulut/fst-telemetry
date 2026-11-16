"""Read/write candump-style logs and decode them into a time-aligned DataFrame.

Format (compatible with `candump -L`, SavvyCAN, python-can's CanutilsLogReader):
    (1699999999.123456) can0 100#AABBCCDD11223344
"""
from __future__ import annotations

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


def read_log(path):
    ts, ids, words = [], [], []
    with Path(path).open("r", encoding="ascii") as f:
        for line in f:
            parts = line.split()
            if len(parts) < 3 or "#" not in parts[2]:
                continue
            cid, data = parts[2].split("#", 1)
            ts.append(float(parts[0][1:-1]))
            ids.append(int(cid, 16))
            words.append(bytes.fromhex(data).ljust(8, b"\x00")[:8])
    return (
        np.array(ts),
        np.array(ids, dtype=np.int64),
        np.frombuffer(b"".join(words), dtype="<u8").copy(),
    )


def decode(db: SignalDB, ts, ids, words, hz: int = 100) -> pd.DataFrame:
    """Zero-order-hold every signal onto a common `hz` grid (what a logger/analysis tool shows)."""
    ts = np.asarray(ts)
    t0 = ts.min()
    grid = np.arange(0.0, ts.max() - t0, 1.0 / hz)
    cols: dict[str, np.ndarray] = {"t": grid}
    for m in db.messages:
        sel = ids == m.id
        if not sel.any():
            continue
        tm = ts[sel] - t0
        idx = np.clip(np.searchsorted(tm, grid, side="right") - 1, 0, tm.size - 1)
        for name, vals in m.decode(words[sel]).items():
            sig = db.signals[name]
            if sig.scale == 1 and sig.offset == 0:
                vals = vals.astype(np.int64)
            cols[name] = vals[idx]
    df = pd.DataFrame(cols)
    df.attrs["hz"] = hz
    return df


def load(path, db: SignalDB | None = None, hz: int = 100) -> pd.DataFrame:
    db = db or SignalDB.load()
    ts, ids, words = read_log(path)
    return decode(db, ts, ids, words, hz=hz)
