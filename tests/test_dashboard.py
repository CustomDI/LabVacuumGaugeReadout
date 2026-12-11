import os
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


class DashboardRecordingTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.directory_patch = patch.object(dashboard, "RECORDINGS_DIR", Path(self.directory.name))
        self.directory_patch.start()

    def tearDown(self):
        if dashboard._recording is not None:
            dashboard._stop_recording()
        self.directory_patch.stop()
        self.directory.cleanup()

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
        with sqlite3.connect(path) as connection:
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
        with sqlite3.connect(paths[0]) as connection:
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
                result = dashboard.update_dashboard(1, 0, 0, "test")
        self.assertIn("Recording write error", result[2])
        self.assertIn("RECORDING ERROR", result[6])
        self.assertTrue(result[4])
        self.assertFalse(result[5])


if __name__ == "__main__":
    unittest.main()
