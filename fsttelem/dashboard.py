"""Dash apps: replay of a logged session (pit-wall view + lap analysis) and the live pit-wall view."""
from __future__ import annotations

import time

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from dash import ALL, Dash, Input, Output, State, ctx, dash_table, dcc, html, no_update
from plotly.subplots import make_subplots

from . import alerts as alert_mod
from . import analysis
from .sim import LAT0, LON0
from .signals import SignalDB

BG, CARD, TEXT, MUTED = "#0f1419", "#171d26", "#e6e9ef", "#8b95a5"
ACCENT, OK, WARN, CRIT = "#4cc9f0", "#3ddc84", "#ffb020", "#ff4d4f"
PALETTE = ["#4cc9f0", "#f72585", "#b8f2a1", "#ffd166", "#c77dff", "#ff9e6d"]
LEVEL_COLOR = {0: OK, 1: WARN, 2: CRIT, 3: MUTED}
ALERT_COLOR = {"WARN": WARN, "CRIT": CRIT, "STALE": MUTED}

CSS = f"""
body {{ margin:0; background:{BG}; color:{TEXT}; font-family: Inter, Segoe UI, system-ui, sans-serif; }}
.wrap {{ max-width:1500px; margin:0 auto; padding:16px 20px 40px; }}
h1 {{ font-size:20px; margin:0; letter-spacing:.3px; }}
.sub {{ color:{MUTED}; font-size:13px; margin-top:2px; }}
.row {{ display:grid; gap:12px; margin-top:12px; }}
.card {{ background:{CARD}; border-radius:10px; padding:12px 14px; }}
.card h3 {{ margin:0 0 6px; font-size:12px; font-weight:600; color:{MUTED}; text-transform:uppercase; letter-spacing:.8px; }}
.kpi {{ display:flex; flex-direction:column; }}
.kpi .v {{ font-size:34px; font-weight:700; line-height:1.1; font-variant-numeric:tabular-nums; }}
.kpi .u {{ font-size:12px; color:{MUTED}; }}
.pill {{ display:flex; justify-content:space-between; padding:5px 8px; border-radius:6px; background:#10151c; margin-bottom:5px; font-size:13px; }}
.pill b {{ font-variant-numeric:tabular-nums; }}
.btn {{ background:#222b38; color:{TEXT}; border:0; border-radius:6px; padding:7px 14px; cursor:pointer; font-size:13px; }}
.btn:hover {{ background:#2c3748; }}
.controls {{ display:flex; gap:10px; align-items:center; flex-wrap:wrap; margin-top:12px; }}
.Select-control, .Select-menu-outer, .VirtualizedSelectOption {{ background:#222b38 !important; color:{TEXT} !important; }}
.dash-dropdown {{ min-width:150px; }}
.tab {{ background:{CARD} !important; color:{MUTED} !important; border:0 !important; }}
.tab--selected {{ color:{TEXT} !important; border-bottom:2px solid {ACCENT} !important; }}
@media (max-width: 900px) {{ .row {{ grid-template-columns: 1fr !important; }} }}
"""

INDEX = (
    "<!DOCTYPE html><html><head>{%metas%}<title>{%title%}</title>{%favicon%}{%css%}"
    f"<style>{CSS}</style></head><body>{{%app_entry%}}<footer>{{%config%}}{{%scripts%}}{{%renderer%}}</footer></body></html>"
)


def _fig(height: int, **kw) -> go.Figure:
    fig = go.Figure()
    fig.update_layout(
        template="plotly_dark", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        height=height, margin=dict(l=40, r=12, t=8, b=32), font=dict(size=11),
        legend=dict(orientation="h", y=1.08, x=0), **kw,
    )
    return fig


