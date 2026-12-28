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
| `logfile.py` | Reads/writes `candump -L` style logs `(timestamp) can0 100#AABB...` and decodes them onto a common 100 Hz grid. A signal whose message stops arriving goes NaN after the message timeout instead of holding its last value. Remote / CAN FD / broken lines are skipped with a warning. |
| `analysis.py` | Lap table, distance-aligned traces (wheel-speed drift removed), delta-time against any reference lap, gear usage, session summary. The out-lap and the lap the log ends in are marked incomplete and never count as best lap. |
| `alerts.py` | Debounced alert episodes over a session, plus single-snapshot evaluation for live use. Limits come straight from the signal database and can be gated (`when: rpm > 500`, so oil pressure does not alarm with the engine off). Lost data is reported as `STALE`. |
| `live.py` | Live mode: reads frames from a real bus (python-can: SocketCAN, PCAN, slcan, ...), from `candump -L` on stdin, or from a log played in real time. Keeps the last 60 s, times laps from the beacon and can record everything it sees to a log. |
| `dashboard.py` | Dash app: pit-wall live replay (track map, RPM gauge, pedals, engine health, alerts, tyre/suspension per corner, last 10 s) and a lap-analysis tab (lap table, channel overlay, delta-time, speed map, G-G diagram). The same pit-wall view runs on live data, with frames/s, last/best lap and a warning when the bus goes quiet. |
| `firmware/imu_node` | Reference ESP32 + MCP2515 + MPU6050 sketch that sends the `IMU` message (**untested on hardware**). |
| `tests/` | 35 pytest tests: codec roundtrips, saturation, overlap detection, DBC export (read back with cantools), simulator physics, log roundtrip, broken log lines, lost messages, partial laps, lap/delta maths, fault -> alert, live buffer, stdin and python-can sources. Run on every push by GitHub Actions. |

## Quick start

```bash
python -m venv .venv
.venv/Scripts/activate        # Windows  (Linux/macOS: source .venv/bin/activate)
pip install -e ".[dev,live]"     # live extra = python-can, only needed for a real bus

python -m fsttelem simulate --laps 6 --out data/session.log
python -m fsttelem analyze data/session.log
python -m fsttelem dashboard data/session.log        # http://127.0.0.1:8050

# demo the alert system
python -m fsttelem simulate --laps 6 --fault overheat --out data/fault.log
python -m fsttelem dashboard data/fault.log

# live view, no hardware needed: play a log back in real time
python -m fsttelem live data/fault.log --speed 2 --loop

python -m fsttelem export-dbc        # docs/fst.dbc
python -m fsttelem export-docs       # docs/SIGNALS.md
pytest
```

Example `analyze` output:

```
session: 284 s, 6 laps, best lap 2 = 46.19 s, consistency (std) 0.69 s

lap  time_s  delta_best_s  v_max_kph  rpm_max  full_throttle_pct  braking_pct  ay_max_g  shifts
  1   48.24          2.05     117.12     9787               9.25        28.71      1.50      29
  2   46.19          0.00     122.69     9785              22.36        29.08      1.54      29
  ...
 7*    2.97           NaN     119.28     9339              15.49        41.75      1.41       1
* out-lap or unfinished lap, not used for best lap / consistency
```

## Using it with the real car

Live, on the pit wall:

```bash
python -m fsttelem live --can can0 --record data/session.log            # SocketCAN
python -m fsttelem live --can PCAN_USBBUS1 --interface pcan --bitrate 500000
candump -L can0 | python -m fsttelem live -                             # no python-can needed
```

After the session, `python -m fsttelem dashboard data/session.log` opens the recorded log for lap
analysis. Signals are marked lost with the same per-message timeouts as offline, so a sensor that
drops out shows `--` and `STALE` while the car is still running.

If the real ECU's CAN output differs from the database (most aftermarket ECUs ship their own
DBC), edit `signals.yaml` to match - everything downstream follows.

## Design notes

- **One source of truth.** The simulator, decoder, alerts, DBC and docs all read `signals.yaml`;
  a signal cannot be added in one place and forgotten in another.
- **Quantisation is real.** The simulator encodes frames with the same scale/offset/bit widths a node
  would use, so decode errors in the analysis are the errors you will see on the car.
- **Lost data is visible.** Each message has a timeout (3 periods by default, `timeout_ms` to
  override). After it the decoded signal is NaN, the dashboard shows `--` and the alert engine
  reports `STALE`, so a dead sensor can not look like a healthy one.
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

- [x] Live mode: read frames from a SocketCAN/serial source instead of replaying a file
- [ ] Hysteresis for live alerts, so a value sitting on a limit does not flicker
- [ ] GPS start/finish line detection and sector times
- [ ] LoRa / 4G downlink node and packet-loss statistics
- [ ] Shift-quality and launch analysis from `shift_active`, `rpm` and `ax`
- [ ] Import real dyno curves for the simulator

## Where it started

[`legacy/stm32-demo`](legacy/stm32-demo) is the first version of this project: C course assignments
(sensor averaging, digit analysis, battery-cell monitoring) rewritten as STM32 Nucleo firmware with
ADC/UART I/O and a small Python live plotter. It is kept here with its full commit history.

## Türkçe özet

Formula Student aracı (Yamaha MT-07 motor) için telemetri altyapısı: tek bir sinyal veritabanından
(`signals.yaml`) CAN simülatörü, log formatı, tur analizi, alarm motoru ve canlı dashboard üretilir.
Araç henüz yokken tüm yazılım zinciri geliştirilip test edilebilir; gerçek donanım geldiğinde yalnızca
aynı CAN ID'lerini konuşması yeterlidir. Kurulum için yukarıdaki *Quick start* bölümüne bakın.

## License

MIT
