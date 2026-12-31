# PyInstaller spec for Faraday.exe (the app) and faraday-cli.exe (the command line), one folder for both.
# Build with packaging\build.ps1, which runs: pyinstaller packaging\faraday.spec

import os
import re

from PyInstaller.utils.hooks import copy_metadata

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
PKG = os.path.join(ROOT, "faraday")

datas = [
    (os.path.join(PKG, "qt", "resources", "icons", "lucide"), os.path.join("faraday", "qt", "resources", "icons", "lucide")),
    (os.path.join(PKG, "qt", "resources", "fonts"), os.path.join("faraday", "qt", "resources", "fonts")),
    (os.path.join(PKG, "generator", "eff_large_wordlist.txt"), os.path.join("faraday", "generator")),
    (os.path.join(PKG, "generator", "WORDLIST_ATTRIBUTION.md"), os.path.join("faraday", "generator")),
    (os.path.join(ROOT, "LICENSE.txt"), "."),
]

# Qt modules Faraday never uses; leaving them out keeps the build small.
excludes = [
    "tkinter", "faraday.gui", "pytest", "pytestqt",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick", "PySide6.QtWebChannel",
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets", "PySide6.Qt3DCore", "PySide6.Qt3DRender",
    "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtBluetooth", "PySide6.QtPositioning", "PySide6.QtSql",
    "PySide6.QtTest", "PySide6.QtDesigner", "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets",
]

def version_info(name, description):
    """What Windows shows under Properties, Details."""
    from PyInstaller.utils.win32 import versioninfo as v
    with open(os.path.join(PKG, "__init__.py"), encoding="utf-8") as fh:
        version = re.search(r'__version__ = "([^"]+)"', fh.read()).group(1)
    numbers = tuple(int(n) for n in version.split(".")) + (0,)
    texts = {"CompanyName": "Crisp Tech", "FileDescription": description, "FileVersion": version,
             "InternalName": name, "OriginalFilename": f"{name}.exe", "ProductName": "Faraday", "ProductVersion": version}
    return v.VSVersionInfo(
        ffi=v.FixedFileInfo(filevers=numbers, prodvers=numbers),
        kids=[v.StringFileInfo([v.StringTable("040904B0", [v.StringStruct(k, t) for k, t in texts.items()])]),
              v.VarFileInfo([v.VarStruct("Translation", [1033, 1200])])])


def program(script, name, description, console, **kwargs):
    a = Analysis([os.path.join(SPECPATH, script)], pathex=[ROOT], noarchive=False, **kwargs)
    exe = EXE(PYZ(a.pure), a.scripts, [], exclude_binaries=True, name=name, console=console,
              icon=os.path.join(SPECPATH, "faraday.ico"), version=version_info(name, description), upx=False)
    return exe, a.binaries, a.datas


# Both programs share one folder; files they have in common are stored once.
coll = COLLECT(
    *program("launch_faraday.py", "Faraday", "Faraday offline vault", console=False,
             datas=datas + copy_metadata("zxing-cpp"), hiddenimports=["PySide6.QtSvg", "PySide6.QtNetwork"],
             excludes=excludes),
    *program("launch_cli.py", "faraday-cli", "Faraday command line", console=True,
             datas=[], hiddenimports=[], excludes=excludes + ["PySide6", "zxingcpp"]),
    name="Faraday", upx=False)
