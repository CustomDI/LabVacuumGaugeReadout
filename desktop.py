"""Desktop entry point for the local vacuum dashboard."""

import argparse
import os
from pathlib import Path
import sys
from threading import Thread

import webview
from werkzeug.serving import make_server

import dashboard


def recordings_directory():
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "BPG400 Vacuum" / "recordings"


def main():
    parser = argparse.ArgumentParser(description="BPG400 desktop dashboard")
    parser.add_argument("--port", default=os.environ.get("BPG400_PORT", ""))
    parser.add_argument("--recordings-dir", type=Path, default=recordings_directory())
    args = parser.parse_args()
    dashboard.RECORDINGS_DIR = args.recordings_dir.expanduser()
    setattr(dashboard.port_input, "value", args.port)

    server = make_server("127.0.0.1", 0, dashboard.app.server, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.create_window(
            "BPG400 Vacuum",
            f"http://127.0.0.1:{server.server_port}",
            width=1280,
            height=850,
            min_size=(720, 550),
        )
        icon = "icon.icns" if sys.platform == "darwin" else "icon.png"
        webview.start(icon=str(Path(__file__).resolve().parent / "assets" / icon))
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
        dashboard._close_resources()


if __name__ == "__main__":
    main()
