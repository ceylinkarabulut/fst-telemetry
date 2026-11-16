"""Point-mass vehicle model with an MT-07 style powertrain and a quasi-steady-state lap simulation.

All numbers are approximations meant to be replaced with your own measurements
(dyno curve, real gear/final-drive ratios, tyre data). They are chosen so the
generated telemetry looks like a plausible Formula Student car.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .track import Track

G = 9.80665


@dataclass
class VehicleConfig:
    # chassis
    mass: float = 285.0            # kg incl. driver
    wheelbase: float = 1.55        # m
    track_f: float = 1.20          # m
    track_r: float = 1.15          # m
    cog_height: float = 0.29       # m
    front_weight: float = 0.47     # static front weight fraction
    wheel_radius: float = 0.23     # m (loaded)
    mu_lat: float = 1.45
    mu_long: float = 1.35
    cda: float = 1.10              # drag area m^2
    cla: float = 0.0               # downforce area m^2 (0 = no wings)
    crr: float = 0.015
    air_density: float = 1.18
    # powertrain (approx. Yamaha MT-07 CP2, 689 cc)
    torque_curve_rpm: tuple = (2000, 3000, 4000, 5000, 6500, 7500, 8750, 9500, 10500)
    torque_curve_nm: tuple = (42, 50, 58, 62, 68, 66, 60, 54, 46)
    power_cap_kw: float = 46.0     # crude stand-in for the 20 mm intake restrictor
    rev_limit: float = 10500.0
    shift_up_rpm: float = 9800.0
    shift_down_rpm: float = 5200.0
    clutch_slip_rpm: float = 4200.0
    primary_ratio: float = 1.90
    gear_ratios: tuple = (2.571, 1.947, 1.619, 1.381, 1.190, 1.037)
    final_drive: float = 3.00
    driveline_eff: float = 0.92

    @property
    def total_ratios(self) -> np.ndarray:
        return np.array(self.gear_ratios) * self.primary_ratio * self.final_drive

    def torque(self, rpm):
        rpm = np.asarray(rpm, dtype=float)
        t = np.interp(rpm, self.torque_curve_rpm, self.torque_curve_nm)
        omega = np.maximum(rpm, 1.0) * 2 * np.pi / 60
        return np.minimum(t, self.power_cap_kw * 1000 / omega)

    def drag_force(self, v):
        return 0.5 * self.air_density * self.cda * np.asarray(v) ** 2 + self.crr * self.mass * G

    @property
    def rpm_per_ms(self) -> float:
        """Wheel rpm per m/s."""
        return 60.0 / (2 * np.pi * self.wheel_radius)

    def drive_force(self, v: float) -> tuple[float, int]:
        """Best available wheel force [N] and gear (1-based) at speed v [m/s]."""
        rpm = v * self.rpm_per_ms * self.total_ratios
        ok = rpm <= self.rev_limit
        t = self.torque(np.maximum(rpm, self.clutch_slip_rpm))
        f = np.where(ok, t * self.total_ratios * self.driveline_eff / self.wheel_radius, 0.0)
        g = int(np.argmax(f))
        return float(f[g]), g + 1


@dataclass
class LapProfile:
    v: np.ndarray       # speed at each track sample [m/s]
    lap_time: float


def lap_profile(track: Track, cfg: VehicleConfig, v_max: float = 40.0) -> LapProfile:
    """Forward/backward-pass lap simulation (3 laps tiled so the closed loop converges)."""
    n = len(track.s)
    ds = track.ds
    k = np.maximum(np.abs(track.k), 1e-4)
    denom = k - cfg.mu_lat * 0.5 * cfg.air_density * cfg.cla / cfg.mass
    v_lim = np.where(denom > 1e-6, np.sqrt(cfg.mu_lat * G / np.maximum(denom, 1e-6)), v_max)
    v_lim = np.minimum(v_lim, v_max)
    kk = np.tile(k, 3)
    vl = np.tile(v_lim, 3)
    m = cfg.mass

    def comb(v, kc):
        a_lat = v * v * kc
        return max(np.sqrt(max(0.0, 1.0 - (a_lat / (cfg.mu_lat * G)) ** 2)), 0.05)

    v = vl.copy()
    for i in range(len(v) - 1):                     # forward: acceleration limit
        f_drive, _ = cfg.drive_force(v[i])
        f_trac = cfg.mu_long * m * G * (1 - cfg.front_weight) / (1 - cfg.mu_long * cfg.cog_height / cfg.wheelbase)
        a = (min(f_drive, f_trac) * comb(v[i], kk[i]) - cfg.drag_force(v[i])) / m
        v[i + 1] = min(v[i + 1], np.sqrt(max(v[i] ** 2 + 2 * a * ds, 0.0)))
    for i in range(len(v) - 2, -1, -1):             # backward: braking limit
        d = (cfg.mu_long * m * G * comb(v[i + 1], kk[i + 1]) + cfg.drag_force(v[i + 1])) / m
        v[i] = min(v[i], np.sqrt(v[i + 1] ** 2 + 2 * d * ds))
    v = v[n:2 * n]
    v_mid = 0.5 * (v + np.roll(v, -1))
    return LapProfile(v=v, lap_time=float(np.sum(ds / v_mid)))
