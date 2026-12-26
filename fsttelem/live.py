"""Live data: read CAN frames as they arrive and keep the last few seconds for the dashboard.

Sources:
    replay a log file in real time      LogReplay("data/session.log", speed=1)
    candump -L piped into stdin         Stdin()        e.g. candump -L can0 | fsttelem live -
    a python-can bus (SocketCAN, PCAN)  CanBus("can0", interface="socketcan")

Every source runs in its own thread and pushes frames into a LiveBuffer. The dashboard only
reads from the buffer, so it never blocks on the bus.
"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import logfile
from .signals import SignalDB


class LiveBuffer:
    """Thread-safe store of recent frames plus lap timing.

    Time is "car time": the timestamps on the frames. `now()` is the newest frame time plus the
    wall time since it arrived, so a silent bus still moves the clock forward and goes STALE.
    """

    # frames come in batches (reader flush, replay tick), so a short gap is not silence
    GRACE_S = 0.25

    def __init__(self, db: SignalDB, keep_s: float = 60.0, speed: float = 1.0):
        self.db = db
        self.keep_s = keep_s
        self.speed = speed
        self._lock = threading.Lock()
        self._chunks: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = []
        self._last_t: float | None = None
        self._last_wall = 0.0
        self.frames = 0
        self._rate: list[tuple[float, int]] = []    # (wall time, frame count) for frames/s
        lap_msg = [m for m in db.messages if any(s.name == "lap" for s in m.signals)]
        self._lap_msg = lap_msg[0] if lap_msg else None
        self.lap: int | None = None
        self.lap_start: dict[int, float] = {}
        self.lap_times: dict[int, float] = {}

    def push(self, ts, ids, words) -> None:
        ts = np.asarray(ts, dtype=float)
        if ts.size == 0:
            return
        ids = np.asarray(ids, dtype=np.int64)
        words = np.asarray(words, dtype=np.uint64)
        wall = time.monotonic()
        with self._lock:
            self._chunks.append((ts, ids, words))
            self._last_t = float(ts.max()) if self._last_t is None else max(self._last_t, float(ts.max()))
            self._last_wall = wall
            self.frames += ts.size
            self._rate.append((wall, self.frames))
            self._rate = [r for r in self._rate if wall - r[0] <= 2.0]
            cut = self._last_t - self.keep_s
            self._chunks = [c for c in self._chunks if c[0].max() >= cut]
            self._track_laps(ts, ids, words)

    def _track_laps(self, ts, ids, words) -> None:
        if self._lap_msg is None:
            return
        sel = ids == self._lap_msg.id
        if not sel.any():
            return
        for t, lap in zip(ts[sel], self._lap_msg.decode(words[sel])["lap"]):
            lap = int(lap)
            if lap == self.lap:
                continue
            # only a lap whose start we saw gets a time
            if self.lap is not None:
                if self.lap in self.lap_start and self.lap > 0:
                    self.lap_times[self.lap] = float(t) - self.lap_start[self.lap]
                self.lap_start[lap] = float(t)
            self.lap = lap

    def lap_info(self) -> tuple[int | None, float, float, float]:
        """(current lap, time into it, last lap time, best lap time). NaN where unknown."""
        now = self.now()
        with self._lock:
            lap = self.lap
            start = self.lap_start.get(lap) if lap is not None else None
            times = dict(self.lap_times)
        nan = float("nan")
        into = now - start if start is not None and now is not None else nan
        last = times[max(times)] if times else nan
        best = min(times.values()) if times else nan
        return lap, into, last, best

    def now(self) -> float | None:
        with self._lock:
            if self._last_t is None:
                return None
            quiet = time.monotonic() - self._last_wall
            return self._last_t + max(0.0, quiet - self.GRACE_S) * self.speed

    def silent_for(self) -> float:
        """Wall seconds since the last frame arrived (inf before the first one)."""
        with self._lock:
            return float("inf") if self._last_t is None else time.monotonic() - self._last_wall

    def rate(self) -> float:
        """Frames per second over the last ~2 s of wall time."""
        wall = time.monotonic()
        with self._lock:
            r = [x for x in self._rate if wall - x[0] <= 2.0]
            if len(r) < 2:
                return 0.0
            return (r[-1][1] - r[0][1]) / (wall - r[0][0])

    def window(self, seconds: float, hz: int = 100) -> pd.DataFrame | None:
        """Decoded signals for the last `seconds` up to now, same columns as logfile.decode."""
        now = self.now()
        with self._lock:
            if now is None or not self._chunks:
                return None
            ts = np.concatenate([c[0] for c in self._chunks])
            ids = np.concatenate([c[1] for c in self._chunks])
            words = np.concatenate([c[2] for c in self._chunks])
        # look back one extra second so slow messages (GPS, tyres) have a value at the window start
        sel = ts >= now - seconds - 1.0
        if not sel.any():
            # bus quiet for longer than the window: one row with every signal lost
            df = pd.DataFrame({"t": [now], **{k: [np.nan] for k in self.db.signals}})
            df.attrs["hz"] = hz
            return df
        order = np.argsort(ts[sel], kind="stable")
        df = logfile.decode(self.db, ts[sel][order], ids[sel][order], words[sel][order], hz=hz, t_end=now)
        t0 = ts[sel].min()
        df["t"] = df["t"] + t0
        return df[df["t"] >= now - seconds].reset_index(drop=True)


class Source(threading.Thread):
    """Base reader thread. Subclasses implement run() and call self.buf.push()."""

    name_str = "source"

    def __init__(self, buf: LiveBuffer, record: str | None = None):
        super().__init__(daemon=True)
        self.buf = buf
        self.stop_event = threading.Event()
        self._rec = Path(record).open("w", encoding="ascii", newline="\n") if record else None
        self.error: str | None = None

    def emit(self, ts, ids, words) -> None:
        self.buf.push(ts, ids, words)
        if self._rec is not None:
            payload = np.asarray(words, dtype="<u8").tobytes().hex().upper()
            self._rec.writelines(f"({t:.6f}) can0 {i:03X}#{payload[16 * k:16 * k + 16]}\n"
                                 for k, (t, i) in enumerate(zip(ts, ids)))
            self._rec.flush()

    def stop(self) -> None:
        self.stop_event.set()

    def close(self) -> None:
        if self._rec is not None:
            self._rec.close()


class LogReplay(Source):
    """Plays a log back at its original pace (times `speed`), optionally in a loop."""

    def __init__(self, buf: LiveBuffer, path, speed: float = 1.0, loop: bool = False, **kw):
        super().__init__(buf, **kw)
        self.name_str = f"replay {Path(path).name}"
        self.ts, self.ids, self.words = logfile.read_log(path)
        self.speed = speed
        self.loop = loop

    def run(self) -> None:
        shift = 0.0
        span = self.ts[-1] - self.ts[0] + 0.01
        while not self.stop_event.is_set():
            t0, wall0 = self.ts[0], time.monotonic()
            i, n = 0, self.ts.size
            while i < n and not self.stop_event.is_set():
                due = t0 + (time.monotonic() - wall0) * self.speed
                j = int(np.searchsorted(self.ts, due, side="right"))
                if j > i:
                    self.emit(self.ts[i:j] + shift, self.ids[i:j], self.words[i:j])
                    i = j
                time.sleep(0.01)
            if not self.loop:
                break
            shift += span    # keep time increasing so lap timing is not confused
        self.close()


class Stdin(Source):
    """Reads `candump -L` lines from stdin, e.g. `candump -L can0 | fsttelem live -`."""

    name_str = "stdin"

    def __init__(self, buf: LiveBuffer, stream=None, **kw):
        super().__init__(buf, **kw)
        self.stream = stream or sys.stdin

    def run(self) -> None:
        batch: list[tuple] = []
        last_flush = time.monotonic()
        for line in self.stream:
            if self.stop_event.is_set():
                break
            try:
                frame = logfile._parse_line(line)
            except ValueError:
                frame = None
            if frame is not None:
                batch.append(frame)
            if batch and (len(batch) >= 200 or time.monotonic() - last_flush > 0.05):
                self._flush(batch)
                batch, last_flush = [], time.monotonic()
        if batch:
            self._flush(batch)
        self.close()

    def _flush(self, batch) -> None:
        ts = [f[0] for f in batch]
        ids = [f[1] for f in batch]
        words = np.frombuffer(b"".join(f[2] for f in batch), dtype="<u8")
        self.emit(ts, ids, words)


class CanBus(Source):
    """Reads a real bus through python-can (pip install python-can)."""

    def __init__(self, buf: LiveBuffer, channel: str, interface: str = "socketcan",
                 bitrate: int | None = None, **kw):
        super().__init__(buf, **kw)
        try:
            import can
        except ImportError as e:
            raise SystemExit("live mode on a real bus needs python-can: pip install python-can") from e
        self.name_str = f"{interface} {channel}"
        args = {"channel": channel, "interface": interface}
        if bitrate:
            args["bitrate"] = bitrate
        try:
            self.bus = can.Bus(**args)
        except (can.CanError, OSError, ValueError) as e:
            raise SystemExit(f"could not open {self.name_str}: {e}") from e

    def run(self) -> None:
        ts, ids, words = [], [], []
        last_flush = time.monotonic()
        try:
            while not self.stop_event.is_set():
                msg = self.bus.recv(timeout=0.05)
                # same rules as the log reader: classic data frames only
                if msg is not None and not msg.is_remote_frame and not msg.is_error_frame \
                        and not getattr(msg, "is_fd", False) and len(msg.data) <= 8:
                    ts.append(msg.timestamp)
                    ids.append(msg.arbitration_id)
                    words.append(bytes(msg.data).ljust(8, b"\x00"))
                if ts and (len(ts) >= 200 or time.monotonic() - last_flush > 0.05):
                    self.emit(ts, ids, np.frombuffer(b"".join(words), dtype="<u8"))
                    ts, ids, words = [], [], []
                    last_flush = time.monotonic()
        except Exception as e:    # shown on the dashboard instead of killing the thread silently
            self.error = str(e)
        finally:
            self.bus.shutdown()
            self.close()
