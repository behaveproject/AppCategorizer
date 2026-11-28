# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""Build the desktop app and this system's installers into dist-desktop/.

    python -m pip install . pyinstaller
    python tools/build_desktop.py               # the app, then the installers
    python tools/build_desktop.py --app-only    # only the PyInstaller folder, in build/desktop/dist

What comes out, and the tool each step needs besides PyInstaller:

    Windows  AppCategorizer-<version>-windows-x64-setup.exe   Inno Setup 6 or 7 (ISCC)
             AppCategorizer-<version>-windows-x64.zip         (runs without installing)
             AppCategorizer-<version>-windows-x64.msix        the Windows SDK (makeappx, makepri);
                                                              in dist-store/, for the Microsoft Store
    macOS    AppCategorizer-<version>-macos-<arch>.dmg        hdiutil, part of macOS
    Linux    appcategorizer_<version>-1_<arch>.deb            nfpm
             appcategorizer-<version>-1.<arch>.rpm            nfpm
             AppCategorizer-<version>-<arch>.AppImage         appimagetool

A program can't be built for another system, so .github/workflows/desktop.yml
runs this on each of them.
"""

import argparse
import ast
import glob
import importlib.metadata
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / "packaging"
BUILD = ROOT / "build" / "desktop"
OUT = ROOT / "dist-desktop"
STORE = ROOT / "dist-store"  # packages for app stores, which sign them: not for downloading as they are
NAME = "AppCategorizer"
APP_ID = "io.github.behaveproject.AppCategorizer"


def source_version() -> str:
    """``__version__`` from the source, read without importing it."""
    path = ROOT / "src" / "appcategorizer" / "_version.py"
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__version__" for t in node.targets):
            return ast.literal_eval(node.value)
    raise SystemExit(f"no __version__ in {path}")


def run(*command, **options) -> None:
    print("+", " ".join(str(part) for part in command), flush=True)
    subprocess.run([str(part) for part in command], check=True, **options)


def need(tool: str, hint: str) -> str:
    found = shutil.which(tool)
    if not found:
        raise SystemExit(f"{tool} is needed for this step but was not found. {hint}")
    return found


def build_app(version: str) -> Path:
    """The PyInstaller folder (and on macOS the .app), from the installed package."""
    try:
        installed = importlib.metadata.version("appcategorizer")
    except importlib.metadata.PackageNotFoundError:
        installed = None
    if installed != version:
        raise SystemExit(f"PyInstaller bundles the installed appcategorizer ({installed or 'not installed'}), "
                         f"but the source is {version}. Install it first: python -m pip install \"{ROOT}\"")
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN",
        "--distpath", BUILD / "dist", "--workpath", BUILD / "work", PACKAGING / "appcategorizer.spec")
    return BUILD / "dist" / NAME


def windows_sdk_tool(name: str) -> Path:
    """A tool of the Windows SDK (makeappx, makepri, signtool), from PATH or the newest SDK installed."""
    if found := shutil.which(name):
        return Path(found)
    kits = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Windows Kits" / "10" / "bin"
    tools = sorted(kits.glob(f"10.*/x64/{name}.exe"), key=lambda path: tuple(map(int, path.parts[-3].split("."))))
    if not tools:
        raise SystemExit(f"{name} is needed for the MSIX package. It comes with the Windows SDK: "
                         "https://developer.microsoft.com/windows/downloads/windows-sdk/")
    return tools[-1]


def msix_version(version: str) -> str:
    """x.y.z.0, as MSIX wants four numbers and the Store a last one of 0 (2.1.0b1 -> 2.1.0.0)."""
    numbers = [int(re.match(r"\d*", part).group() or 0) for part in version.split(".")[:3]]
    return ".".join(map(str, numbers + [0] * (4 - len(numbers))))


def msix(folder: Path, version: str) -> None:
    """The Microsoft Store package, unsigned: the Store signs what it publishes."""
    staging, resources = BUILD / "msix" / "package", BUILD / "msix" / "resources"
    shutil.rmtree(BUILD / "msix", ignore_errors=True)
    shutil.copytree(folder, staging)
    shutil.copytree(PACKAGING / "windows" / "Assets", staging / "Assets")
    manifest = (PACKAGING / "windows" / "AppxManifest.xml").read_text(encoding="utf-8")
    (staging / "AppxManifest.xml").write_text(manifest.replace("@VERSION@", msix_version(version)), encoding="utf-8")
    # resources.pri tells Windows which logo file suits each size and display scale.
    # It indexes a copy of the logos alone, not the whole app.
    shutil.copytree(PACKAGING / "windows" / "Assets", resources / "Assets")
    makepri, config = windows_sdk_tool("makepri"), BUILD / "msix" / "priconfig.xml"
    run(makepri, "createconfig", "/cf", config, "/dq", "en-US", "/o")
    # one resources.pri for everything: the split per scale or language is for bundles of packages
    config.write_text(re.sub(r"\s*<packaging>.*?</packaging>", "", config.read_text(encoding="utf-8"), flags=re.S),
                      encoding="utf-8")
    run(makepri, "new", "/pr", resources, "/cf", config, "/mn", staging / "AppxManifest.xml",
        "/of", staging / "resources.pri", "/o")
    STORE.mkdir(exist_ok=True)
    package = STORE / f"{NAME}-{version}-windows-x64.msix"
    run(windows_sdk_tool("makeappx"), "pack", "/d", staging, "/p", package, "/o")
    print(f"  {package.relative_to(ROOT)}  (for the Microsoft Store)")


def windows(folder: Path, version: str) -> None:
    portable = OUT / f"{NAME}-{version}-windows-x64"
    shutil.make_archive(str(portable), "zip", folder.parent, folder.name)
    print(f"  {portable.name}.zip")
    msix(folder, version)
    candidates = [shutil.which("iscc")] + glob.glob(os.path.expandvars(r"%ProgramFiles%\Inno Setup *\ISCC.exe")) \
        + glob.glob(os.path.expandvars(r"%ProgramFiles(x86)%\Inno Setup *\ISCC.exe")) \
        + glob.glob(os.path.expandvars(r"%LOCALAPPDATA%\Programs\Inno Setup *\ISCC.exe"))
    iscc = next((c for c in candidates if c), None)
    if not iscc:
        raise SystemExit(f"\nBuilt {portable.name}.zip in {OUT} and the Store package in {STORE},\n"
                         "but not the installer (-setup.exe): it needs Inno Setup 6 or 7, which was not found.\n"
                         "Install it (winget install JRSoftware.InnoSetup, or https://jrsoftware.org/isdl.php), "
                         "then run this again.")
    run(iscc, "/Q", f"/DAppVersion={version}", f"/DSourceDir={folder}", f"/DOutputDir={OUT}",
        PACKAGING / "windows" / "appcategorizer.iss")


def macos(version: str) -> None:
    arch = {"arm64": "arm64", "x86_64": "x64"}.get(platform.machine(), platform.machine())
    staging = BUILD / "dmg"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    run("ditto", BUILD / "dist" / f"{NAME}.app", staging / f"{NAME}.app")  # keeps the bundle's links and signature
    (staging / "Applications").symlink_to("/Applications")  # drag the app onto it to install
    run("hdiutil", "create", "-volname", NAME, "-srcfolder", staging, "-ov", "-format", "UDZO",
        OUT / f"{NAME}-{version}-macos-{arch}.dmg")


def linux(folder: Path, version: str) -> None:
    machine = platform.machine()
    arch = {"x86_64": "amd64", "aarch64": "arm64"}.get(machine, machine)
    nfpm = need("nfpm", "Get it from https://github.com/goreleaser/nfpm/releases.")
    env = {**os.environ, "VERSION": version, "ARCH": arch}
    for packager in ("deb", "rpm"):
        run(nfpm, "package", "--config", PACKAGING / "linux" / "nfpm.yaml", "--packager", packager,
            "--target", OUT, cwd=ROOT, env=env)

    appimagetool = need("appimagetool", "Get it from https://github.com/AppImage/appimagetool/releases.")
    appdir = BUILD / "AppDir"
    shutil.rmtree(appdir, ignore_errors=True)
    shutil.copytree(folder, appdir / "usr" / "lib" / "appcategorizer", symlinks=True)
    shutil.copy(PACKAGING / "linux" / "AppRun", appdir / "AppRun")
    (appdir / "AppRun").chmod(0o755)
    shutil.copy(PACKAGING / "linux" / f"{APP_ID}.desktop", appdir / f"{APP_ID}.desktop")
    shutil.copy(PACKAGING / "icons" / "appcategorizer.svg", appdir / f"{APP_ID}.svg")
    metainfo = appdir / "usr" / "share" / "metainfo"
    metainfo.mkdir(parents=True)
    shutil.copy(PACKAGING / "linux" / f"{APP_ID}.metainfo.xml", metainfo / f"{APP_ID}.appdata.xml")
    run(appimagetool, "--no-appstream", appdir, OUT / f"{NAME}-{version}-{machine}.AppImage",
        env={**os.environ, "ARCH": machine})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--app-only", action="store_true", help="build the PyInstaller folder, not the installers")
    args = parser.parse_args()

    version = source_version()
    folder = build_app(version)
    if args.app_only:
        print(f"Built {folder}")
        return 0
    OUT.mkdir(exist_ok=True)
    if sys.platform == "win32":
        windows(folder, version)
    elif sys.platform == "darwin":
        macos(version)
    else:
        linux(folder, version)
    print(f"Done: {OUT}")
    for path in sorted(OUT.iterdir()):
        print(f"  {path.name}  {path.stat().st_size / 2**20:.0f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
