"""Telemetry simulator: drives a virtual MT-07 car around the track and emits every sensor channel.

`simulate()` returns a wide DataFrame (ground truth, `hz` samples/s) whose columns include every
signal in signals.yaml. `to_frames()` then turns it into timestamped CAN frames exactly as the
real bus would carry them (per-message rates, 8-byte payloads, quantised by scale/offset).
"""
from __future__ import annotations

import time
from typing import Optional

import numpy as np
import pandas as pd

from .signals import SignalDB
from .track import Track
from .vehicle import G, VehicleConfig, lap_profile

FAULTS = ("overheat", "oilpress", "lowvolt")

# Local origin for GPS output (approximate, Izmir). Only used to turn metres into lat/lon.
LAT0, LON0 = 38.3960, 27.0460


def _lowpass(x, dt: float, tau: float) -> np.ndarray:
    alpha = 1.0 - np.exp(-dt / tau)
    return pd.Series(x).ewm(alpha=alpha, adjust=False).mean().to_numpy()


def _smooth_noise(rng, n: int, window: int) -> np.ndarray:
    x = rng.standard_normal(n + 4 * window)
    k = np.hanning(2 * window + 1)
    k /= k.sum()
    y = np.convolve(x, k, mode="same")[2 * window:-2 * window]
    return y / y.std()


