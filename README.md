# FST Telemetry

A telemetry toolkit for a Formula Student car with a Yamaha MT-07 (CP2, 689 cc) engine: one signal
database drives a CAN vehicle simulator, a candump-compatible logger format, lap analysis, an alert
engine and a live dashboard, so the whole software chain can be built and tested **before the car exists**.

![Live replay](docs/dashboard-live.jpg)

> Live replay of a simulated session with an injected coolant overheat: the alert engine flags
> `ect` as CRITICAL (> 110 degC) and `oil_temp` as WARN while the car is mid-corner.

![Lap analysis](docs/dashboard-analysis.jpg)

## Why

Real sensors, a real ECU and a real bus will arrive late. The data model, the log format, the analysis
and the dashboard should not have to wait. Everything here is generated from a single file,
[`fsttelem/signals.yaml`](fsttelem/signals.yaml): 12 CAN messages, 43 signals (engine, drivetrain,
chassis, suspension, tyres, IMU, GPS), about 21 % bus load at 500 kbit/s. When real hardware shows up
it only has to speak the same IDs.

## What is in the box

| Part | What it does |
|---|---|
| `signals.yaml` + `signals.py` | CAN signal database: bit layout, scale/offset, units, ranges, warn/critical limits. Vectorised encode/decode, overlap validation, **DBC export** (opens in SavvyCAN / CANalyzer) and Markdown docs. |
| `sim.py`, `vehicle.py`, `track.py` | Point-mass vehicle with an MT-07-style torque curve, 6-speed gearbox, intake-restrictor power cap, quasi-steady-state lap simulation on a 824 m autocross track. Emits every channel, with per-lap driver variation and optional fault injection (`overheat`, `oilpress`, `lowvolt`). |
| `logfile.py` | Reads/writes `candump -L` style logs `(timestamp) can0 100#AABB...` and decodes them onto a common 100 Hz grid. |
| `analysis.py` | Lap table, distance-aligned traces (wheel-speed drift removed), delta-time against any reference lap, gear usage, session summary. |
| `alerts.py` | Debounced alert episodes over a session, plus single-snapshot evaluation for live use. Limits come straight from the signal database. |
| `dashboard.py` | Dash app: pit-wall live replay (track map, RPM gauge, pedals, engine health, alerts, tyre/suspension per corner, last 10 s) and a lap-analysis tab (lap table, channel overlay, delta-time, speed map, G-G diagram). |
| `firmware/imu_node` | Reference ESP32 + MCP2515 + MPU6050 sketch that sends the `IMU` message (**untested on hardware**). |
| `tests/` | 19 pytest tests: codec roundtrips, saturation, overlap detection, DBC export, simulator physics, log roundtrip, lap/delta maths, fault -> alert. |

## Quick start

```bash
python -m venv .venv
.venv/Scripts/activate        # Windows  (Linux/macOS: source .venv/bin/activate)
pip install -e ".[dev]"

python -m fsttelem simulate --laps 6 --out data/session.log
python -m fsttelem analyze data/session.log
python -m fsttelem dashboard data/session.log        # http://127.0.0.1:8050

# demo the alert system
python -m fsttelem simulate --laps 6 --fault overheat --out data/fault.log
python -m fsttelem dashboard data/fault.log

python -m fsttelem export-dbc        # docs/fst.dbc
python -m fsttelem export-docs       # docs/SIGNALS.md
pytest
```

Example `analyze` output:

```
session: 281 s, 6 laps, best lap 2 = 46.20 s, consistency (std) 0.68 s

 lap  time_s  delta_best_s  v_max_kph  rpm_max  full_throttle_pct  braking_pct  ay_max_g  shifts
   1   48.23          2.03     117.09     9784               9.14        28.70      1.52      29
   2   46.20          0.00     122.75     9765              22.32        29.09      1.54      29
   ...
```

## Using it with the real car

1. Log the bus with SocketCAN: `candump -L can0 > data/session.log` (or python-can's `Logger`).
2. `python -m fsttelem dashboard data/session.log`.

If the real ECU's CAN output differs from the database (most aftermarket ECUs ship their own
DBC), edit `signals.yaml` to match - everything downstream follows.

## Design notes

- **One source of truth.** The simulator, decoder, alerts, DBC and docs all read `signals.yaml`;
  a signal cannot be added in one place and forgotten in another.
- **Quantisation is real.** The simulator encodes frames with the same scale/offset/bit widths a node
  would use, so decode errors in the analysis are the errors you will see on the car.
- **Seek without races.** The dashboard's playhead is advanced by a 10 Hz tick; seeks go through a
  separate store so an in-flight tick can never overwrite a jump to another lap.

## Limitations (honest list)

- Vehicle numbers (torque curve, gear ratios, restrictor power cap, mass, grip) are approximations
  meant to be replaced with dyno data and measured values. The simulator is for building and testing
  software, not for predicting lap times.
- The point-mass model has no tyre-load sensitivity, aero (CLA = 0 by default) or transient dynamics.
- The firmware is a reference sketch and has not been run on hardware.
- Lap detection relies on a `lap` beacon signal; with real data you need a start/finish trigger
  (optical beacon or GPS line crossing).

## Roadmap

- [ ] Live mode: read frames from a SocketCAN/serial source instead of replaying a file
- [ ] GPS start/finish line detection and sector times
- [ ] LoRa / 4G downlink node and packet-loss statistics
- [ ] Shift-quality and launch analysis from `shift_active`, `rpm` and `ax`
- [ ] Import real dyno curves for the simulator

## Türkçe özet

Formula Student aracı (Yamaha MT-07 motor) için telemetri altyapısı: tek bir sinyal veritabanından
(`signals.yaml`) CAN simülatörü, log formatı, tur analizi, alarm motoru ve canlı dashboard üretilir.
Araç henüz yokken tüm yazılım zinciri geliştirilip test edilebilir; gerçek donanım geldiğinde yalnızca
aynı CAN ID'lerini konuşması yeterlidir. Kurulum için yukarıdaki *Quick start* bölümüne bakın.

## License

MIT
