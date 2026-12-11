# Build on the target operating system: pyinstaller --clean VacuumGauge.spec
import sys

from PyInstaller.utils.hooks import collect_all

webview_data, webview_binaries, webview_hidden = collect_all("webview")

a = Analysis(
    ["desktop.py"],
    datas=[("assets", "assets")] + webview_data,
    binaries=webview_binaries,
    hiddenimports=webview_hidden,
)
pyz = PYZ(a.pure)

if sys.platform == "darwin":
    exe = EXE(
        pyz, a.scripts, [], exclude_binaries=True, name="BPG400 Vacuum",
        console=False, icon="assets/icon.icns",
    )
    coll = COLLECT(exe, a.binaries, a.datas, name="BPG400 Vacuum")
    app = BUNDLE(
        coll, name="BPG400 Vacuum.app", icon="assets/icon.icns",
        bundle_identifier="com.customdi.bpg400vacuum",
    )
else:
    exe = EXE(
        pyz, a.scripts, a.binaries, a.datas,
        name="bpg400-vacuum", console=False,
    )
