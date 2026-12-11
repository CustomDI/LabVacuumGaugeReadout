"""Plotly dashboard for an INFICON BPG400 gauge.

Run with ``python dashboard.py --port /dev/your-serial-port``.
"""

import argparse
from collections import deque
from contextlib import closing
from datetime import datetime
import csv
from io import BytesIO, StringIO
import os
from pathlib import Path
import atexit
import sqlite3
from threading import Lock

from dash import Dash, Input, Output, Patch, State, ctx, dash_table, dcc, html, no_update
import plotly.graph_objects as go
import serial
from serial.tools import list_ports
from openpyxl import Workbook

from vacuumgauge import VacuumGauge


POLL_INTERVAL_MS = 1000
MAX_HISTORY = 600
RECORDINGS_DIR = Path("recordings")

app = Dash(__name__, title="BPG400 / Vacuum")
_gauge = None
_recording = None
_recording_path = None
_last_recording_path = None
_recording_message = "IDLE"
_callback_lock = Lock()
_live_history = deque(maxlen=MAX_HISTORY)


def _connect_gauge(port):
    global _gauge
    if not port or not port.strip():
        raise ValueError("Select or enter a serial port")
    port = port.strip()
    if _gauge is not None and _gauge.port != port:
        _gauge.ser.close()
        _gauge = None
    if _gauge is None:
        _gauge = VacuumGauge(port)
    return _gauge


def _start_recording():
    global _recording, _recording_path, _last_recording_path, _recording_message
    RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    path = RECORDINGS_DIR / f"bpg400_{timestamp}.sqlite3"
    connection = sqlite3.connect(path, check_same_thread=False)
    try:
        connection.execute("PRAGMA synchronous=FULL")
        with connection:
            connection.execute(
                "CREATE TABLE readings (timestamp TEXT NOT NULL, pressure_torr REAL NOT NULL)"
            )
    except sqlite3.Error:
        connection.close()
        raise
    _recording_path = path
    _last_recording_path = path
    _recording = connection
    _recording_message = f"RECORDING · {path.name}"


def _stop_recording():
    global _recording, _recording_path, _recording_message
    path = _recording_path
    if _recording is not None:
        _recording.close()
    _recording = None
    _recording_path = None
    if path is not None:
        _recording_message = f"SAVED · {path}"
    return path


def _record_reading(timestamp, pressure):
    if _recording is not None:
        with _recording:
            _recording.execute(
                "INSERT INTO readings (timestamp, pressure_torr) VALUES (?, ?)",
                (timestamp, pressure),
            )


def _close_resources():
    with _callback_lock:
        try:
            if _recording is not None:
                _recording.close()
        finally:
            if _gauge is not None:
                _gauge.ser.close()


atexit.register(_close_resources)


def _plot_colors(light):
    if light:
        return {"text": "#1a292a", "grid": "#d9e1df", "line": "#8fa19c", "trace": "#426d00"}
    return {"text": "#f0f2ed", "grid": "#252a2d", "line": "#41494d", "trace": "#d7ff3f"}


def _initial_figure(light=False, mode="live", readings=()):
    colors = _plot_colors(light)
    timestamps, pressures = zip(*readings) if readings else ([], [])
    figure = go.Figure()
    figure.add_trace(
        go.Scatter(
            x=timestamps,
            y=pressures,
            mode="lines",
            line={"color": colors["trace"], "width": 2},
            hovertemplate="%{x}<br>%{y:.6g} Torr<extra></extra>",
        )
    )
    figure.update_layout(
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"color": colors["text"]},
        margin={"l": 70, "r": 30, "t": 24, "b": 55},
        xaxis={
            "title": "TIME",
            "showgrid": True,
            "gridcolor": colors["grid"],
            "linecolor": colors["line"],
            "zeroline": False,
        },
        yaxis={
            "title": "PRESSURE / TORR",
            "type": "log",
            "showgrid": True,
            "gridcolor": colors["grid"],
            "linecolor": colors["line"],
            "zeroline": False,
            "exponentformat": "power",
        },
        showlegend=False,
        uirevision=f"bpg400-pressure-{mode}",
    )
    return figure