def _local_xy(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    x = (df["lon"].to_numpy() - LON0) * 111_320.0 * np.cos(np.radians(LAT0))
    y = (df["lat"].to_numpy() - LAT0) * 111_320.0
    return x, y


def _fmt(x, spec: str = "{:.0f}") -> str:
    """Format a value, '--' when there is no data."""
    return "--" if pd.isna(x) else spec.format(x)


def _card(title: str, child, **style) -> html.Div:
    return html.Div(className="card", style=style, children=[html.H3(title), child])


def _panel_rows() -> list:
    """Cards of the pit-wall view, filled by _view()."""
    return [
        html.Div(className="row", style={"gridTemplateColumns": "repeat(5, 1fr)"}, children=[
            html.Div(id="kpis", style={"display": "contents"}),
        ]),
        html.Div(className="row", style={"gridTemplateColumns": "1.1fr 1fr 1fr"}, children=[
            _card("Track", dcc.Graph(id="g-map", config={"displayModeBar": False})),
            html.Div(children=[
                _card("Engine speed", dcc.Graph(id="g-rpm", config={"displayModeBar": False})),
                _card("Pedals", dcc.Graph(id="g-pedals", config={"displayModeBar": False}), marginTop="12px"),
            ]),
            html.Div(children=[
                _card("Engine health", html.Div(id="health")),
                _card("Active alerts", html.Div(id="alerts"), marginTop="12px"),
            ]),
        ]),
        html.Div(className="row", style={"gridTemplateColumns": "2fr 1fr"}, children=[
            _card("Last 10 seconds", dcc.Graph(id="g-scroll", config={"displayModeBar": False})),
            _card("Corners", html.Div(id="corners")),
        ]),
    ]


def _view(db: SignalDB, df: pd.DataFrame, pos: int, hz: int, outline: go.Scatter, lap, lap_t: float):
    """Everything on the live panel for row `pos` of df (needs speed_kph, x, y columns).
    Used by both the replay and the real live dashboard."""
    r = df.iloc[pos]

    def kpi(label, value, unit=""):
        return html.Div(className="card kpi", children=[
            html.H3(label), html.Div(value, className="v"), html.Div(unit, className="u")])

    kpis = [
        kpi("Speed", _fmt(r["speed_kph"]), "km/h"), kpi("Engine", _fmt(r["rpm"]), "rpm"),
        kpi("Gear", "N" if r["gear"] == 0 else _fmt(r["gear"]), "shifting" if r["shift_active"] == 1 else ""),
        kpi("Lap", _fmt(lap, "{}"), _fmt(lap_t, "{:.1f} s")), kpi("Steering", _fmt(r["steer"], "{:+.0f}"), "deg"),
    ]

    # track map
    trail = df.iloc[max(0, pos - 3 * hz):pos + 1:10]
    fig_map = _fig(300)
    fig_map.add_trace(outline)
    fig_map.add_trace(go.Scatter(x=trail["x"], y=trail["y"], mode="lines", line=dict(color=ACCENT, width=3), hoverinfo="skip"))
    fig_map.add_trace(go.Scatter(x=[r["x"]], y=[r["y"]], mode="markers", marker=dict(size=13, color="#f72585", line=dict(width=2, color="white"))))
    fig_map.update_layout(showlegend=False, margin=dict(l=4, r=4, t=4, b=4),
                          xaxis=dict(visible=False), yaxis=dict(visible=False, scaleanchor="x"))

    # rpm gauge
    fig_rpm = _fig(190)
    fig_rpm.add_trace(go.Indicator(
        mode="gauge+number", value=0.0 if pd.isna(r["rpm"]) else float(r["rpm"]), number=dict(suffix=" rpm", valueformat=",.0f", font=dict(size=26)),
        gauge=dict(axis=dict(range=[0, 12000], tickwidth=1), bar=dict(color=ACCENT), bgcolor="#10151c",
                   steps=[dict(range=[0, 9000], color="#1b2430"), dict(range=[9000, 10200], color="#4a3b12"),
                          dict(range=[10200, 12000], color="#4a1d1f")]),
        domain=dict(x=[0, 1], y=[0, 1])))
    fig_rpm.update_layout(margin=dict(l=20, r=20, t=18, b=4))

    # pedals
    fig_ped = _fig(120)
    fig_ped.add_trace(go.Bar(y=["Throttle"], x=[0 if pd.isna(r["apps"]) else r["apps"]], orientation="h", marker_color=OK, width=0.5))
    fig_ped.add_trace(go.Bar(y=["Brake"], x=[0 if pd.isna(r["brake_f"]) else min(r["brake_f"] / 60 * 100, 100)], orientation="h",
                             marker_color=CRIT, width=0.5, text=[_fmt(r["brake_f"], "{:.0f} bar")], textposition="inside"))
    fig_ped.update_layout(showlegend=False, xaxis=dict(range=[0, 100], title=None), margin=dict(l=60, r=12, t=4, b=22), bargap=0.3)

    # health + alerts
    snap = {k: float(r[k]) for k in db.signals if k in r.index}
    active = alert_mod.evaluate(db, snap)
    level_of = {a.signal: {"WARN": 1, "CRIT": 2, "STALE": 3}[a.level] for a in active}
    health_items = [("Coolant", "ect", "{:.0f} degC"), ("Oil temp", "oil_temp", "{:.0f} degC"),
                    ("Oil pressure", "oil_press", "{:.1f} bar"), ("Fuel pressure", "fuel_press", "{:.2f} bar"),
                    ("Battery", "batt_v", "{:.1f} V"), ("Lambda", "lam", "{:.2f}"), ("EGT", "egt", "{:.0f} degC"),
                    ("Intake air", "iat", "{:.0f} degC")]
    health = [html.Div(className="pill", children=[
        html.Span(label, style={"color": MUTED}),
        html.B(_fmt(r[key], fmt), style={"color": LEVEL_COLOR[level_of.get(key, 0)]})]) for label, key, fmt in health_items]
    # a lost message takes all its signals with it: one line per message, not per signal
    stale = {}
    for a in active:
        if a.level == "STALE":
            stale.setdefault(db.signals[a.signal].message, []).append(a.signal)
    shown = [str(a) for a in active if a.level != "STALE"]
    shown += [f"STALE {m if len(names) > 1 else names[0]}: no data" for m, names in stale.items()]
    alert_children = ([html.Div(t, className="pill", style={"color": MUTED if t.startswith("STALE") else
                                                             ALERT_COLOR[t.split()[0]]}) for t in shown]
                      or [html.Div("All systems nominal", className="pill", style={"color": OK})])

    # scrolling chart
    w = df.iloc[max(0, pos - 10 * hz):pos + 1:5]
    tt = w["t"] - r["t"]
    fig_sc = make_subplots(rows=3, cols=1, shared_xaxes=True, vertical_spacing=0.06)
    fig_sc.add_trace(go.Scatter(x=tt, y=w["speed_kph"], name="speed km/h", line=dict(color=ACCENT)), 1, 1)
    fig_sc.add_trace(go.Scatter(x=tt, y=w["tps"], name="throttle %", line=dict(color=OK)), 2, 1)
    fig_sc.add_trace(go.Scatter(x=tt, y=w["brake_f"], name="brake bar", line=dict(color=CRIT)), 2, 1)
    fig_sc.add_trace(go.Scatter(x=tt, y=w["rpm"], name="rpm", line=dict(color=WARN)), 3, 1)
    fig_sc.update_layout(template="plotly_dark", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", height=360,
                         margin=dict(l=44, r=12, t=8, b=28), font=dict(size=11), legend=dict(orientation="h", y=1.1, x=0))
    fig_sc.update_xaxes(range=[-10, 0])

    # corners
    def corner(name, ws, tire, susp):
        return html.Div(className="pill", style={"flexDirection": "column", "gap": "2px"}, children=[
            html.Span(name, style={"color": MUTED, "fontSize": 11}),
            html.B(_fmt(tire, "{:.0f} degC tire"), style={"color": LEVEL_COLOR[1 if tire > 110 else 0]}),
            html.Span(_fmt(susp, "{:.0f} mm travel")), html.Span(_fmt(ws, "{:.0f} km/h"))])

    corners = html.Div(style={"display": "grid", "gridTemplateColumns": "1fr 1fr", "gap": "8px"}, children=[
        corner("FRONT LEFT", r["ws_fl"], r["tt_fl"], r["susp_fl"]), corner("FRONT RIGHT", r["ws_fr"], r["tt_fr"], r["susp_fr"]),
        corner("REAR LEFT", r["ws_rl"], r["tt_rl"], r["susp_rl"]), corner("REAR RIGHT", r["ws_rr"], r["tt_rr"], r["susp_rr"]),
    ])
    return kpis, fig_map, fig_rpm, fig_ped, health, alert_children, fig_sc, corners


def build_app(df: pd.DataFrame, db: SignalDB) -> Dash:
    df = df.copy().reset_index(drop=True)
    hz = df.attrs.get("hz", 100)
    df["speed_kph"] = (df["ws_fl"] + df["ws_fr"]) / 2
    df["x"], df["y"] = _local_xy(df)
    laps = analysis.lap_table(df)
    timed = laps[laps["complete"]]
    best = analysis.best_lap(df)
    lap_start = {int(l): int(i) for l, i in df.reset_index().groupby("lap")["index"].first().items()}
    ref_len = float(np.nansum(analysis.speed_ms(df[df["lap"] == best])) / hz)
    events = alert_mod.scan(db, df)
    n = len(df)

    best_xy = df[df["lap"] == best].iloc[::10]
    outline = go.Scatter(x=best_xy["x"], y=best_xy["y"], mode="lines", line=dict(color="#3a4558", width=6),
                         hoverinfo="skip", showlegend=False)

    trace_cache: dict[int, pd.DataFrame] = {}

    def trace(lap: int) -> pd.DataFrame:
        if lap not in trace_cache:
            trace_cache[lap] = analysis.lap_trace(df, lap, ref_len)
        return trace_cache[lap]

    channels = {
        "speed_kph": "Speed [km/h]", "rpm": "Engine speed [rpm]", "tps": "Throttle [%]",
        "brake_f": "Front brake pressure [bar]", "gear": "Gear", "ay": "Lateral accel [g]",
        "ax": "Longitudinal accel [g]", "steer": "Steering angle [deg]", "susp_fl": "Damper FL [mm]",
        "tt_fl": "Tire temp FL [degC]", "ect": "Coolant temp [degC]", "lam": "Lambda", "egt": "EGT [degC]",
    }

    # ------------------------------------------------------------------ layout
    app = Dash(__name__, title="FST Telemetry")
    app.index_string = INDEX

    live = html.Div(id="panel-live", children=[
        html.Div(className="controls", children=[
            html.Button("Pause", id="playpause", className="btn"),
            html.Button("Restart", id="restart", className="btn"),
            dcc.Dropdown(id="speed", clearable=False, value=1, style={"width": 110, "color": "#111"},
                         options=[{"label": f"{x}x", "value": x} for x in (0.5, 1, 2, 5, 10)]),
            html.Span("Jump to:", className="sub"),
            *[html.Button(f"Lap {int(l)}", id={"type": "lap-btn", "index": int(l)}, className="btn")
              for l in laps["lap"]],
        ]),
        *_panel_rows(),
    ])

    # only complete laps can be aligned by distance / compared against the best lap
    laps_opts = [{"label": f"Lap {int(l)}  ({t:.2f} s)", "value": int(l)} for l, t in zip(timed["lap"], timed["time_s"])]
    analysis_panel = html.Div(id="panel-analysis", style={"display": "none"}, children=[
        html.Div(className="row", style={"gridTemplateColumns": "1fr"}, children=[
            _card("Laps", dash_table.DataTable(
                id="lap-table",
                columns=[
                    {"name": "Lap", "id": "lap"}, {"name": "Time [s]", "id": "time_s"}, {"name": "vs best", "id": "delta_best_s"},
                    {"name": "Vmax [km/h]", "id": "v_max_kph"}, {"name": "RPM max", "id": "rpm_max"},
                    {"name": "WOT [%]", "id": "full_throttle_pct"}, {"name": "Braking [%]", "id": "braking_pct"},
                    {"name": "Lat g max", "id": "ay_max_g"}, {"name": "Shifts", "id": "shifts"},
                    {"name": "ECT max", "id": "ect_max"}, {"name": "Tire max", "id": "tire_max"},
                ],
                data=laps.round(2).to_dict("records"),
                style_header={"backgroundColor": "#10151c", "color": MUTED, "border": "0", "fontSize": 12},
                style_cell={"backgroundColor": CARD, "color": TEXT, "border": "0", "textAlign": "right", "padding": "6px 10px"},
                style_data_conditional=[{"if": {"filter_query": f"{{lap}} = {best}"}, "color": "#b8f2a1", "fontWeight": 700}],
            )),
        ]),
        html.Div(className="controls", children=[
            dcc.Dropdown(id="an-laps", multi=True, options=laps_opts, value=sorted({best, int(timed['lap'].iloc[-1])}),
                         style={"width": 360, "color": "#111"}),
            dcc.Dropdown(id="an-chan", clearable=False, options=[{"label": v, "value": k} for k, v in channels.items()],
                         value="speed_kph", style={"width": 260, "color": "#111"}),
            html.Span(f"Reference for delta: best lap ({best})", className="sub"),
        ]),
        html.Div(className="row", style={"gridTemplateColumns": "2fr 1fr"}, children=[
            html.Div(children=[
                _card("Channel vs distance", dcc.Graph(id="an-overlay", config={"displayModeBar": False})),
                _card("Delta time vs best lap  (above 0 = slower)", dcc.Graph(id="an-delta", config={"displayModeBar": False}), marginTop="12px"),
            ]),
            html.Div(children=[
                _card("Speed map (first selected lap)", dcc.Graph(id="an-map", config={"displayModeBar": False})),
                _card("G-G diagram", dcc.Graph(id="an-gg", config={"displayModeBar": False}), marginTop="12px"),
            ]),
        ]),
        html.Div(className="row", style={"gridTemplateColumns": "1fr"}, children=[
            _card("Alert episodes", dash_table.DataTable(
                id="alert-table",
                columns=[{"name": c, "id": c} for c in ("signal", "level", "t_start", "t_end", "duration_s", "peak", "unit")],
                data=events.round(1).to_dict("records") if len(events) else [],
                style_header={"backgroundColor": "#10151c", "color": MUTED, "border": "0", "fontSize": 12},
                style_cell={"backgroundColor": CARD, "color": TEXT, "border": "0", "textAlign": "left", "padding": "6px 10px"},
                style_data_conditional=[{"if": {"filter_query": f'{{level}} = "{k}"'}, "color": c} for k, c in ALERT_COLOR.items()],
                page_size=8,
            ) if len(events) else html.Div("No alerts in this session.", className="sub")),
        ]),
    ])

    app.layout = html.Div(className="wrap", children=[
        html.H1("FST Telemetry"),
        html.Div(f"{n / hz:.0f} s session - {len(timed)} laps - best lap {timed['time_s'].min():.2f} s - "
                 f"{len(events)} alert episode(s)", className="sub"),
        dcc.Tabs(id="tabs", value="live", style={"marginTop": "12px"}, children=[
            dcc.Tab(label="Live replay", value="live", className="tab", selected_className="tab--selected"),
            dcc.Tab(label="Lap analysis", value="analysis", className="tab", selected_className="tab--selected"),
        ]),
        live, analysis_panel,
        dcc.Interval(id="tick", interval=100),
        dcc.Store(id="pos", data={"pos": 0, "seek_id": 0}),
        dcc.Store(id="seek", data=None),
    ])

    # ------------------------------------------------------------------ callbacks
    @app.callback(Output("panel-live", "style"), Output("panel-analysis", "style"), Input("tabs", "value"))
    def _tabs(tab):
        return ({}, {"display": "none"}) if tab == "live" else ({"display": "none"}, {})

    @app.callback(Output("tick", "disabled"), Output("playpause", "children"), Input("playpause", "n_clicks"))
    def _play(clicks):
        paused = bool(clicks) and clicks % 2 == 1
        return paused, "Play" if paused else "Pause"

    # Seeks go through their own store: if they wrote to `pos` directly, an in-flight tick
    # (which carries the old position) could arrive afterwards and overwrite the jump.
    @app.callback(
        Output("seek", "data"),
        Input("restart", "n_clicks"), Input({"type": "lap-btn", "index": ALL}, "n_clicks"),
        prevent_initial_call=True,
    )
    def _seek(_restart, _laps):
        who = ctx.triggered_id
        if who == "restart":
            target = 0
        elif isinstance(who, dict):
            target = lap_start[who["index"]]
        else:
            return no_update
        return {"pos": int(target), "id": time.time_ns()}

    @app.callback(
        Output("pos", "data"),
        Input("tick", "n_intervals"),
        State("pos", "data"), State("seek", "data"), State("speed", "value"),
    )
    def _advance(_n, state, seek, speed):
        if seek and seek["id"] != state["seek_id"]:
            return {"pos": seek["pos"], "seek_id": seek["id"]}
        step = max(1, round(0.1 * hz * (speed or 1)))
        return {"pos": int((state["pos"] + step) % n), "seek_id": state["seek_id"]}

    @app.callback(
        Output("kpis", "children"), Output("g-map", "figure"), Output("g-rpm", "figure"),
        Output("g-pedals", "figure"), Output("health", "children"), Output("alerts", "children"),
        Output("g-scroll", "figure"), Output("corners", "children"),
        Input("pos", "data"),
    )
    def _render(state):
        pos = int(min(max(state["pos"], 0), n - 1))
        r = df.iloc[pos]
        lap = None if pd.isna(r["lap"]) else int(r["lap"])
        lap_t = (pos - lap_start[lap]) / hz if lap in lap_start else float("nan")
        return _view(db, df, pos, hz, outline, lap, lap_t)

    @app.callback(
        Output("an-overlay", "figure"), Output("an-delta", "figure"), Output("an-map", "figure"), Output("an-gg", "figure"),
        Input("an-laps", "value"), Input("an-chan", "value"),
    )
    def _analysis(sel, chan):
        sel = sorted(sel or [best])
        f1, f2 = _fig(300), _fig(220)
        for i, lap in enumerate(sel):
            tr = trace(lap)
            c = PALETTE[i % len(PALETTE)]
            f1.add_trace(go.Scatter(x=tr["dist"], y=tr[chan], name=f"Lap {lap} ({tr.attrs['lap_time']:.2f}s)", line=dict(color=c, width=1.8)))
            if lap != best:
                d = analysis.delta_time(df, lap, best)
                f2.add_trace(go.Scatter(x=d["dist"], y=d["delta_s"], name=f"Lap {lap}", line=dict(color=c, width=1.8)))
        f1.update_layout(xaxis_title="distance [m]", yaxis_title=channels[chan])
        f2.add_hline(y=0, line_color=MUTED, line_dash="dot")
        f2.update_layout(xaxis_title="distance [m]", yaxis_title="delta [s]")

        first = trace(sel[0])
        fm = _fig(300)
        fm.add_trace(go.Scatter(x=first["x"], y=first["y"], mode="markers",
                                marker=dict(size=5, color=first["speed_kph"], colorscale="Turbo", showscale=True,
                                            colorbar=dict(title="km/h", thickness=10, len=0.8)), hoverinfo="skip"))
        fm.update_layout(showlegend=False, margin=dict(l=4, r=4, t=4, b=4), xaxis=dict(visible=False), yaxis=dict(visible=False, scaleanchor="x"))

        gl = df[df["lap"] == sel[0]].iloc[::3]
        fg = _fig(300)
        fg.add_trace(go.Scatter(x=gl["ay"], y=gl["ax"], mode="markers", marker=dict(size=4, color=gl["speed_kph"], colorscale="Turbo", opacity=0.7), hoverinfo="skip"))
        fg.update_layout(showlegend=False, xaxis_title="lateral [g]  (+ left)", yaxis_title="longitudinal [g]",
                         xaxis=dict(range=[-1.8, 1.8]), yaxis=dict(range=[-1.8, 1.8], scaleanchor="x"))
        return f1, f2, fm, fg

    return app


def build_live_app(buf, db: SignalDB, source) -> Dash:
    """Pit-wall view fed from a LiveBuffer (real bus, stdin or a log played in real time)."""
    app = Dash(__name__, title="FST Telemetry live")
    app.index_string = INDEX
    app.layout = html.Div(className="wrap", children=[
        html.H1("FST Telemetry - live"),
        html.Div(id="live-status", className="sub"),
        *_panel_rows(),
        dcc.Interval(id="tick", interval=200),
    ])

    @app.callback(
        Output("live-status", "children"),
        Output("kpis", "children"), Output("g-map", "figure"), Output("g-rpm", "figure"),
        Output("g-pedals", "figure"), Output("health", "children"), Output("alerts", "children"),
        Output("g-scroll", "figure"), Output("corners", "children"),
        Input("tick", "n_intervals"),
    )
    def _live(_n):
        lap, lap_t, last, best = buf.lap_info()
        quiet = buf.silent_for()
        status = [html.Span(f"{source.name_str} - {buf.rate():.0f} frames/s - last lap {_fmt(last, '{:.2f} s')}"
                            f" - best lap {_fmt(best, '{:.2f} s')}")]
        if source.error:
            status.append(html.B(f"  source error: {source.error}", style={"color": CRIT}))
        elif quiet > 1.0:
            status.append(html.B(f"  no frames for {_fmt(quiet, '{:.0f} s')}", style={"color": CRIT}))

        w = buf.window(45)
        if w is None or len(w) == 0:
            empty = _fig(120)
            return (status, [], empty, empty, empty, html.Div("Waiting for data...", className="sub"), [], empty, [])
        for col in db.signals:
            if col not in w:    # message never seen yet
                w[col] = float("nan")
        w["speed_kph"] = (w["ws_fl"] + w["ws_fr"]) / 2
        w["x"], w["y"] = _local_xy(w)
        hz = w.attrs.get("hz", 100)
        path = w.iloc[::10]
        outline = go.Scatter(x=path["x"], y=path["y"], mode="lines", line=dict(color="#3a4558", width=6),
                             hoverinfo="skip", showlegend=False)
        return (status, *_view(db, w, len(w) - 1, hz, outline, lap, lap_t))

    return app
