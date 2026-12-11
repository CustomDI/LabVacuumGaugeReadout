# BPG400 Vacuum Dashboard

A Plotly dashboard for live BPG400 pressure readings in Torr. Use Python
3.9 or newer.

```bash
python3 -m pip install -r requirements.txt
python3 dashboard.py --port /dev/cu.usbserial-A7022UKB
```

The port can also be supplied with `BPG400_PORT`. Open
<http://127.0.0.1:8050> in a browser; use `--host` or `--web-port` to change
the web server address. Use **LIGHT MODE** / **DARK MODE** to change the theme.
The **LIVE · 10 MIN** chart shows the most recent 600 samples (about ten
minutes at the one-second polling interval). **ALL RECORDING** shows all
samples from the current recording, or the most recently stopped recording;
it is empty until a recording has been started. Starting a new recording
replaces that view. These views are scoped to the running dashboard process;
previously saved recordings can be exported using the instructions below.

Select **RECORD** to create a timestamped SQLite database (`.sqlite3`) in
`recordings/`, then select **STOP** to finish recording. The `readings` table
contains local ISO 8601 timestamps in `timestamp` and pressure values in Torr
in `pressure_torr`. Each reading is committed separately with SQLite's full
sync setting, so committed readings survive a process crash; a reading being
written at the time of a crash may be lost. Keep the database and any adjacent
SQLite journal file together if recovering after an interruption.

If the gauge transmits faster than the dashboard polls, each poll displays and
records the newest complete available frame, discarding older queued frames;
this is sampled data, not a record of every frame. For spreadsheet use, export
a recording to CSV with:

```bash
sqlite3 -header -csv recordings/your-recording.sqlite3 \
  'SELECT timestamp, pressure_torr FROM readings ORDER BY rowid' > readings.csv
```
