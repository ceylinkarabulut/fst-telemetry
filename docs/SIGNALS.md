# Signal reference

_Generated from `fsttelem/signals.yaml` - do not edit by hand (`python -m fsttelem export-docs`)._

CAN bitrate: **500 kbit/s** - estimated worst-case bus load: **21%** (keep below ~50% for real hardware).

## ENGINE1 (0x100) - 100 Hz - sent by ECU - timeout 30 ms

| Signal | Bits | Type | Scale | Offset | Unit | Range | Warn | Critical | Description |
|---|---|---|---|---|---|---|---|---|---|
| `rpm` | 0..15 | u16 | 1 | 0 | rpm | 0 .. 12000 | > 10200 | > 10800 | Engine speed |
| `tps` | 16..31 | u16 | 0.1 | 0 | % | 0 .. 100 |  |  | Throttle plate position |
| `map` | 32..47 | u16 | 0.1 | 0 | kPa | 0 .. 250 |  |  | Intake manifold absolute pressure |
| `ect` | 48..55 | u8 | 1 | -40 | degC | -40 .. 150 | > 100 | > 110 | Engine coolant temperature |
| `iat` | 56..63 | u8 | 1 | -40 | degC | -40 .. 150 | > 60 | > 75 | Intake air temperature |

## ENGINE2 (0x101) - 50 Hz - sent by ECU - timeout 60 ms

| Signal | Bits | Type | Scale | Offset | Unit | Range | Warn | Critical | Description |
|---|---|---|---|---|---|---|---|---|---|
| `oil_press` | 0..15 | u16 | 0.01 | 0 | bar | 0 .. 10 | < 1 | < 0.6 | Oil pressure (limits only when rpm > 500) |
| `oil_temp` | 16..31 | u16 | 0.1 | -40 | degC | -40 .. 200 | > 120 | > 135 | Oil temperature |
| `lam` | 32..47 | u16 | 0.001 | 0 | lambda | 0.6 .. 1.6 |  |  | Wideband lambda (1.0 = stoich) |
| `ign_adv` | 48..63 | s16 | 0.1 | 0 | deg | -20 .. 60 |  |  | Ignition advance BTDC |

## ENGINE3 (0x102) - 50 Hz - sent by ECU - timeout 60 ms

| Signal | Bits | Type | Scale | Offset | Unit | Range | Warn | Critical | Description |
|---|---|---|---|---|---|---|---|---|---|
| `fuel_press` | 0..15 | u16 | 0.01 | 0 | bar | 0 .. 10 | < 2.5 | < 2 | Fuel rail pressure (limits only when rpm > 500) |
| `inj_pw` | 16..31 | u16 | 0.01 | 0 | ms | 0 .. 20 |  |  | Injector pulse width |
| `batt_v` | 32..47 | u16 | 0.01 | 0 | V | 8 .. 16 | < 12 / > 15 | < 11 | Battery voltage |
| `egt` | 48..63 | u16 | 1 | 0 | degC | 0 .. 1200 | > 950 | > 1020 | Exhaust gas temperature |

## DRIVETRAIN (0x110) - 50 Hz - sent by ECU - timeout 60 ms

| Signal | Bits | Type | Scale | Offset | Unit | Range | Warn | Critical | Description |
|---|---|---|---|---|---|---|---|---|---|
| `gear` | 0..7 | u8 | 1 | 0 |  | 0 .. 6 |  |  | Gear (0 = neutral) |
| `clutch_pos` | 8..15 | u8 | 0.5 | 0 | % | 0 .. 100 |  |  | Clutch lever position (0 = engaged) |
| `shift_active` | 16..16 | u1 | 1 | 0 |  | 0 .. 1 |  |  | Gearshift / ignition cut in progress |

## WHEELSPEED (0x111) - 100 Hz - sent by SENSORS - timeout 30 ms

| Signal | Bits | Type | Scale | Offset | Unit | Range | Warn | Critical | Description |
|---|---|---|---|---|---|---|---|---|---|
| `ws_fl` | 0..15 | u16 | 0.01 | 0 | kph | 0 .. 300 |  |  | Wheel speed front left |
| `ws_fr` | 16..31 | u16 | 0.01 | 0 | kph | 0 .. 300 |  |  | Wheel speed front right |
| `ws_rl` | 32..47 | u16 | 0.01 | 0 | kph | 0 .. 300 |  |  | Wheel speed rear left |
| `ws_rr` | 48..63 | u16 | 0.01 | 0 | kph | 0 .. 300 |  |  | Wheel speed rear right |

## CHASSIS1 (0x120) - 100 Hz - sent by SENSORS - timeout 30 ms

