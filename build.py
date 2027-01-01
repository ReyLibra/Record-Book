"""Build "Record Book.exe" (a single Windows executable) with PyInstaller.

    python build.py

The exe is written next to this file, so it uses the same record_book.db, image cache and
crash.log as running from source. Build files go in build/ (safe to delete).
Needs:  pip install pyinstaller
"""

import re
import sys
from pathlib import Path

from app_info import APP_NAME, VERSION

HERE = Path(__file__).resolve().parent
BUILD = HERE / "build"
ICON = BUILD / "record_book.ico"
VERSION_FILE = BUILD / "version_info.txt"
SPEC = BUILD / "record_book.spec"
NOT_NEEDED = ["tkinter", "setuptools", "pydoc_data"]  # Python modules other libraries only mention
# files of Qt the app has no use for: 3D and web-like pages, PDFs, the on-screen keyboard, its own translations, network
# encryption (downloads use Python's), and picture formats the game data doesn't come in (it's PNG and WebP)
UNUSED = (r"PySide6/(opengl32sw|Qt6(Quick|Qml|Pdf|OpenGL|Svg|VirtualKeyboard)\w*)\.dll|PySide6/translations/"
          r"|plugins/(tls|generic|networkinformation|iconengines|platforminputcontexts)/"
          r"|plugins/platforms/q(direct2d|offscreen|minimal)\.dll|plugins/imageformats/q(tiff|icns|pdf|svg|tga|wbmp)\.dll")


def make_icon():
    """The app's icon (app_icon.py) as a Windows .ico."""
    from PySide6.QtGui import QGuiApplication

    app = QGuiApplication.instance() or QGuiApplication(["build", "-platform", "offscreen"])
    from app_icon import EXE_COLOR, ico_file

    ICON.write_bytes(ico_file(EXE_COLOR))
    del app


def make_version_file():
    """Windows file properties (Details tab): name, version, description."""
    # Windows wants four numbers: the leading "1.2.0" of a version like "1.2.0(Unreleased)"
    numbers = re.match(r"[\d.]+", VERSION).group(0).strip(".").split(".")
    parts = [int(p) for p in numbers] + [0] * (4 - len(numbers))
    nums = ", ".join(str(p) for p in parts[:4])
    VERSION_FILE.write_text(
        f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=({nums}), prodvers=({nums}), mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('FileDescription', '{APP_NAME} - Genshin Impact character, build and DPS log'),
      StringStruct('FileVersion', '{VERSION}'),
      StringStruct('InternalName', '{APP_NAME}'),
      StringStruct('OriginalFilename', '{APP_NAME}.exe'),
      StringStruct('ProductName', '{APP_NAME}'),
      StringStruct('ProductVersion', '{VERSION}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""",
        encoding="utf-8",
    )


def make_spec():
    """What PyInstaller builds: the app without the parts of Qt it never uses. The exe unpacks itself every time it starts, so
    what isn't in it doesn't have to be unpacked either."""
    SPEC.write_text(
        f"""import re
unused = re.compile({UNUSED!r}, re.I)
a = Analysis([{str(HERE / "record_book.py")!r}], pathex=[{str(HERE)!r}], excludes={NOT_NEEDED!r})
keep = lambda files: [f for f in files if not unused.search(f[0].replace("\\\\", "/"))]
exe = EXE(PYZ(a.pure), a.scripts, keep(a.binaries), keep(a.datas), name={APP_NAME!r}, console=False, upx=False,
          icon={str(ICON)!r}, version={str(VERSION_FILE)!r})
""",
        encoding="utf-8",
    )


def refresh_icons():
    """Windows remembers the pictures of icons: without being told, the exe and shortcuts to it can keep the one from before."""
    import ctypes
    import subprocess

    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)  # SHCNE_ASSOCCHANGED
    subprocess.run(["ie4uinit.exe", "-show"], check=False)


def main():
    BUILD.mkdir(exist_ok=True)
    make_icon()
    make_version_file()
    make_spec()
    import PyInstaller.__main__

    PyInstaller.__main__.run([str(SPEC), "--distpath", str(HERE), "--workpath", str(BUILD / "work"), "--noconfirm", "--clean"])
    refresh_icons()
    exe = HERE / f"{APP_NAME}.exe"
    print(f"\nBuilt {exe} ({exe.stat().st_size / 1_048_576:.0f} MB), version {VERSION}")


if __name__ == "__main__":
    sys.exit(main())
