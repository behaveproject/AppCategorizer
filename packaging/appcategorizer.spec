# -*- mode: python -*-
# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

# PyInstaller spec of the desktop app: one folder, AppCategorizer/, whose two
# programs share the same Python, libraries and model in AppCategorizer/_internal:
#
#   appcategorizer-gui   the window (no console on Windows): what menus and icons open
#   appcategorizer       the terminal tool, the same as the command installed from PyPI
#
# On macOS the folder is then wrapped as AppCategorizer.app. It bundles the
# installed appcategorizer package, so install it first; tools/build_desktop.py
# checks that and runs this spec.

import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

from appcategorizer._version import AUTHOR, COPYRIGHT, __version__

HERE = Path(SPECPATH)  # noqa: F821 (set by PyInstaller)
ICONS = HERE / "icons"
NAME = "AppCategorizer"
APP_ID = "io.github.behaveproject.AppCategorizer"  # also in packaging/linux and the Inno Setup script

datas = collect_data_files("appcategorizer")  # the MiniLM model
# The licenses of what the bundle redistributes: each package's metadata folder
# holds its license files, and Python's covers the libraries built into it.
datas += copy_metadata("appcategorizer", recursive=True)
base, stdlib = Path(sys.base_prefix), f"python{sys.version_info.major}.{sys.version_info.minor}"
for python_license in [base / "LICENSE.txt", base / "lib" / stdlib / "LICENSE.txt",  # python.org, Windows and macOS
                       *base.glob("share/licenses/python3*/LICENSE")]:  # Linux distributions
    if python_license.is_file():
        datas.append((str(python_license), "licenses/Python"))
        break
hiddenimports = collect_submodules("appcategorizer")  # the package imports its public names lazily
# Unused, and linked on Linux to GPL-only libraries (readline, gdbm) that the bundle should not carry
excludes = ["readline", "_gdbm", "dbm.gnu", "pytest", "IPython"]


def windows_version(program: str, description: str):
    """The version resource Windows shows in the file's properties and the Task Manager."""
    from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable,
                                                     VarFileInfo, VarStruct, VSVersionInfo)

    numbers = [int(re.match(r"\d*", part).group() or 0) for part in __version__.split(".")]
    numbers = tuple((numbers + [0, 0, 0, 0])[:4])
    strings = {"CompanyName": AUTHOR, "FileDescription": description, "FileVersion": __version__,
               "InternalName": program, "LegalCopyright": COPYRIGHT, "OriginalFilename": f"{program}.exe",
               "ProductName": NAME, "ProductVersion": __version__}
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
        kids=[StringFileInfo([StringTable("040904B0", [StringStruct(k, v) for k, v in strings.items()])]),
              VarFileInfo([VarStruct("Translation", [0x0409, 1200])])],
    )


def program(script: str, name: str, description: str, console: bool):
    analysis = Analysis([str(HERE / script)], datas=datas, hiddenimports=hiddenimports, excludes=excludes)  # noqa: F821
    exe = EXE(  # noqa: F821
        PYZ(analysis.pure),  # noqa: F821
        analysis.scripts,
        exclude_binaries=True,
        name=name,
        console=console,
        icon=str(ICONS / "appcategorizer.ico") if sys.platform == "win32" else None,
        version=windows_version(name, description) if sys.platform == "win32" else None,
        upx=False,
    )
    return analysis, exe


gui, gui_exe = program("launch_gui.py", "appcategorizer-gui", NAME, console=False)
cli, cli_exe = program("launch_cli.py", "appcategorizer", f"{NAME} (terminal)", console=True)

# The window comes first: the macOS bundle starts the first program it is given
folder = COLLECT(gui_exe, gui.binaries, gui.datas, cli_exe, cli.binaries, cli.datas, name=NAME, upx=False)  # noqa: F821

if sys.platform == "darwin":
    BUNDLE(  # noqa: F821
        folder,
        name=f"{NAME}.app",
        icon=str(ICONS / "appcategorizer.icns"),
        bundle_identifier=APP_ID,
        version=__version__,
        info_plist={
            "CFBundleName": NAME,
            "CFBundleDisplayName": NAME,
            "CFBundleVersion": __version__,
            "NSHumanReadableCopyright": COPYRIGHT,
            "LSApplicationCategoryType": "public.app-category.utilities",
            # numpy's macOS wheels for Apple's Accelerate library need macOS 14; older systems get a clear message
            "LSMinimumSystemVersion": "14.0",
            "LSBackgroundOnly": False,  # the terminal program would otherwise make it a background app
            "NSHighResolutionCapable": True,
            "NSRequiresAquaSystemAppearance": True,  # the window is light: keep its title bar light too
        },
    )