| Signal | Bits | Type | Scale | Offset | Unit | Range | Warn | Critical | Description |
|---|---|---|---|---|---|---|---|---|---|
| `steer` | 0..15 | s16 | 0.1 | 0 | deg | -270 .. 270 |  |  | Steering wheel angle (+ = left) |
| `brake_f` | 16..31 | u16 | 0.1 | 0 | bar | 0 .. 200 |  | > 160 | Front brake line pressure |
| `brake_r` | 32..47 | u16 | 0.1 | 0 | bar | 0 .. 200 |  | > 160 | Rear brake line pressure |
| `apps` | 48..63 | u16 | 0.1 | 0 | % | 0 .. 100 |  |  | Accelerator pedal position |

## SUSPENSION (0x121) - 100 Hz - sent by SENSORS - timeout 30 ms

| Signal | Bits | Type | Scale | Offset | Unit | Range | Warn | Critical | Description |
|---|---|---|---|---|---|---|---|---|---|
| `susp_fl` | 0..15 | u16 | 0.01 | 0 | mm | 0 .. 80 |  |  | Damper travel front left |
| `susp_fr` | 16..31 | u16 | 0.01 | 0 | mm | 0 .. 80 |  |  | Damper travel front right |
| `susp_rl` | 32..47 | u16 | 0.01 | 0 | mm | 0 .. 80 |  |  | Damper travel rear left |
| `susp_rr` | 48..63 | u16 | 0.01 | 0 | mm | 0 .. 80 |  |  | Damper travel rear right |

## IMU (0x122) - 100 Hz - sent by SENSORS - timeout 30 ms

| Signal | Bits | Type | Scale | Offset | Unit | Range | Warn | Critical | Description |
|---|---|---|---|---|---|---|---|---|---|
| `ax` | 0..15 | s16 | 0.001 | 0 | g | -4 .. 4 |  |  | Longitudinal acceleration (+ = forward) |
| `ay` | 16..31 | s16 | 0.001 | 0 | g | -4 .. 4 |  |  | Lateral acceleration (+ = left turn) |
| `az` | 32..47 | s16 | 0.001 | 0 | g | -4 .. 4 |  |  | Vertical acceleration |
| `yaw_rate` | 48..63 | s16 | 0.01 | 0 | deg/s | -200 .. 200 |  |  | Yaw rate (+ = CCW) |

## GPS_POS (0x123) - 10 Hz - sent by SENSORS - timeout 300 ms

| Signal | Bits | Type | Scale | Offset | Unit | Range | Warn | Critical | Description |
|---|---|---|---|---|---|---|---|---|---|
| `lat` | 0..31 | s32 | 1e-07 | 0 | deg | -90 .. 90 |  |  | Latitude |
| `lon` | 32..63 | s32 | 1e-07 | 0 | deg | -180 .. 180 |  |  | Longitude |

## GPS_MOTION (0x124) - 10 Hz - sent by SENSORS - timeout 300 ms

| Signal | Bits | Type | Scale | Offset | Unit | Range | Warn | Critical | Description |
|---|---|---|---|---|---|---|---|---|---|
| `gps_speed` | 0..15 | u16 | 0.01 | 0 | kph | 0 .. 300 |  |  | GPS ground speed |
| `gps_heading` | 16..31 | u16 | 0.01 | 0 | deg | 0 .. 360 |  |  | GPS heading (0 = north) |
| `gps_sats` | 32..39 | u8 | 1 | 0 |  | 0 .. 40 |  |  | Satellites in use |
| `gps_fix` | 40..47 | u8 | 1 | 0 |  | 0 .. 5 |  |  | Fix type (3 = 3D) |

## TIRE_TEMP (0x130) - 10 Hz - sent by SENSORS - timeout 300 ms

| Signal | Bits | Type | Scale | Offset | Unit | Range | Warn | Critical | Description |
|---|---|---|---|---|---|---|---|---|---|
| `tt_fl` | 0..15 | u16 | 0.1 | 0 | degC | 0 .. 200 | > 110 |  | Tire surface temp front left |
| `tt_fr` | 16..31 | u16 | 0.1 | 0 | degC | 0 .. 200 | > 110 |  | Tire surface temp front right |
| `tt_rl` | 32..47 | u16 | 0.1 | 0 | degC | 0 .. 200 | > 110 |  | Tire surface temp rear left |
| `tt_rr` | 48..63 | u16 | 0.1 | 0 | degC | 0 .. 200 | > 110 |  | Tire surface temp rear right |

## LAP (0x140) - 100 Hz - sent by SENSORS - timeout 30 ms

| Signal | Bits | Type | Scale | Offset | Unit | Range | Warn | Critical | Description |
|---|---|---|---|---|---|---|---|---|---|
| `lap` | 0..7 | u8 | 1 | 0 |  | 0 .. 255 |  |  | Lap counter (start/finish beacon) |
