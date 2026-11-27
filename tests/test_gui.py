# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""The window: its helpers, and a few behaviours of the window itself when a display is available."""

import time

import pytest

tk = pytest.importorskip("tkinter")

from appcategorizer import gui  # noqa: E402
from appcategorizer.llm import PROVIDERS  # noqa: E402
from appcategorizer.results import Result  # noqa: E402


def test_split_names_accepts_commas_semicolons_and_lines():
    assert gui.split_names(" GIMP, Slack ;VS Code\nSteam\r\n\n, ") == ["GIMP", "Slack", "VS Code", "Steam"]
    assert gui.split_names("GIMP, GIMP") == ["GIMP"]
    assert gui.split_names("  ") == []


def test_settings_survive_a_bad_or_foreign_file(tmp_path, monkeypatch):
    monkeypatch.setattr(gui, "SETTINGS_PATH", tmp_path / "settings.json")
    assert gui.load_settings()["mode"] == "local"  # no file yet

    gui.SETTINGS_PATH.write_text("not json", encoding="utf-8")
    assert gui.load_settings()["mode"] == "local"

    gui.SETTINGS_PATH.write_text('["a list"]', encoding="utf-8")
    assert gui.load_settings()["provider"] == "openai"

    gui.save_settings({"mode": "llm", "provider": "nope", "dark": True, "model": "m"})
    settings = gui.load_settings()
    assert settings["mode"] == "llm" and settings["provider"] == "openai" and settings["model"] == "m"
    assert "dark" not in settings


def test_menus_cover_every_mode_and_provider():
    assert sorted(gui.MODES.values()) == sorted(gui.MODE_NAMES)
    assert sorted(gui.PROVIDER_NAMES.values()) == sorted(PROVIDERS)
    assert set(gui.SERVER_PROVIDERS) <= set(PROVIDERS)


def test_csv_cells_never_start_a_formula():
    assert gui.csv_cell("GIMP") == "GIMP"
    assert gui.csv_cell("Café") == "Café"
    for text in ('=HYPERLINK("x")', "+1", "-1", "@SUM(A1)", "\tGIMP", "\rGIMP"):
        assert gui.csv_cell(text) == "'" + text
    assert gui.csv_cell(0.5) == "0.5" and gui.csv_cell(True) == "True"


def test_only_web_addresses_are_opened():
    assert gui.web_url("https://flathub.org/apps/org.gimp.GIMP") == "https://flathub.org/apps/org.gimp.GIMP"
    assert gui.web_url(" http://example.org/x ") == "http://example.org/x"
    for url in (None, "", "file:///C:/Windows/System32/calc.exe", "javascript:alert(1)", "ms-settings:",
                r"C:\Windows\notepad.exe", "https://", " file://server/share"):
        assert gui.web_url(url) is None, url


def test_env_file_in_the_settings_folder_is_loaded_without_overriding(tmp_path, monkeypatch):
    pytest.importorskip("dotenv")
    monkeypatch.setattr(gui, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(gui, "load_dotenv_file", lambda: None)  # not the developer's own .env
    (tmp_path / ".env").write_text("APPCAT_TEST_NEW=from-file\nAPPCAT_TEST_SET=from-file\n", encoding="utf-8")
    monkeypatch.delenv("APPCAT_TEST_NEW", raising=False)
    monkeypatch.setenv("APPCAT_TEST_SET", "already")
    gui.load_env_files()
    assert gui.os.environ["APPCAT_TEST_NEW"] == "from-file"
    assert gui.os.environ["APPCAT_TEST_SET"] == "already"


# -- with a display ----------------------------------------------------------


@pytest.fixture
def root():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"no display: {exc}")
    root.withdraw()
    yield root
    for job in root.tk.splitlist(root.tk.call("after", "info")):
        root.after_cancel(job)
    root.destroy()


def pump(root, done, timeout=5.0):
    """Run the Tk event loop until ``done()`` is true."""
    deadline = time.monotonic() + timeout
    while not done():
        assert time.monotonic() < deadline, "timed out"
        root.update()
        time.sleep(0.01)


def stop(worker):
    worker.loop.call_soon_threadsafe(worker.loop.stop)


def test_worker_keeps_polling_after_a_callback_fails(root):
    errors, ran = [], []
    root.report_callback_exception = lambda exc, value, tb: errors.append(value)
    worker = gui.Worker(root)
    try:
        def broken():
            raise RuntimeError("boom")

        worker.call_soon(broken)
        worker.call_soon(lambda: ran.append(1))
        pump(root, lambda: ran)
        worker.call_soon(lambda: ran.append(2))  # needs a later round of the poll loop
        pump(root, lambda: len(ran) == 2)
        assert [str(e) for e in errors] == ["boom"]
    finally:
        stop(worker)


class FakeCategorizer:
    mode = "local"

    async def acategorize(self, name):
        return Result(name, "Media Creation", 0.9, "local")


def test_a_single_app_is_shown_even_after_picking_another_row(root, tmp_path, monkeypatch):
    monkeypatch.setattr(gui, "SETTINGS_PATH", tmp_path / "settings.json")
    app = gui.App(root)
    try:
        monkeypatch.setattr(app, "_get_categorizer", FakeCategorizer)

        def run(names):
            app.names_entry.delete(0, tk.END)
            app.names_entry.insert(0, names)
            app.start()
            pump(root, lambda: app.job is None)

        run("GIMP, Slack")
        gimp = next(row for row, (result, _) in app.results.items() if result.name == "GIMP")
        app.tree.selection_set(gimp)
        pump(root, lambda: app.shown is not None and app.shown.name == "GIMP")

        run("Firefox")
        assert app.shown is not None and app.shown.name == "Firefox"
        assert app.category_label.cget("text") == "Media Creation"
        assert app.results[app._selected()][0].name == "Firefox"
    finally:
        stop(app.worker)


def test_saved_csv_opens_safely_in_excel(root, tmp_path, monkeypatch):
    monkeypatch.setattr(gui, "SETTINGS_PATH", tmp_path / "settings.json")
    path = tmp_path / "out.csv"
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", lambda **_: str(path))
    app = gui.App(root)
    try:
        monkeypatch.setattr(app, "_get_categorizer", FakeCategorizer)
        app.names_entry.insert(0, "Café, =cmd|' /C calc'!A0")
        app.start()
        pump(root, lambda: app.job is None)
        app.save_csv()
        data = path.read_bytes()
        assert data.startswith(b"\xef\xbb\xbf")  # the BOM Excel needs for accents
        text = data.decode("utf-8-sig")
        lines = text.splitlines()
        assert any(line.startswith("Café,") for line in lines)
        assert any(line.startswith("'=cmd|' /C calc'!A0,") for line in lines)
    finally:
        stop(app.worker)


def test_window_errors_are_shown_in_the_window(root, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(gui, "SETTINGS_PATH", tmp_path / "settings.json")
    app = gui.App(root)
    try:
        def broken():
            raise ValueError("bad row")

        app.worker.call_soon(broken)
        pump(root, lambda: "bad row" in app.message.cget("text"))
        assert "ValueError" in capsys.readouterr().err
    finally:
        stop(app.worker)
