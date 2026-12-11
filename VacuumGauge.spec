# Build on the target operating system: pyinstaller --clean VacuumGauge.spec
import sys

from PyInstaller.utils.hooks import collect_all

webview_data, webview_binaries, webview_hidden = collect_all("webview")
hiddenimports = webview_hidden + ["serial", "serial.tools.list_ports"]

if sys.platform.startswith("linux"):
    try:
        import gi
        import gi._gi_cairo

        gi.require_version("Gtk", "3.0")
        try:
            gi.require_version("WebKit2", "4.1")
            webkit_version = "4.1"
            soup_version = "3.0"
        except ValueError:
            gi.require_version("WebKit2", "4.0")
            webkit_version = "4.0"
            soup_version = "2.4"
        gi.require_version("Soup", soup_version)
        from gi.repository import Gtk, WebKit2
    except (ImportError, OSError, ValueError) as error:
        raise SystemExit(
            "The Linux build requires GTK 3, PyGObject, and WebKitGTK in the "
            "build Python environment. See the Ubuntu instructions in README.md.\n"
            f"Backend import failed: {error}"
        ) from error

    from PyInstaller.utils.hooks.gi import GiModuleInfo

    for namespace, version in (("WebKit2", webkit_version), ("Soup", soup_version)):
        info = GiModuleInfo(namespace, version)
        if not info.available:
            raise SystemExit(f"Could not collect the {namespace} {version} typelib.")
        binaries, datas, imports = info.collect_typelib_data()
        webview_binaries += binaries
        webview_data += datas
        hiddenimports += imports
    hiddenimports += [
        "webview.platforms.gtk",
        "gi",
        "gi._gi_cairo",
        "gi.repository.Gtk",
        "gi.repository.WebKit2",
        "serial.serialposix",
        "serial.tools.list_ports_linux",
    ]

a = Analysis(
    ["desktop.py"],
    datas=[("assets", "assets")] + webview_data,
    binaries=webview_binaries,
    hiddenimports=hiddenimports,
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
