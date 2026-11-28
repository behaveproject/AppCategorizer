# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""The window: its helpers, and a few behaviours of the window itself when a display is available."""

import gc
import json
import time

import pytest

tk = pytest.importorskip("tkinter")

from appcategorizer import gui  # noqa: E402
from appcategorizer.llm import PROVIDERS  # noqa: E402
from appcategorizer.categories import DEFAULT_CATEGORIES  # noqa: E402
from appcategorizer.results import Result  # noqa: E402
from appcategorizer.sources import SOURCES  # noqa: E402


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
    del root
    gc.collect()  # free the window's objects here: Tcl warns when another thread frees its interpreter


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
        # A click selects the row, then Tk calls the handler through <<TreeviewSelect>>. Call it
        # here: on macOS that event never reaches a list inside a withdrawn window
        app.tree.selection_set(gimp)
        app._on_select()
        assert app.shown is not None and app.shown.name == "GIMP"

        run("Firefox")
        assert app.shown is not None and app.shown.name == "Firefox"
        assert app.category_label.cget("text") == "Media Creation"
        assert app.confidence_label.cget("text") == "90%"
        assert app.meta_label.cget("text").startswith("0 sources · Local mode · ")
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


# -- the Settings window -------------------------------------------------------


def test_saved_options_are_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(gui, "SETTINGS_PATH", tmp_path / "settings.json")

    def loaded(**saved):
        gui.SETTINGS_PATH.write_text(json.dumps(saved), encoding="utf-8")
        return gui.load_settings()

    defaults = loaded()
    assert (defaults["categories"], defaults["sources"]) == (None, None)
    assert (defaults["cache_days"], defaults["timeout"], defaults["concurrency"]) == (30, 10, 4)

    assert loaded(categories=["Games", "Office"])["categories"] == {"Games": "Games", "Office": "Office"}
    assert loaded(categories={"Others": "x", "A": "a", "B": "b"})["categories"] == {"A": "a", "B": "b"}
    for bad in ({"A": "a"}, "Games", 3, dict(DEFAULT_CATEGORIES)):  # too few, not a list, the defaults
        assert loaded(categories=bad)["categories"] is None, bad

    assert loaded(sources=["steam", "nope", "flathub"])["sources"] == ["flathub", "steam"]
    for everything_or_bad in ([], list(SOURCES), "steam", ["nope"]):
        assert loaded(sources=everything_or_bad)["sources"] is None

    settings = loaded(cache_days=7, timeout=2.5, concurrency=3.0)
    assert (settings["cache_days"], settings["timeout"], settings["concurrency"]) == (7, 2.5, 3)
    assert isinstance(settings["concurrency"], int)
    for bad in (0, -1, 100000, True, "7", None):
        settings = loaded(cache_days=bad, timeout=bad, concurrency=bad)
        assert (settings["cache_days"], settings["timeout"], settings["concurrency"]) == (30, 10, 4), bad


def test_every_category_gets_a_colour_of_its_own():
    from appcategorizer.gui_theme import EXTRA_HUES, HUES, OTHERS_HUE, assign_hues

    defaults = assign_hues(DEFAULT_CATEGORIES)
    assert all(defaults[name] == HUES[name] for name in DEFAULT_CATEGORIES) and defaults["Others"] == OTHERS_HUE

    renamed = [name for name in DEFAULT_CATEGORIES if name != "Productivity Tools"] + ["Office", "Games"]
    hues = assign_hues(renamed)
    assert hues["Office"] == HUES["Productivity Tools"]  # the colour its name left free
    assert hues["Games"] == EXTRA_HUES[0]
    assert len({hues[name] for name in renamed}) == len(renamed) and OTHERS_HUE not in [hues[n] for n in renamed]


def open_settings(root, tmp_path, monkeypatch):
    monkeypatch.setattr(gui, "SETTINGS_PATH", tmp_path / "settings.json")
    app = gui.App(root)
    app.open_settings()
    return app, app.settings_window


def test_settings_window_saves_categories_sources_and_numbers(root, tmp_path, monkeypatch):
    app, window = open_settings(root, tmp_path, monkeypatch)
    try:
        window.add()
        window.name_var.set("Games")
        window.description.insert("1.0", "Video games and game launchers")
        root.update()  # the text reports its change through an event
        window.source_vars["github"].set(False)
        window.number_vars["cache_days"].set("7")
        window.save()

        assert not window.window.winfo_exists()
        settings = gui.load_settings()  # saved to the file too
        assert settings["categories"]["Games"] == "Video games and game launchers"
        assert len(settings["categories"]) == len(DEFAULT_CATEGORIES) + 1
        assert "github" not in settings["sources"] and "steam" in settings["sources"]
        assert settings["cache_days"] == 7 and app.cache_check.cget("text") == "Remember results for 7 days"

        made = {}

        class Recorder:
            def __init__(self, mode, **options):
                made.update(options, mode=mode)

        monkeypatch.setattr(gui, "Categorizer", Recorder)
        app._get_categorizer()
        assert made["categories"]["Games"] == "Video games and game launchers"
        assert made["sources"] == settings["sources"] and made["cache_days"] == 7 and made["timeout"] == 10
    finally:
        stop(app.worker)


def test_settings_window_forgets_remembered_results(root, tmp_path, monkeypatch):
    app, window = open_settings(root, tmp_path, monkeypatch)
    try:
        class FakeCache:  # never the user's own cache
            def clear(self):
                return 1

            def close(self):
                pass

        monkeypatch.setattr(gui, "ResultCache", FakeCache)
        window.clear_cache()
        assert window.message.cget("text") == "Forgot 1 remembered result."
    finally:
        stop(app.worker)


def test_settings_window_refuses_what_cannot_work(root, tmp_path, monkeypatch):
    app, window = open_settings(root, tmp_path, monkeypatch)
    try:
        before = dict(app.settings)
        for name, problem in (("Media Creation", "Two categories"), ("others", "Others is always there"),
                              ("  ", "needs a name")):
            window.add()
            window.name_var.set(name)
            window.save()
            assert problem in window.message.cget("text")
            window.remove()
        window.reset()
        for var in window.source_vars.values():
            var.set(False)
        window.save()
        assert "at least one source" in window.message.cget("text")
        window.source_vars["flathub"].set(True)
        window.number_vars["concurrency"].set("100")
        window.save()
        assert "between 1 and 16" in window.message.cget("text")
        assert window.window.winfo_exists() and app.settings == before
    finally:
        stop(app.worker)


def test_reset_keeps_the_defaults_as_defaults(root, tmp_path, monkeypatch):
    app, window = open_settings(root, tmp_path, monkeypatch)
    try:
        window.add()
        window.reset()
        window.save()
        assert app.settings["categories"] is None and app.settings["sources"] is None
    finally:
        stop(app.worker)