def simulate(
    laps: int = 5,
    seed: int = 1,
    hz: int = 100,
    cfg: Optional[VehicleConfig] = None,
    track: Optional[Track] = None,
    fault: Optional[str] = None,
) -> pd.DataFrame:
    if fault is not None and fault not in FAULTS:
        raise ValueError(f"fault must be one of {FAULTS}")
    cfg = cfg or VehicleConfig()
    track = track or Track.default()
    rng = np.random.default_rng(seed)
    dt = 1.0 / hz
    prof = lap_profile(track, cfg)
    ns = len(track.s)

    # ---- speed vs. time for each lap (driver pace varies lap to lap) -----------------------
    s_parts, v_parts, lap_parts = [], [], []
    # one extra lap at the end is cut after a few seconds: the last timed lap is closed by a beacon
    # and the log ends mid-lap, like a real session
    for lap in range(1, laps + 2):
        pace = 0.955 if lap == 1 else rng.uniform(0.965, 0.995)
        v_s = np.minimum(prof.v, prof.v * pace * (1 + 0.018 * _smooth_noise(rng, ns, 15)))
        v_mid = 0.5 * (v_s + np.roll(v_s, -1))
        dts = track.ds / v_mid
        t_s = np.concatenate([[0.0], np.cumsum(dts)[:-1]])
        tk = np.arange(0, dts.sum() if lap <= laps else 3.0, dt)
        s_parts.append(np.interp(tk, t_s, track.s))
        v_parts.append(np.interp(tk, t_s, v_s))
        lap_parts.append(np.full(tk.size, lap))
    s = np.concatenate(s_parts)
    v = _lowpass(np.concatenate(v_parts), dt, 0.10)
    lap = np.concatenate(lap_parts)
    n = s.size
    t = np.arange(n) * dt
    total = t[-1]

    # ---- kinematics --------------------------------------------------------------------------
    kappa = np.interp(s, track.s, track.k)
    px, py = np.interp(s, track.s, track.x), np.interp(s, track.s, track.y)
    ax = _lowpass(np.gradient(v, dt), dt, 0.05)            # m/s^2
    ay = v * v * kappa                                       # m/s^2, + = left turn
    yaw = v * kappa                                          # rad/s

    # ---- gearbox / engine speed (shift state machine) ---------------------------------------
    ratios = cfg.total_ratios
    gear = np.zeros(n, dtype=int)
    shifting = np.zeros(n, dtype=bool)
    w2rpm = cfg.rpm_per_ms
    g = next((i + 1 for i, r in enumerate(ratios) if v[0] * w2rpm * r <= 0.9 * cfg.shift_up_rpm), len(ratios))
    shift_until = -1
    for i in range(n):
        rp = v[i] * w2rpm * ratios[g - 1]
        if i >= shift_until:
            if rp > cfg.shift_up_rpm and g < len(ratios):
                g += 1
                shift_until = i + int(0.08 * hz)
            elif rp < cfg.shift_down_rpm and g > 1:
                g -= 1
                shift_until = i + int(0.10 * hz)
        gear[i] = g
        shifting[i] = i < shift_until
    rpm_wheel = v * w2rpm * ratios[gear - 1]
    slip = rpm_wheel < cfg.clutch_slip_rpm
    rpm = np.maximum(rpm_wheel, cfg.clutch_slip_rpm) + rng.normal(0, 15, n)
    rpm = np.clip(_lowpass(rpm, dt, 0.02), 0, cfg.rev_limit)
    clutch = np.where(slip, np.clip((cfg.clutch_slip_rpm - rpm_wheel) / cfg.clutch_slip_rpm * 120, 0, 60), 0.0)

    # ---- driver inputs ----------------------------------------------------------------------
    f_avail = cfg.torque(rpm) * ratios[gear - 1] * cfg.driveline_eff / cfg.wheel_radius
    a_avail = np.maximum(f_avail / cfg.mass, 0.5)
    a_resist = cfg.drag_force(v) / cfg.mass
    a_req = ax + a_resist
    eng_brake = 2.0 * rpm / 10000.0
    throttle_ratio = np.clip(a_req / a_avail, 0, 1)
    apps = 100 * throttle_ratio ** 1.4
    apps = np.where(a_req < -eng_brake, 0.0, apps)
    brake_g = np.clip((-a_req - eng_brake) / G, 0, None)
    tps = np.clip(_lowpass(apps, dt, 0.04) + rng.normal(0, 0.15, n), 0, 100)
    apps = np.clip(_lowpass(apps, dt, 0.015) + rng.normal(0, 0.1, n), 0, 100)
    brake_f = np.clip(_lowpass(46 * brake_g, dt, 0.02) + rng.normal(0, 0.15, n), 0, None)
    brake_r = brake_f * 0.46

    # ---- engine ------------------------------------------------------------------------------
    load = _lowpass(tps / 100, dt, 20.0)
    ect = 90 - 20 * np.exp(-t / 120) + 3 * load + _lowpass(rng.normal(0, 0.6, n), dt, 3.0)
    iat = 30 + 9 * (1 - np.exp(-t / 120)) + 4 * load + rng.normal(0, 0.2, n)
    oil_temp = _lowpass(ect + 12, dt, 40.0) + rng.normal(0, 0.1, n)
    oil_press = (1.3 + 4.0 * rpm / 10000) * (1 - 0.002 * (oil_temp - 90)) + rng.normal(0, 0.03, n)
    map_kpa = 28 + 58 * (tps / 100) ** 0.8 + 0.0015 * rpm * (tps / 100) + rng.normal(0, 0.4, n)
    lam = np.where((tps < 2) & (rpm > 3500), 1.35, 1.0 - 0.14 * (tps / 100) ** 1.5) + rng.normal(0, 0.004, n)
    ign_adv = 14 + 12 * rpm / 10000 - 8 * tps / 100 + rng.normal(0, 0.1, n)
    fuel_press = 3.0 - 0.05 * tps / 100 + rng.normal(0, 0.012, n)
    inj_pw = np.where(lam > 1.2, 0.0, np.clip(0.6 + 5.8 * (map_kpa - 25) / 80 / lam, 0.3, None)) + rng.normal(0, 0.01, n)
    batt_v = 13.95 + 0.12 * np.sin(2 * np.pi * rpm / 6000) - 0.12 * shifting + _lowpass(rng.normal(0, 0.05, n), dt, 0.5)
    egt = 450 + _lowpass(420 * (tps / 100) * (rpm / 10000), dt, 2.0) + rng.normal(0, 2.0, n)

    # ---- fault injection (for demoing the alert system) -------------------------------------
    if fault:
        t_f = 0.4 * total
        ramp = np.clip((t - t_f) / 100.0, 0, 1)
        if fault == "overheat":
            ect = ect + 28 * ramp
            oil_temp = oil_temp + 25 * ramp
        elif fault == "oilpress":
            oil_press = oil_press * (1 - 0.85 * np.clip((t - t_f) / 15.0, 0, 1))
        elif fault == "lowvolt":
            batt_v = batt_v - 3.5 * np.clip((t - t_f) / 40.0, 0, 1)

    # ---- chassis / sensors --------------------------------------------------------------------
    ay_g, ax_g = ay / G, ax / G
    steer = np.degrees(np.arctan(cfg.wheelbase * kappa) + 0.014 * ay_g) * 4.2 + rng.normal(0, 0.15, n)
    right_load = 0.5 + 0.5 * np.clip(ay_g / cfg.mu_lat, -1, 1)
    bump = [_lowpass(rng.normal(0, 1, n), dt, 0.03) * 0.9 for _ in range(4)]
    roll_mm, pitch_mm = 12.0 * ay_g, 8.0 * ax_g
    z0 = 35.0
    susp_fl = z0 - roll_mm - pitch_mm + bump[0]
    susp_fr = z0 + roll_mm - pitch_mm + bump[1]
    susp_rl = z0 - roll_mm + pitch_mm + bump[2]
    susp_rr = z0 + roll_mm + pitch_mm + bump[3]
    susp = [np.clip(x, 0.5, 69.5) for x in (susp_fl, susp_fr, susp_rl, susp_rr)]

    v_kph = v * 3.6
    half_f, half_r = cfg.track_f / 2, cfg.track_r / 2
    drive_slip = 1 + 0.07 * np.clip(ax_g, 0, 1) * (tps > 5)
    ws_fl = (v - yaw * half_f) * 3.6 * (1 - 0.01 * brake_g)
    ws_fr = (v + yaw * half_f) * 3.6 * (1 - 0.01 * brake_g)
    ws_rl = (v - yaw * half_r) * 3.6 * drive_slip
    ws_rr = (v + yaw * half_r) * 3.6 * drive_slip
    ws = [np.clip(x + rng.normal(0, 0.05, n), 0, None) for x in (ws_fl, ws_fr, ws_rl, ws_rr)]

    imu_ax = ax_g + rng.normal(0, 0.012, n) + 0.01 * bump[2]
    imu_ay = ay_g + rng.normal(0, 0.012, n)
    imu_az = 1.0 + 0.04 * (bump[0] + bump[1]) + rng.normal(0, 0.01, n)
    yaw_rate = np.degrees(yaw) + rng.normal(0, 0.25, n)

    # tyre surface temperatures (slow thermal lag)
    lat_heat = np.abs(ay_g) / cfg.mu_lat
    tt = []
    for load_i, front, left in ((1 - right_load, True, True), (right_load, True, False),
                                (1 - right_load, False, True), (right_load, False, False)):
        target = 48 + 50 * (lat_heat * (0.6 + 0.8 * load_i) + 0.25 * brake_g * front + 0.25 * np.clip(ax_g, 0, 1) * (not front))
        tt.append(_lowpass(target, dt, 15.0) + rng.normal(0, 0.1, n))
    # lowpass starts at target[0]; blend in a cold start
    cold = 1 - np.exp(-t / 25)
    tt = [45 + (x - 45) * cold for x in tt]

    # GPS: local metres -> lat/lon with ~0.3 m noise
    lat = LAT0 + (py + rng.normal(0, 0.3, n)) / 111_320.0
    lon = LON0 + (px + rng.normal(0, 0.3, n)) / (111_320.0 * np.cos(np.radians(LAT0)))
    heading = (90 - np.degrees(np.arctan2(np.gradient(py), np.gradient(px)))) % 360

    df = pd.DataFrame({
        "t": t, "s": s, "x": px, "y": py,
        "rpm": rpm, "tps": tps, "map": map_kpa, "ect": ect, "iat": iat,
        "oil_press": oil_press, "oil_temp": oil_temp, "lam": lam, "ign_adv": ign_adv,
        "fuel_press": fuel_press, "inj_pw": inj_pw, "batt_v": batt_v, "egt": egt,
        "gear": gear, "clutch_pos": clutch, "shift_active": shifting.astype(int),
        "ws_fl": ws[0], "ws_fr": ws[1], "ws_rl": ws[2], "ws_rr": ws[3],
        "steer": steer, "brake_f": brake_f, "brake_r": brake_r, "apps": apps,
        "susp_fl": susp[0], "susp_fr": susp[1], "susp_rl": susp[2], "susp_rr": susp[3],
        "ax": imu_ax, "ay": imu_ay, "az": imu_az, "yaw_rate": yaw_rate,
        "lat": lat, "lon": lon,
        "gps_speed": np.clip(v_kph + rng.normal(0, 0.2, n), 0, None), "gps_heading": heading,
        "gps_sats": np.full(n, 12), "gps_fix": np.full(n, 3),
        "tt_fl": tt[0], "tt_fr": tt[1], "tt_rl": tt[2], "tt_rr": tt[3],
        "lap": lap,
    })
    df.attrs["hz"] = hz
    return df


def to_frames(df: pd.DataFrame, db: SignalDB, start_epoch: Optional[float] = None):
    """Ground-truth DataFrame -> time-ordered CAN frames (timestamps, ids, uint64 payload words)."""
    hz = df.attrs.get("hz", 100)
    t_end = float(df["t"].iloc[-1])
    start = time.time() if start_epoch is None else start_epoch
    ts_all, id_all, w_all = [], [], []
    for m in db.messages:
        count = int(t_end * m.rate_hz)
        tm = np.arange(count) / m.rate_hz + (m.id % 10) * 0.0004     # small per-message phase offset
        idx = np.minimum((tm * hz).astype(int), len(df) - 1)
        values = {s.name: df[s.name].to_numpy()[idx] for s in m.signals}
        ts_all.append(start + tm)
        id_all.append(np.full(count, m.id, dtype=np.int64))
        w_all.append(m.encode(values))
    ts, ids, words = np.concatenate(ts_all), np.concatenate(id_all), np.concatenate(w_all)
    order = np.argsort(ts, kind="stable")
    return ts[order], ids[order], words[order]