def _recorded_readings():
    if _recording is not None:
        return _recording.execute(
            "SELECT timestamp, pressure_torr FROM readings ORDER BY rowid"
        ).fetchall()
    if _last_recording_path is None:
        return []
    uri = _last_recording_path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        return connection.execute(
            "SELECT timestamp, pressure_torr FROM readings ORDER BY rowid"
        ).fetchall()


def _recording_choices():
    if not RECORDINGS_DIR.exists():
        return []
    return [
        {"label": path.name, "value": path.name}
        for path in sorted(RECORDINGS_DIR.glob("*.sqlite3"), reverse=True)
        if path.is_file() and not path.is_symlink()
    ]


def _recording_rows():
    rows = []
    for choice in _recording_choices():
        path = RECORDINGS_DIR / choice["value"]
        details = path.stat()
        rows.append({
            "id": path.name,
            "name": path.name,
            "modified": datetime.fromtimestamp(details.st_mtime).astimezone().strftime("%Y-%m-%d %H:%M:%S"),
            "size": round(details.st_size / 1024, 1),
        })
    return rows


def _read_recording(name):
    if not isinstance(name, str) or name not in {
        choice["value"] for choice in _recording_choices()
    }:
        raise ValueError("Select an available recording")
    path = RECORDINGS_DIR / name
    uri = path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        return connection.execute(
            "SELECT timestamp, pressure_torr FROM readings ORDER BY rowid"
        ).fetchall()


def _export_recording(readings, file_format):
    if file_format == "csv":
        stream = StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerow(("timestamp", "pressure_torr"))
        for timestamp, pressure in readings:
            if isinstance(timestamp, str) and timestamp.lstrip().startswith(("=", "+", "-", "@")):
                timestamp = "'" + timestamp
            writer.writerow((timestamp, pressure))
        return stream.getvalue().encode("utf-8-sig")
    if file_format == "xlsx":
        workbook = Workbook()
        sheet = workbook.create_sheet("Readings", 0)
        workbook.remove(workbook["Sheet"])
        sheet.append(("timestamp", "pressure_torr"))
        for timestamp, pressure in readings:
            sheet.append((timestamp, pressure))
            sheet.cell(row=sheet.max_row, column=1).data_type = "s"
        stream = BytesIO()
        workbook.save(stream)
        return stream.getvalue()
    raise ValueError("Unsupported export format")


def _theme_patch(light):
    colors = _plot_colors(light)
    patch = Patch()
    patch["layout"]["font"]["color"] = colors["text"]
    for axis in ("xaxis", "yaxis"):
        patch["layout"][axis]["gridcolor"] = colors["grid"]
        patch["layout"][axis]["linecolor"] = colors["line"]
    patch["data"][0]["line"]["color"] = colors["trace"]
    return patch


port_input = dcc.Input(
    id="port-name", type="text", value=os.environ.get("BPG400_PORT", ""),
    placeholder="Enter serial device path", debounce=True,
)

