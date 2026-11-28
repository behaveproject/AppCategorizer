# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

import ast
import importlib.util
import re
import runpy
import struct
import subprocess
import sys
import tomllib
from importlib import resources
from pathlib import Path

import pytest

import appcategorizer

ROOT = Path(__file__).resolve().parents[1]


def test_app_py_inline_dependencies_match_pyproject():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    block = re.search(r"# /// script\n(.*?)# ///", (ROOT / "app.py").read_text(encoding="utf-8"), re.S).group(1)
    inline = tomllib.loads("\n".join(line.removeprefix("# ").removeprefix("#") for line in block.splitlines()))
    assert sorted(inline["dependencies"]) == sorted(pyproject["project"]["dependencies"])
    assert inline["requires-python"] == pyproject["project"]["requires-python"]


def test_launcher_checks_the_same_dependencies():
    from appcategorizer.launcher import REQUIRED

    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    names = {re.split(r"[<>=!]", d)[0] for d in pyproject["project"]["dependencies"]}
    assert names == set(REQUIRED.values())


def test_readme_links_exist_and_become_absolute_for_pypi():
    spec = importlib.util.spec_from_file_location("pypi_readme", ROOT / "tools" / "pypi_readme.py")
    pypi_readme = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pypi_readme)

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    relative = [m.group(2) for m in pypi_readme.LINK.finditer(readme)]
    assert "screenshots/gui-main.png" in relative
    for path in relative:
        assert (ROOT / path).exists(), path

    published = pypi_readme.absolute_links(readme, "owner/repo", "v1.0.0")
    assert not pypi_readme.LINK.search(published)
    assert 'src="https://raw.githubusercontent.com/owner/repo/v1.0.0/screenshots/gui-main.png"' in published
    assert "](https://github.com/owner/repo/blob/v1.0.0/doc.md)" in published
    assert "](#llm-providers)" in published  # anchors stay as they are


def test_bundled_model_files_are_present():
    root = resources.files("appcategorizer") / "data" / "minilm"
    for name in ("model.safetensors", "tokenizer.json", "config.json", "LICENSE", "README.md"):
        assert (root / name).is_file(), name


