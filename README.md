# BPG400 Vacuum Dashboard

A desktop dashboard for live INFICON BPG400 pressure readings in Torr. Python
3.9 or newer is required to run from source or build the application.

## Run from source

```bash
python3 -m pip install -r requirements.txt
python3 desktop.py
```

Select an available serial port or enter its path in the live view. Use
**REFRESH PORTS** after connecting a device. You can also start the application
with `--port /dev/your-serial-port` or set `BPG400_PORT`.

The desktop application stores recordings in:

- macOS: `~/Library/Application Support/BPG400 Vacuum/recordings/`
- Linux: `$XDG_DATA_HOME/BPG400 Vacuum/recordings/`, or
  `~/.local/share/BPG400 Vacuum/recordings/` if `XDG_DATA_HOME` is unset.

Use `--recordings-dir /path/to/recordings` to choose another folder. To see
recordings made by an older source-based dashboard, copy the `.sqlite3` files
from its `recordings/` folder into the desktop recordings folder, or launch
with `--recordings-dir` pointing to the existing folder. Keep any adjacent
SQLite journal with its database if recovering after an interruption.

The original browser mode remains available:

```bash
python3 dashboard.py --port /dev/your-serial-port
```

Open <http://127.0.0.1:8050>; `--host` and `--web-port` change the server
address. Browser mode continues to use `recordings/` relative to the working
directory. Exposing the server to a network provides no authentication.

## Using the dashboard

Select **RECORD** to create a timestamped SQLite database, then **STOP** to
finish it. In **RECORDINGS**, select a row in the table to plot that database
or export it to CSV or Excel. The table shows each file's name, last
modification time, and size; click a column heading to sort. Refresh the table
after files change; use **REFRESH** again to update the plot of an active
recording. The save location for an export is chosen by the desktop window or
browser. CSV timestamps that could be interpreted as spreadsheet formulas are
prefixed with an apostrophe.

The live chart's **LIVE · 10 MIN** view shows the most recent 600 samples
(about ten minutes at one sample per second). **ALL RECORDING** shows the
current or most recently stopped recording in this session. Use **LIGHT
MODE** / **DARK MODE** to change the theme.

The `readings` table contains local ISO 8601 timestamps in `timestamp` and
pressure values in Torr in `pressure_torr`. Each reading is committed with
SQLite's full sync setting; committed readings survive a process crash, but a
reading being written at the time may be lost. If the gauge transmits faster
than the dashboard polls, each poll records only the newest complete frame.

## Build standalone applications

Build on the target operating system and CPU architecture:

```bash
python3 -m pip install -r requirements-build.txt
python3 -m PyInstaller --clean --noconfirm VacuumGauge.spec
```

On macOS this creates `dist/BPG400 Vacuum.app`. It is an unsigned application
bundle; distribution to other Macs may require Apple signing and notarization.
On Linux this creates the single executable `dist/bpg400-vacuum`. It bundles
Python dependencies but still needs a compatible desktop and system GUI
libraries. On Debian/Ubuntu, install GTK 3, PyGObject, and WebKitGTK (for
example `python3-gi`, `gir1.2-gtk-3.0`, and `gir1.2-webkit2-4.1`) on the build
machine; use a Python environment that can import the system `gi` package.
The target system also needs compatible GTK/WebKit libraries and serial-port
permissions. Build on a Linux distribution compatible with the target.

The desktop window serves the dashboard on a random loopback-only port while
open. Closing the window stops the server and closes the gauge and recording.