main_layout = html.Main(
    id="live-view",
    className="dashboard",
    children=[
        html.Header(
            className="topbar",
            children=[
                html.Div(
                    [
                        html.Div("INSTRUMENTATION / VACUUM", className="eyebrow"),
                        html.H1("BPG400", className="brand"),
                    ]
                ),
                html.Div(
                    [
                        html.Span(className="status-dot"),
                        html.Span("DASHBOARD ONLINE", className="live-label"),
                        html.Button("LIGHT MODE", id="theme-toggle", n_clicks=0),
                    ],
                    className="live-indicator",
                ),
            ],
        ),
        html.Section(
            className="readout-panel",
            children=[
                html.Div(
                    [
                        html.Div("CHAMBER PRESSURE", className="eyebrow"),
                        html.Div(
                            [
                                html.Span("--", id="pressure-value", className="pressure-value"),
                                html.Span("TORR", className="pressure-unit"),
                            ],
                            className="pressure-line",
                        ),
                        html.Div(
                            "Waiting for gauge data",
                            id="connection-status",
                            className="connection-status",
                        ),
                    ],
                    className="readout",
                ),
                html.Div(
                    [
                        html.Div("ACQUISITION", className="eyebrow"),
                        html.Div(
                            [
                                dcc.Dropdown(id="port-list", placeholder="Available serial ports"),
                                html.Button("REFRESH PORTS", id="refresh-ports", n_clicks=0),
                                port_input,
                            ],
                            className="port-controls",
                        ),
                        html.Div(
                            [
                                html.Button("RECORD", id="record-button", n_clicks=0),
                                html.Button(
                                    "STOP",
                                    id="stop-button",
                                    n_clicks=0,
                                    disabled=True,
                                ),
                            ],
                            className="button-row",
                        ),
                        html.Div("IDLE", id="recording-status", className="recording-status"),
                    ],
                    className="controls",
                ),
            ],
        ),
        html.Section(
            className="chart-panel",
            children=[
                html.Div(
                    [
                        html.Div("PRESSURE TRACE", className="eyebrow"),
                        html.Div(
                            [
                                html.Div(
                                    "Rolling history · last 10 minutes",
                                    id="chart-caption",
                                    className="chart-caption",
                                ),
                                dcc.RadioItems(
                                    id="chart-range",
                                    options=[
                                        {"label": "LIVE · 10 MIN", "value": "live"},
                                        {"label": "ALL RECORDING", "value": "all"},
                                    ],
                                    value="live",
                                    inline=True,
                                    className="chart-range",
                                ),
                            ],
                            className="chart-options",
                        ),
                    ],
                    className="chart-heading",
                ),
                dcc.Graph(
                    id="pressure-chart",
                    figure=_initial_figure(),
                    config={"displayModeBar": False, "responsive": True},
                    className="chart",
                ),
            ],
        ),
        html.Footer(
            [
                html.Span("INFICON / BPG400"),
                html.Span("RS232C · 9600 BAUD · 8-N-1"),
            ],
            className="footer",
        ),
        dcc.Interval(id="poll-interval", interval=POLL_INTERVAL_MS, n_intervals=0),
    ],
)

recordings_layout = html.Main(
    id="recordings-view",
    className="dashboard recordings-view",
    style={"display": "none"},
    children=[
        html.Header([
            html.Div([
                html.Div("INSTRUMENTATION / VACUUM", className="eyebrow"),
                html.H1("RECORDINGS", className="brand"),
            ]),
        ], className="topbar"),
        html.Section([
            html.Div("SAVED RECORDINGS", className="eyebrow"),
            html.Button("REFRESH", id="refresh-recordings", n_clicks=0),
            dash_table.DataTable(
                id="recordings-table",
                columns=[
                    {"name": "Recording", "id": "name"},
                    {"name": "Last modified", "id": "modified"},
                    {"name": "Size (KB)", "id": "size", "type": "numeric"},
                ],
                data=[],
                row_selectable="single",
                selected_row_ids=[],
                sort_action="native",
                page_size=10,
                style_table={"overflowX": "auto"},
                style_cell={"textAlign": "left", "padding": "10px", "whiteSpace": "normal"},
            ),
            html.Div(id="history-status", className="connection-status", role="status"),
            html.Div([
                html.Button("EXPORT CSV", id="export-csv", n_clicks=0),
                html.Button("EXPORT EXCEL", id="export-xlsx", n_clicks=0),
            ], className="button-row export-buttons"),
            html.Div(id="export-status", className="connection-status", role="status"),
            dcc.Download(id="recording-download"),
        ], className="history-panel"),
        html.Section([
            html.Div("RECORDED PRESSURE / TORR", className="eyebrow"),
            dcc.Graph(
                id="recording-chart", figure=_initial_figure(mode="recording"),
                config={"displayModeBar": False, "responsive": True}, className="chart",
            ),
        ], className="chart-panel"),
    ],
)

app.layout = html.Div(
    id="app-shell", className="app-shell",
    children=[
        html.Aside([
            html.Div("BPG400", className="sidebar-brand"),
            html.Nav([
                html.Button("LIVE DASHBOARD", id="nav-live", n_clicks=0, className="nav-active"),
                html.Button("RECORDINGS", id="nav-recordings", n_clicks=0),
            ], className="sidebar-nav"),
        ], className="sidebar"),
        html.Div([main_layout, recordings_layout], className="page-content"),
    ],
)


