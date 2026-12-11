import base64
import os
import csv
from contextlib import closing
from io import BytesIO, StringIO
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import dashboard
from openpyxl import load_workbook


class DashboardRecordingTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.directory_patch = patch.object(dashboard, "RECORDINGS_DIR", Path(self.directory.name))
        self.directory_patch.start()
        dashboard._live_history.clear()
        dashboard._last_recording_path = None

    def tearDown(self):
        if dashboard._recording is not None:
            dashboard._stop_recording()
        dashboard._live_history.clear()
        dashboard._last_recording_path = None
        self.directory_patch.stop()
        self.directory.cleanup()

    def update(self, trigger, chart_range="live", theme_clicks=0):
        with patch.object(dashboard, "ctx", SimpleNamespace(triggered_id=trigger)):
            return dashboard.update_dashboard(1, 0, 0, chart_range, theme_clicks, "test")

    def test_recording_is_committed_and_can_be_written_from_another_thread(self):
        dashboard._start_recording()
        path = dashboard._recording_path
        failures = []

        def write():
            try:
                dashboard._record_reading("2026-12-11T09:00:00-07:00", 0.001)
            except Exception as error:
                failures.append(error)

        thread = threading.Thread(target=write)
        thread.start()
        thread.join()
        self.assertEqual(failures, [])
        with closing(sqlite3.connect(path)) as connection:
            self.assertEqual(
                connection.execute("SELECT timestamp, pressure_torr FROM readings").fetchall(),
                [("2026-12-11T09:00:00-07:00", 0.001)],
            )
        self.assertEqual(dashboard._stop_recording(), path)

    def test_uncommitted_reading_is_rolled_back_after_abrupt_exit(self):
        program = """
import os
from pathlib import Path
import dashboard
dashboard.RECORDINGS_DIR = Path(os.environ["RECORDINGS_DIR"])
dashboard._start_recording()
dashboard._record_reading("committed", 0.001)
dashboard._recording.execute(
    "INSERT INTO readings VALUES (?, ?)", ("uncommitted", 0.002)
)
os._exit(0)
"""
        env = os.environ.copy()
        env["RECORDINGS_DIR"] = self.directory.name
        subprocess.run([sys.executable, "-c", program], env=env, check=True)
        paths = list(Path(self.directory.name).glob("*.sqlite3"))
        self.assertEqual(len(paths), 1)
        with closing(sqlite3.connect(paths[0])) as connection:
            self.assertEqual(
                connection.execute("SELECT timestamp, pressure_torr FROM readings").fetchall(),
                [("committed", 0.001)],
            )
            self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone(), ("ok",))

    def test_write_error_is_visible_and_recording_remains_active(self):
        dashboard._start_recording()
        dashboard._recording.execute("DROP TABLE readings")
        dashboard._recording.commit()
        reading = SimpleNamespace(pressure=0.001, unit="Torr", error="No error")
        gauge = SimpleNamespace(read_measurement=lambda timeout: reading)
        with patch.object(dashboard, "ctx", SimpleNamespace(triggered_id="poll-interval")):
            with patch.object(dashboard, "_connect_gauge", return_value=gauge):
                result = dashboard.update_dashboard(1, 0, 0, "live", 0, "test")
        self.assertIn("Recording write error", result[2])
        self.assertIn("RECORDING ERROR", result[6])
        self.assertTrue(result[4])
        self.assertFalse(result[5])

    def test_switching_views_preserves_live_history_and_all_recorded_points(self):
        dashboard._start_recording()
        rows = [(f"time-{i:04d}", i + 0.1) for i in range(610)]
        with dashboard._recording:
            dashboard._recording.executemany("INSERT INTO readings VALUES (?, ?)", rows)
        dashboard._live_history.extend(rows)

        result = self.update("chart-range", "all")
        self.assertEqual(list(result[7].data[0].x), [row[0] for row in rows])
        dashboard._stop_recording()
        result = self.update("chart-range", "all")
        self.assertEqual(list(result[7].data[0].y), [row[1] for row in rows])
        result = self.update("chart-range", "live", 1)
        self.assertEqual(list(result[7].data[0].x), [row[0] for row in rows[-600:]])
        self.assertEqual(result[7].data[0].line.color, "#426d00")

    def test_all_view_follows_recording_and_resets_for_new_recording(self):
        reading = SimpleNamespace(pressure=0.001, unit="Torr", error="No error")
        gauge = SimpleNamespace(read_measurement=lambda timeout: reading)
        with patch.object(dashboard, "_connect_gauge", return_value=gauge):
            result = self.update("record-button", "all")
            self.assertEqual(list(result[7].data[0].y), [0.001])
            self.assertIs(result[0], dashboard.no_update)
            result = self.update("poll-interval", "all")
            self.assertEqual(result[0][0]["y"], [[0.001]])
            self.assertEqual(len(result[0]), 2)
            result = self.update("stop-button", "all")
            self.assertIs(result[0], dashboard.no_update)
            result = self.update("record-button", "all")
            self.assertEqual(list(result[7].data[0].y), [0.001])
            self.assertEqual(len(dashboard._recorded_readings()), 1)

    def test_theme_change_does_not_read_gauge_and_patches_plot_colors(self):
        with patch.object(dashboard, "_connect_gauge") as connect:
            result = self.update("theme-toggle", "all", 1)
        connect.assert_not_called()
        self.assertEqual(result[7].to_plotly_json()["operations"][-1]["params"]["value"], "#426d00")
        self.assertEqual(dashboard.update_theme(1), ("app-shell theme-light", "DARK MODE"))
        self.assertEqual(dashboard.update_theme(2), ("app-shell", "LIGHT MODE"))

    def test_recording_read_failure_is_reported(self):
        dashboard._start_recording()
        dashboard._recording.execute("DROP TABLE readings")
        result = self.update("chart-range", "all")
        self.assertIn("Recording read error", result[2])
        self.assertEqual(result[3], "connection-status error")
        self.assertEqual(len(result[7].data[0].y), 0)
        self.assertIn("unavailable", result[8])

    def test_recording_browser_lists_and_plots_saved_and_active_files(self):
        dashboard._start_recording()
        dashboard._record_reading("2026-12-11T09:00:00-07:00", 0.001)
        first = dashboard._stop_recording()
        dashboard._start_recording()
        dashboard._record_reading("2026-12-11T09:01:00-07:00", 0.002)
        second = dashboard._recording_path
        self.assertEqual(
            {choice["value"] for choice in dashboard._recording_choices()},
            {first.name, second.name},
        )
        rows = dashboard._recording_rows()
        self.assertEqual({row["id"] for row in rows}, {first.name, second.name})
        figure, csv_disabled, excel_disabled, status = dashboard.show_recording([first.name], 0, 0)
        self.assertEqual(list(figure.data[0].y), [0.001])
        self.assertFalse(csv_disabled)
        self.assertFalse(excel_disabled)
        self.assertEqual(status, "1 samples")
        self.assertEqual(dashboard._read_recording(second.name)[0][1], 0.002)

    def test_recording_browser_rejects_missing_or_outside_files(self):
        for name in ("../outside.sqlite3", "missing.sqlite3"):
            with self.assertRaises(ValueError):
                dashboard._read_recording(name)
        figure, csv_disabled, excel_disabled, status = dashboard.show_recording(["missing.sqlite3"], 0, 0)
        self.assertEqual(len(figure.data[0].y), 0)
        self.assertTrue(csv_disabled and excel_disabled)
        self.assertIn("Recording read error", status)

    def test_csv_and_excel_export_actual_rows_and_defuse_formulas(self):
        rows = [("2026-12-11T09:00:00-07:00", 0.001), ("=1+1", 0.002)]
        csv_content = dashboard._export_recording(rows, "csv").decode("utf-8-sig")
        self.assertEqual(
            list(csv.reader(StringIO(csv_content))),
            [["timestamp", "pressure_torr"], [rows[0][0], "0.001"], ["'=1+1", "0.002"]],
        )
        workbook = load_workbook(BytesIO(dashboard._export_recording(rows, "xlsx")))
        sheet = workbook.active
        self.assertEqual(list(sheet.values), [("timestamp", "pressure_torr")] + rows)
        self.assertEqual(sheet["A3"].data_type, "s")

    def test_invalid_export_reports_error(self):
        with patch.object(dashboard, "ctx", SimpleNamespace(triggered_id="export-csv")):
            download, status = dashboard.export_recording(1, 0, ["../missing.sqlite3"])
        self.assertIs(download, dashboard.no_update)
        self.assertIn("Export failed", status)

    def test_selected_recording_is_exported(self):
        dashboard._start_recording()
        dashboard._record_reading("2026-12-11T09:00:00-07:00", 0.001)
        path = dashboard._stop_recording()
        for trigger, extension in (("export-csv", "csv"), ("export-xlsx", "xlsx")):
            with self.subTest(format=extension):
                with patch.object(dashboard, "ctx", SimpleNamespace(triggered_id=trigger)):
                    download, status = dashboard.export_recording(1, 1, [path.name])
                self.assertEqual(download["filename"], f"{path.stem}.{extension}")
                content = base64.b64decode(download["content"])
                if extension == "csv":
                    self.assertIn("2026-12-11T09:00:00-07:00,0.001", content.decode("utf-8-sig"))
                else:
                    self.assertEqual(load_workbook(BytesIO(content)).active["B2"].value, 0.001)
                self.assertEqual(status, "Export ready")

    def test_port_change_closes_previous_gauge(self):
        previous = SimpleNamespace(port="old", ser=SimpleNamespace(close=unittest.mock.Mock()))
        replacement = SimpleNamespace(port="new")
        with patch.object(dashboard, "_gauge", previous):
            with patch.object(dashboard, "VacuumGauge", return_value=replacement):
                self.assertIs(dashboard._connect_gauge("new"), replacement)
        previous.ser.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
