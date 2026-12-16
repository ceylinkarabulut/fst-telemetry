"""Lap-level analysis: lap table, distance alignment, delta-time, session summary."""
from __future__ import annotations

import numpy as np
import pandas as pd


def _dt(df: pd.DataFrame) -> float:
    return 1.0 / df.attrs.get("hz", 100)


def speed_ms(df: pd.DataFrame) -> np.ndarray:
    """Vehicle speed from the (undriven) front wheels, m/s."""
    return (df["ws_fl"].to_numpy() + df["ws_fr"].to_numpy()) / 2 / 3.6


def lap_table(df: pd.DataFrame) -> pd.DataFrame:
    """One row per lap. `complete` is False for lap 0 (out-lap, before the first beacon) and for the
    lap the log ends in, because neither was timed from beacon to beacon."""
    dt = _dt(df)
    last = df["lap"].dropna().iloc[-1]
    rows = []
    for lap, g in df.groupby("lap"):
        n = len(g)
        rows.append({
            "lap": int(lap),
            "complete": bool(lap > 0 and lap != last),
            "time_s": n * dt,
            "v_max_kph": g[["ws_fl", "ws_fr"]].mean(axis=1).max(),
            "v_avg_kph": g[["ws_fl", "ws_fr"]].mean(axis=1).mean(),
            "rpm_max": g["rpm"].max(),
            "full_throttle_pct": 100 * (g["tps"] > 95).mean(),
            "braking_pct": 100 * (g["brake_f"] > 3).mean(),
            "ay_max_g": g["ay"].abs().max(),
            "brake_g_max": -g["ax"].min(),
            "shifts": int((g["gear"].diff().fillna(0) != 0).sum()),
            "ect_max": g["ect"].max(),
            "tire_max": g[["tt_fl", "tt_fr", "tt_rl", "tt_rr"]].max().max(),
        })
    out = pd.DataFrame(rows)
    out["delta_best_s"] = out["time_s"] - out.loc[out["complete"], "time_s"].min()
    out.loc[~out["complete"], "delta_best_s"] = np.nan
    return out


def best_lap(df: pd.DataFrame) -> int:
    t = lap_table(df)
    t = t[t["complete"]]
    if t.empty:
        raise ValueError("no complete lap in this log")
    return int(t.loc[t["time_s"].idxmin(), "lap"])


def lap_trace(df: pd.DataFrame, lap: int, length: float | None = None, n: int = 800) -> pd.DataFrame:
    """One lap resampled onto `n` evenly spaced distance points (distance normalised to `length`)."""
    g = df[df["lap"] == lap].reset_index(drop=True)
    dt = _dt(df)
    d = np.concatenate([[0.0], np.nancumsum(speed_ms(g)[:-1] * dt)])   # lost samples add no distance
    t = np.arange(len(g)) * dt
    if length is None:
        length = d[-1]
    d = d / d[-1] * length            # remove wheel-speed integration drift
    grid = np.linspace(0, length, n)
    out = {"dist": grid, "time": np.interp(grid, d, t)}
    for col in g.columns:
        if col in ("t", "lap"):
            continue
        out[col] = np.interp(grid, d, g[col].to_numpy(dtype=float))
    res = pd.DataFrame(out)
    res.attrs["lap_time"] = len(g) * dt
    return res


def delta_time(df: pd.DataFrame, lap: int, ref_lap: int, n: int = 800) -> pd.DataFrame:
    """Running time gap of `lap` vs `ref_lap` along the lap (positive = slower than reference)."""
    g_ref = df[df["lap"] == ref_lap]
    length = float(np.nansum(speed_ms(g_ref)) * _dt(df))
    a = lap_trace(df, lap, length, n)
    b = lap_trace(df, ref_lap, length, n)
    return pd.DataFrame({"dist": a["dist"], "delta_s": a["time"] - b["time"]})


def gear_usage(df: pd.DataFrame) -> pd.Series:
    return (df["gear"].value_counts(normalize=True).sort_index() * 100).rename("time_pct")


def session_summary(df: pd.DataFrame) -> dict:
    all_laps = lap_table(df)
    laps = all_laps[all_laps["complete"]]
    if laps.empty:
        raise ValueError("no complete lap in this log")
    return {
        "duration_s": len(df) * _dt(df),
        "laps": len(laps),
        "partial_laps": int((~all_laps["complete"]).sum()),
        "best_lap_s": float(laps["time_s"].min()),
        "best_lap": int(laps.loc[laps["time_s"].idxmin(), "lap"]),
        "avg_lap_s": float(laps["time_s"].mean()),
        "consistency_s": float(laps["time_s"].std(ddof=0)),
        "v_max_kph": float(laps["v_max_kph"].max()),
        "rpm_max": float(laps["rpm_max"].max()),
    }