@app.callback(
    Output("port-list", "options"),
    Input("refresh-ports", "n_clicks"),
)
def refresh_ports(_clicks):
    return [
        {"label": f"{port.device} — {port.description}", "value": port.device}
        for port in list_ports.comports()
    ]


@app.callback(Output("port-name", "value"), Input("port-list", "value"), prevent_initial_call=True)
def select_port(port):
    return port if port else no_update


@app.callback(
    Output("recordings-view", "style"),
    Output("live-view", "style"),
    Output("nav-live", "className"),
    Output("nav-recordings", "className"),
    Input("nav-live", "n_clicks"),
    Input("nav-recordings", "n_clicks"),
)
def navigate(_live, _recordings):
    history = ctx.triggered_id == "nav-recordings"
    return (
        {} if history else {"display": "none"},
        {"display": "none"} if history else {},
        "" if history else "nav-active",
        "nav-active" if history else "",
    )


@app.callback(
    Output("recordings-table", "data"),
    Output("history-status", "children"),
    Input("nav-recordings", "n_clicks"),
    Input("refresh-recordings", "n_clicks"),
    Input("stop-button", "n_clicks"),
)
def refresh_recordings(_navigation, _refresh, _stop):
    try:
        rows = _recording_rows()
    except OSError as error:
        return [], f"Could not list recordings: {error}"
    return rows, f"{len(rows)} recording(s) · Refresh to update"


@app.callback(
    Output("recording-chart", "figure"),
    Output("export-csv", "disabled"),
    Output("export-xlsx", "disabled"),
    Output("export-status", "children"),
    Input("recordings-table", "selected_row_ids"),
    Input("refresh-recordings", "n_clicks"),
    Input("theme-toggle", "n_clicks"),
)
def show_recording(selected, _refresh, theme_clicks):
    light = bool(theme_clicks % 2)
    if not selected:
        return _initial_figure(light, "recording"), True, True, "Select a recording to plot or export."
    name = selected[0]
    try:
        with _callback_lock:
            readings = _read_recording(name)
    except (ValueError, OSError, sqlite3.Error) as error:
        return _initial_figure(light, "recording"), True, True, f"Recording read error: {error}"
    return _initial_figure(light, f"recording-{name}", readings), False, False, f"{len(readings)} samples"


@app.callback(
    Output("recording-download", "data"),
    Output("history-status", "children", allow_duplicate=True),
    Input("export-csv", "n_clicks"),
    Input("export-xlsx", "n_clicks"),
    State("recordings-table", "selected_row_ids"),
    prevent_initial_call=True,
)
def export_recording(_csv_clicks, _xlsx_clicks, selected):
    file_format = "csv" if ctx.triggered_id == "export-csv" else "xlsx"
    try:
        if not selected:
            raise ValueError("Select an available recording")
        name = selected[0]
        with _callback_lock:
            readings = _read_recording(name)
        content = _export_recording(readings, file_format)
    except (ValueError, OSError, sqlite3.Error) as error:
        return no_update, f"Export failed: {error}"
    return dcc.send_bytes(content, f"{Path(name).stem}.{file_format}"), "Export ready"


@app.callback(
    Output("app-shell", "className"),
    Output("theme-toggle", "children"),
    Input("theme-toggle", "n_clicks"),
)
def update_theme(n_clicks):
    return ("app-shell theme-light", "DARK MODE") if n_clicks % 2 else ("app-shell", "LIGHT MODE")


@app.callback(
    Output("pressure-chart", "extendData"),
    Output("pressure-value", "children"),
    Output("connection-status", "children"),
    Output("connection-status", "className"),
    Output("record-button", "disabled"),
    Output("stop-button", "disabled"),
    Output("recording-status", "children"),
    Output("pressure-chart", "figure"),
    Output("chart-caption", "children"),
    Input("poll-interval", "n_intervals"),
    Input("record-button", "n_clicks"),
    Input("stop-button", "n_clicks"),
    Input("chart-range", "value"),
    Input("theme-toggle", "n_clicks"),
    State("port-name", "value"),
)
def update_dashboard(_n_intervals, _record_clicks, _stop_clicks, chart_range, theme_clicks, port):
    with _callback_lock:
        return _update_dashboard(port, chart_range, bool(theme_clicks % 2))


