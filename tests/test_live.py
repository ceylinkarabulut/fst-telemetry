import io
import time

import numpy as np
import pytest

from fsttelem import analysis, logfile
from fsttelem.live import LiveBuffer, Stdin
from fsttelem.sim import simulate, to_frames
from fsttelem.signals import SignalDB


@pytest.fixture(scope="module")
def db():
    return SignalDB.load()


@pytest.fixture(scope="module")
def frames(db):
    df = simulate(laps=3, seed=5)
    return df, to_frames(df, db, start_epoch=1_700_000_000.0)


def test_window_matches_offline_decode(db, frames):
    _, (ts, ids, words) = frames
    buf = LiveBuffer(db, keep_s=30)
    for k in range(0, ts.size, 5000):
        buf.push(ts[k:k + 5000], ids[k:k + 5000], words[k:k + 5000])
    w = buf.window(5)
    assert w is not None and len(w) > 400
    last = w.iloc[-1]
    # zero-order hold: each signal shows the newest frame of its message at that time
    for name in ("rpm", "ect", "gear", "ws_fl", "lap"):
        msg = db.by_name[db.signals[name].message]
        k = np.flatnonzero((ids == msg.id) & (ts <= last["t"] + 1e-9))[-1]
        assert last[name] == pytest.approx(msg.decode(words[k])[name][0], abs=1e-6)


def test_lap_times_match_lap_table(db, frames):
    df, (ts, ids, words) = frames
    buf = LiveBuffer(db)
    buf.push(ts, ids, words)
    laps = analysis.lap_table(logfile.decode(db, ts, ids, words))
    timed = laps[laps["complete"]]
    # the buffer never saw lap 1 start (the log begins in it), so it cannot time it
    timed = timed[timed["lap"] > 1]
    assert sorted(buf.lap_times) == timed["lap"].tolist()
    for lap, t in zip(timed["lap"], timed["time_s"]):
        assert buf.lap_times[lap] == pytest.approx(t, abs=0.02)


def test_quiet_bus_goes_stale(db, frames):
    _, (ts, ids, words) = frames
    buf = LiveBuffer(db)
    buf.GRACE_S = 0.0
    buf.push(ts[:20000], ids[:20000], words[:20000])
    assert not np.isnan(buf.window(1)["rpm"].iloc[-1])
    time.sleep(0.15)    # longer than the 30 ms ENGINE1 timeout
    assert np.isnan(buf.window(1)["rpm"].iloc[-1])
    buf.keep_s = 0
    buf.now = lambda: ts[19999] + 100.0
    w = buf.window(5)
    assert len(w) == 1 and w.drop(columns="t").isna().all(axis=None)


def test_stdin_source(db, frames, tmp_path):
    _, (ts, ids, words) = frames
    log = tmp_path / "s.log"
    logfile.write_log(log, ts[:3000], ids[:3000], words[:3000])
    text = log.read_text() + "(1700000099.0) can0 7FF#R\nnot a frame\n"
    buf = LiveBuffer(db)
    src = Stdin(buf, stream=io.StringIO(text), record=str(tmp_path / "rec.log"))
    src.run()
    assert buf.frames == 3000
    rts, rids, rwords = logfile.read_log(tmp_path / "rec.log")
    assert rids.tolist() == ids[:3000].tolist() and (rwords == words[:3000]).all()
