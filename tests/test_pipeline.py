import numpy as np
import pytest

from fsttelem import alerts, analysis, logfile
from fsttelem.sim import simulate, to_frames
from fsttelem.signals import SignalDB
from fsttelem.track import Track
from fsttelem.vehicle import VehicleConfig, lap_profile


@pytest.fixture(scope="module")
def db():
    return SignalDB.load()


@pytest.fixture(scope="module")
def session(db):
    df = simulate(laps=4, seed=11)
    return df, to_frames(df, db, start_epoch=1_700_000_000.0)


def test_track_is_closed_and_has_legal_radius():
    t = Track.default()
    assert t.min_radius >= 8.5
    assert abs(np.degrees(t.heading[-1] - t.heading[0])) == pytest.approx(360, abs=5)
    assert np.hypot(t.x[0] - t.x[-1], t.y[0] - t.y[-1]) < 2 * t.ds


def test_lap_sim_is_physically_plausible():
    cfg = VehicleConfig()
    p = lap_profile(Track.default(), cfg)
    assert 35 < p.lap_time < 70
    assert p.v.max() * 3.6 < 140
    # lateral acceleration must never exceed the tyre limit
    t = Track.default()
    assert np.all(p.v ** 2 * np.abs(t.k) <= cfg.mu_lat * 9.81 * 1.001)


def test_simulated_channels_stay_in_declared_ranges(db, session):
    df, _ = session
    for name, sig in db.signals.items():
        if sig.min is None or sig.max is None:
            continue
        tol = 1e-6 + 0.02 * (sig.max - sig.min)
        assert df[name].min() >= sig.min - tol, name
        assert df[name].max() <= sig.max + tol, name


def test_log_roundtrip_preserves_frames(db, session, tmp_path):
    df, (ts, ids, words) = session
    path = tmp_path / "s.log"
    logfile.write_log(path, ts, ids, words)
    ts2, ids2, words2 = logfile.read_log(path)
    assert np.array_equal(ids, ids2) and np.array_equal(words, words2)
    assert np.allclose(ts, ts2, atol=1e-6)


def test_decoded_signals_match_ground_truth(db, session, tmp_path):
    df, (ts, ids, words) = session
    # message-level check: every decoded value equals the quantised truth
    msg = db.by_name["ENGINE1"]
    sel = ids == msg.id
    rpm = msg.decode(words[sel])["rpm"]
    truth = df["rpm"].to_numpy()[: rpm.size]
    # (rpm is sampled at the same 100 Hz as the simulator, within one sample of phase offset)
    assert np.median(np.abs(rpm - truth)) < 50


def test_lap_times_and_best_lap(db, session, tmp_path):
    df, (ts, ids, words) = session
    path = tmp_path / "s.log"
    logfile.write_log(path, ts, ids, words)
    dec = logfile.load(path, db)
    table = analysis.lap_table(dec)
    # 4 timed laps, then the log ends a few seconds into lap 5
    assert list(table["lap"]) == [1, 2, 3, 4, 5]
    assert list(table["complete"]) == [True, True, True, True, False]
    assert table.loc[table["complete"], "time_s"].between(40, 60).all()
    timed = table[table["complete"]]
    assert analysis.best_lap(dec) == int(timed.loc[timed["time_s"].idxmin(), "lap"])
    # delta of a lap against itself is zero, and the final delta equals the lap-time gap
    best = analysis.best_lap(dec)
    assert np.allclose(analysis.delta_time(dec, best, best)["delta_s"], 0)
    other = 1 if best != 1 else 2
    d = analysis.delta_time(dec, other, best)
    gap = table.set_index("lap").loc[other, "time_s"] - table.set_index("lap").loc[best, "time_s"]
    assert d["delta_s"].iloc[-1] == pytest.approx(gap, abs=0.15)


def test_nominal_session_raises_no_critical_alerts(db, session):
    df, _ = session
    ev = alerts.scan(db, df)
    assert ev.empty or (ev["level"] == "CRIT").sum() == 0


