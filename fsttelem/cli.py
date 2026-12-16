"""Command line interface: python -m fsttelem <command>."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

from . import alerts, analysis, logfile
from .signals import SignalDB
from .sim import FAULTS, simulate, to_frames


def _fmt_laps(df: pd.DataFrame) -> str:
    t = analysis.lap_table(df)
    t["lap"] = [f"{l}" if c else f"{l}*" for l, c in zip(t["lap"], t["complete"])]
    show = t[["lap", "time_s", "delta_best_s", "v_max_kph", "rpm_max", "full_throttle_pct",
              "braking_pct", "ay_max_g", "shifts", "ect_max"]]
    return show.to_string(index=False, float_format=lambda x: f"{x:.2f}")


def cmd_simulate(args) -> int:
    db = SignalDB.load()
    df = simulate(laps=args.laps, seed=args.seed, fault=args.fault)
    ts, ids, words = to_frames(df, db)
    n = logfile.write_log(args.out, ts, ids, words)
    print(f"wrote {n:,} CAN frames ({df['t'].iloc[-1]:.0f} s, {args.laps} laps) -> {args.out}")
    if args.fault:
        print(f"fault injected: {args.fault}")
    return 0


def cmd_analyze(args) -> int:
    db = SignalDB.load()
    df = logfile.load(args.log, db)
    s = analysis.session_summary(df)
    print(f"session: {s['duration_s']:.0f} s, {s['laps']} laps, best lap {s['best_lap']} = "
          f"{s['best_lap_s']:.2f} s, consistency (std) {s['consistency_s']:.2f} s\n")
    print(_fmt_laps(df))
    if s["partial_laps"]:
        print("* out-lap or unfinished lap, not used for best lap / consistency")
    print("\nGear usage (% of time):")
    print(analysis.gear_usage(df).round(1).to_string())
    ev = alerts.scan(db, df)
    print(f"\nAlerts: {len(ev)} episode(s)")
    if len(ev):
        print(ev.to_string(index=False, float_format=lambda x: f"{x:.1f}"))
    if args.csv:
        df.to_csv(args.csv, index=False)
        print(f"\ndecoded channels written to {args.csv}")
    return 0


def cmd_dashboard(args) -> int:
    from .dashboard import build_app

    db = SignalDB.load()
    df = logfile.load(args.log, db)
    app = build_app(df, db)
    print(f"dashboard on http://127.0.0.1:{args.port}")
    app.run(host="127.0.0.1", port=args.port, debug=False)
    return 0


def cmd_export_dbc(args) -> int:
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(SignalDB.load().to_dbc(), encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


def cmd_export_docs(args) -> int:
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(SignalDB.load().to_markdown(), encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="fsttelem", description="Formula Student telemetry toolkit")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("simulate", help="generate a CAN log from the vehicle simulator")
    s.add_argument("--laps", type=int, default=6)
    s.add_argument("--seed", type=int, default=7)
    s.add_argument("--fault", choices=FAULTS, help="inject a fault to demo the alert system")
    s.add_argument("--out", default="data/session.log")
    s.set_defaults(func=cmd_simulate)

    s = sub.add_parser("analyze", help="print lap table, gear usage and alerts for a log")
    s.add_argument("log")
    s.add_argument("--csv", help="also export decoded channels to CSV")
    s.set_defaults(func=cmd_analyze)

    s = sub.add_parser("dashboard", help="open the live-replay / analysis dashboard")
    s.add_argument("log")
    s.add_argument("--port", type=int, default=8050)
    s.set_defaults(func=cmd_dashboard)

    s = sub.add_parser("export-dbc", help="export the signal database as a Vector DBC file")
    s.add_argument("--out", default="docs/fst.dbc")
    s.set_defaults(func=cmd_export_dbc)

    s = sub.add_parser("export-docs", help="export the signal reference as Markdown")
    s.add_argument("--out", default="docs/SIGNALS.md")
    s.set_defaults(func=cmd_export_docs)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