def _update_dashboard(port, chart_range, light):
    global _recording_message
    trigger = ctx.triggered_id
    if trigger == "theme-toggle":
        return (no_update,) * 7 + (_theme_patch(light), no_update)
    if trigger == "chart-range":
        try:
            readings = list(_live_history) if chart_range == "live" else _recorded_readings()
        except (OSError, sqlite3.Error) as error:
            return (no_update, no_update, f"Recording read error: {error}",
                    "connection-status error", no_update, no_update, no_update,
                    _initial_figure(light, chart_range),
                    "Recording history unavailable · reselect ALL RECORDING to retry")
        caption = (
            "Rolling history · last 10 minutes" if chart_range == "live"
            else "Current or most recent recording"
        )
        return (no_update,) * 7 + (_initial_figure(light, chart_range, readings), caption)

    status = "Waiting for gauge data"
    status_class = "connection-status"
    value = "--"
    action_error = None
    chart_update = no_update
    figure_update = no_update
    caption_update = no_update
    recording_started = False

    if trigger == "record-button" and _recording is None:
        try:
            _start_recording()
            recording_started = True
        except (OSError, sqlite3.Error) as error:
            action_error = f"Recording could not start: {error}"
    elif trigger == "stop-button" and _recording is not None:
        try:
            _stop_recording()
        except (OSError, sqlite3.Error) as error:
            action_error = f"Recording could not be saved: {error}"

    reading = None
    try:
        reading = _connect_gauge(port).read_measurement(timeout=0.2)
    except TimeoutError:
        status = "Gauge connected · waiting for frame"
    except (serial.SerialException, OSError, ValueError) as error:
        status = f"Serial connection error: {error}"
        status_class = "connection-status error"

    if reading is not None:
        try:
            pressure = reading.pressure
            if pressure is not None and reading.unit != "Torr":
                pressure *= {"mbar": 100.0, "Pa": 1.0}[reading.unit]
                pressure /= 133.32236842105263
        except KeyError as error:
            status = f"Unsupported gauge unit: {error}"
            status_class = "connection-status error"
        else:
            if pressure is None:
                status = f"Pressure unavailable · unit {reading.unit}"
                status_class = "connection-status error"
            else:
                value = f"{pressure:.6g}"
                timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
                _live_history.append((timestamp, pressure))
                try:
                    _record_reading(timestamp, pressure)
                    if chart_range == "live" or _recording is not None:
                        chart_update = (
                            {"x": [[timestamp]], "y": [[pressure]]},
                            [0],
                        )
                        if chart_range == "live":
                            chart_update += (MAX_HISTORY,)
                except (OSError, sqlite3.Error) as error:
                    action_error = f"Recording write error: {error}"
                    _recording_message = f"RECORDING ERROR · {error}"
                    if chart_range == "live":
                        chart_update = ({"x": [[timestamp]], "y": [[pressure]]}, [0], MAX_HISTORY)
            status = reading.error if reading.error != "No error" else "Gauge online"
            if reading.error != "No error":
                status_class = "connection-status error"

    if recording_started and chart_range == "all":
        try:
            figure_update = _initial_figure(light, chart_range, _recorded_readings())
            chart_update = no_update
            caption_update = "Current or most recent recording"
        except (OSError, sqlite3.Error) as error:
            action_error = f"Recording read error: {error}"
            figure_update = _initial_figure(light, chart_range)
            chart_update = no_update
            caption_update = "Recording history unavailable · reselect ALL RECORDING to retry"

    if action_error is not None:
        status = action_error
        status_class = "connection-status error"

    is_recording = _recording is not None
    return (
        chart_update,
        value,
        status,
        status_class,
        is_recording,
        not is_recording,
        _recording_message,
        figure_update,
        caption_update,
    )


def main():
    parser = argparse.ArgumentParser(description="BPG400 live vacuum dashboard")
    parser.add_argument(
        "--port",
        default=os.environ.get("BPG400_PORT"),
        help="serial device path (or set BPG400_PORT)",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--web-port", type=int, default=8050)
    args = parser.parse_args()
    if not args.port:
        parser.error("provide --port or set BPG400_PORT")
    setattr(port_input, "value", args.port)
    app.run(host=args.host, port=args.web_port, debug=False)


if __name__ == "__main__":
    main()