def test_importing_the_library_stays_light():
    code = (
        "import sys, logging, appcategorizer\n"
        "heavy = [m for m in ('numpy', 'tokenizers', 'safetensors', 'tkinter', 'dotenv') if m in sys.modules]\n"
        "assert not heavy, heavy\n"
        "assert not logging.getLogger().handlers\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


def test_public_api():
    for name in ("Categorizer", "categorize", "categorize_many", "Category", "Result", "PROVIDERS", "SOURCES"):
        assert hasattr(appcategorizer, name)
    assert appcategorizer.__version__.count(".") == 2


def test_the_launcher_imports_no_third_party_package():
    """``python app.py`` must reach its missing-package hint before anything needs those packages."""
    code = (
        "import sys, appcategorizer.launcher\n"
        "loaded = [m for m in ('httpx', 'numpy', 'bs4', 'rich', 'dotenv', 'platformdirs', 'tkinter')"
        " if m in sys.modules]\n"
        "assert not loaded, loaded\n"
        "from appcategorizer import Categorizer\n"
        "assert Categorizer.__module__ == 'appcategorizer.api'\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


def test_app_py_explains_missing_packages():
    code = (
        "import runpy, sys\n"
        "sys.modules['httpx'] = None  # as if it were not installed\n"
        "sys.argv = ['app.py', 'GIMP']\n"
        f"runpy.run_path({str(ROOT / 'app.py')!r}, run_name='__main__')\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert proc.returncode == 1, proc.stderr
    assert "httpx" in proc.stdout and "pip install" in proc.stdout


def test_app_py_refuses_old_pythons(monkeypatch, capsys):
    ast.parse((ROOT / "app.py").read_text(encoding="utf-8"), feature_version=(3, 7))  # the oldest ast knows
    monkeypatch.setattr(sys, "version_info", (3, 10, 4, "final", 0))
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(ROOT / "app.py"), run_name="app_py_under_test")
    assert exit_info.value.code == 1
    assert "needs Python 3.11 or newer, but this is Python 3.10" in capsys.readouterr().out


def test_lazy_public_names():
    lazy = set(appcategorizer.__all__) - {"__version__"}
    assert set(appcategorizer._LAZY) == lazy
    namespace = {}
    exec("from appcategorizer import *", namespace)
    assert set(appcategorizer.__all__) <= set(namespace)
    assert set(appcategorizer.__all__) <= set(dir(appcategorizer))
    assert appcategorizer.Result is appcategorizer.results.Result
    with pytest.raises(AttributeError):
        appcategorizer.not_a_name  # noqa: B018


# -- desktop installers (packaging/, tools/make_icons.py, tools/build_desktop.py) --------------------------------

APP_ID = "io.github.behaveproject.AppCategorizer"


def _tool(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _png_size(data: bytes) -> tuple[int, int]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">2I", data[16:24])


def test_icon_files_match_the_window_mark():
    pytest.importorskip("tkinter")  # make_icons reads the mark from the window's theme
    make_icons = _tool("make_icons")
    icons = ROOT / "packaging" / "icons"
    assert (icons / "appcategorizer.svg").read_text(encoding="utf-8") == make_icons.svg(), \
        "the mark changed: run python tools/make_icons.py"

    ico = (icons / "appcategorizer.ico").read_bytes()
    reserved, kind, count = struct.unpack("<3H", ico[:6])
    sizes = []
    for i in range(count):
        width, _height, _colors, _zero, _planes, _bits, length, offset = struct.unpack("<4B2H2I", ico[6 + 16 * i:22 + 16 * i])
        assert _png_size(ico[offset:offset + length]) == (width or 256, width or 256)
        sizes.append(width or 256)
    assert (reserved, kind) == (0, 1) and sorted(sizes) == sorted(make_icons.ICO_SIZES)

    icns = (icons / "appcategorizer.icns").read_bytes()
    assert icns[:4] == b"icns" and struct.unpack(">I", icns[4:8])[0] == len(icns)
    position, kinds = 8, {}
    while position < len(icns):
        kind, length = icns[position:position + 4], struct.unpack(">I", icns[position + 4:position + 8])[0]
        kinds[kind] = _png_size(icns[position + 8:position + length])[0]
        position += length
    assert kinds == make_icons.ICNS_TYPES

    for size in make_icons.PNG_SIZES:
        assert _png_size((icons / f"appcategorizer-{size}.png").read_bytes()) == (size, size)
    assert {path.name for path in make_icons.MSIX_ASSETS.iterdir()} == set(make_icons.msix_assets())


def test_msix_manifest_matches_the_programs_and_logos():
    windows = ROOT / "packaging" / "windows"
    manifest = (windows / "AppxManifest.xml").read_text(encoding="utf-8")
    assert 'Version="@VERSION@"' in manifest  # build_desktop.py puts the version there
    spec = (ROOT / "packaging" / "appcategorizer.spec").read_text(encoding="utf-8")
    programs = re.findall(r'Executable="([^"]+)\.exe"', manifest)
    assert sorted(programs) == ["appcategorizer", "appcategorizer-gui"]
    for program in programs:
        assert f'"{program}"' in spec, program  # a program PyInstaller builds
    assets = {path.name for path in (windows / "Assets").iterdir()}
    for logo in set(re.findall(r"Assets\\(\w+)\.png", manifest)):
        assert {f"{logo}.scale-100.png", f"{logo}.scale-200.png"} <= assets, logo

    build_desktop = _tool("build_desktop")
    assert build_desktop.msix_version("2.0.0") == "2.0.0.0"
    assert build_desktop.msix_version("2.1.0b1") == "2.1.0.0"


def test_packaging_files_agree():
    linux = ROOT / "packaging" / "linux"
    desktop = (linux / f"{APP_ID}.desktop").read_text(encoding="utf-8")
    assert f"Icon={APP_ID}\n" in desktop and "Exec=appcategorizer-gui\n" in desktop
    # the window's class, so that Linux desktops match the window to this entry
    assert "StartupWMClass=AppCategorizer\n" in desktop
    assert 'tk.Tk(className="AppCategorizer")' in (ROOT / "src" / "appcategorizer" / "gui.py").read_text(encoding="utf-8")
    assert f"<id>{APP_ID}</id>" in (linux / f"{APP_ID}.metainfo.xml").read_text(encoding="utf-8")
    assert f'APP_ID = "{APP_ID}"' in (ROOT / "packaging" / "appcategorizer.spec").read_text(encoding="utf-8")
    assert _tool("build_desktop").APP_ID == APP_ID
    assert _tool("build_desktop").source_version() == appcategorizer.__version__

    nfpm = (linux / "nfpm.yaml").read_text(encoding="utf-8")
    sources = re.findall(r"^  - src: (\S+)", nfpm, re.M)
    assert "build/desktop/dist/AppCategorizer/" in sources  # where build_desktop.py has PyInstaller write
    for source in sources:
        if not source.startswith(("/", "build/")):
            assert (ROOT / source).is_file(), source
    for png in (ROOT / "packaging" / "icons").glob("appcategorizer-*.png"):  # every size goes in the icon theme
        assert f"packaging/icons/{png.name}" in sources