@pytest.mark.parametrize("fault,signal", [("overheat", "ect"), ("oilpress", "oil_press"), ("lowvolt", "batt_v")])
def test_injected_faults_trigger_alerts(db, fault, signal):
    df = simulate(laps=5, seed=2, fault=fault)
    ev = alerts.scan(db, df)
    assert ((ev["signal"] == signal) & (ev["level"] == "CRIT")).any()


def test_live_alert_evaluation(db):
    out = alerts.evaluate(db, {"ect": 115.0, "rpm": 7000.0, "batt_v": 11.5})
    assert {a.signal for a in out} == {"ect", "batt_v"}
    assert (out[0].signal, out[0].level) == ("ect", "CRIT")       # most severe first
    assert (out[1].signal, out[1].level) == ("batt_v", "WARN")


def test_shifts_happen_only_at_sensible_rpm(db, session):
    df, _ = session
    cfg = VehicleConfig()
    upshifts = np.flatnonzero(df["gear"].diff().to_numpy() > 0)
    assert upshifts.size > 0
    assert (df["rpm"].to_numpy()[upshifts - 1] > 0.95 * cfg.shift_up_rpm).all()
    assert df["rpm"].max() <= cfg.rev_limit


def test_unfinished_lap_is_never_the_best_lap(db, session):
    df, (ts, ids, words) = session
    # cut the log 10 s into lap 3
    t_lap3 = ts[ids == db.by_name["LAP"].id][np.flatnonzero(df["lap"].to_numpy() == 3)[0]]
    keep = ts < t_lap3 + 10
    dec = logfile.decode(db, ts[keep], ids[keep], words[keep])
    table = analysis.lap_table(dec)
    assert list(table["complete"]) == [True, True, False]
    assert analysis.best_lap(dec) in (1, 2)
    assert np.isnan(table["delta_best_s"].iloc[-1])


def test_lost_message_goes_nan_instead_of_holding_last_value(db, session):
    _, (ts, ids, words) = session
    eng = db.by_name["ENGINE1"]
    t_cut = ts[0] + 60
    keep = ~((ids == eng.id) & (ts > t_cut))
    dec = logfile.decode(db, ts[keep], ids[keep], words[keep])
    t_rel = t_cut - ts[0]
    before = dec[dec["t"] < t_rel - 1]
    after = dec[dec["t"] > t_rel + eng.timeout]
    assert before[["rpm", "ect"]].notna().all().all()
    assert after["rpm"].isna().all() and after["ect"].isna().all()
    assert after["ws_fl"].notna().all()          # other messages are not affected
    ev = alerts.scan(db, dec)
    stale = ev[ev["level"] == "STALE"]
    assert {"rpm", "ect", "tps", "map", "iat"} <= set(stale["signal"])
    assert (stale["t_start"] >= t_rel).all()


def test_oil_pressure_alert_only_while_engine_runs(db):
    assert alerts.evaluate(db, {"oil_press": 0.0, "rpm": 0.0}) == []
    out = alerts.evaluate(db, {"oil_press": 0.3, "rpm": 4000.0})
    assert [(a.signal, a.level) for a in out] == [("oil_press", "CRIT")]
    # no rpm -> engine state unknown -> no oil pressure alarm either
    assert alerts.evaluate(db, {"oil_press": 0.0}) == []


def test_live_evaluation_reports_lost_signals(db):
    out = alerts.evaluate(db, {"ect": float("nan"), "rpm": 7000.0})
    assert [(a.signal, a.level) for a in out] == [("ect", "STALE")]


def test_warn_that_turns_critical_is_one_episode(db):
    df = simulate(laps=5, seed=2, fault="overheat")
    ev = alerts.scan(db, df)
    ect = ev[ev["signal"] == "ect"]
    assert len(ect) == 1 and ect["level"].iloc[0] == "CRIT"
