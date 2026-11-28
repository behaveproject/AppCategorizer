# AppCategorizer :label:

[![License: LGPL v3](https://img.shields.io/badge/License-LGPLv3-blue)](https://www.gnu.org/licenses/lgpl-3.0)
[![Python](https://img.shields.io/badge/Made%20with-Python-3776AB)](https://www.python.org)

AppCategorizer is a Python library, along with a command line tool and a GUI desktop application that identify an application's type and category based only on its name. It uses a combination of embeddings and large language models (LLMs) to achieve this.

For example: `GIMP` is *Media Creation*, `Slack` is *Communication & Collaboration*, and `Steam` is *Out-of-browser Entertainment*.
It looks the application up in public app stores and package repositories, then classifies what it finds on your computer with a small bundled model, or asks an LLM provider instead.

AppCategorizer runs on Windows, Linux and macOS, with Python 3.11 or later.

The architecture, and how to add a new source, are described in [doc.md](doc.md).

## :rocket: Features

- Categorize one or multiple applications, or a whole list from a `.txt` or `.csv` file
- Look the application up in 12 public sources at the same time: app stores, Linux package repositories, Wikidata, game stores and GitHub
- Classify on your computer with a bundled model, with no GPU, PyTorch or web browser needed
- Or ask an LLM provider: OpenAI, Anthropic, Google Gemini, Mistral, DeepSeek, Ollama, or any OpenAI-compatible server
- Classify based on the default categories, or your own
- Show what each source found, and how it voted
- Remember the results for 30 days, so asking again is instant
- Save the results to CSV or JSON files
- One install gives the library, the command line tool, the desktop application and the model

## Screenshots

#### Desktop application:

<table>
  <tr>
    <td><a href="screenshots/gui-main.png"><img src="screenshots/gui-main.png" alt="Five applications categorized: GIMP, Firefox, Slack, VS Code, and AccuWeather as Others" width="360"></a></td>
    <td><a href="screenshots/gui-details.png"><img src="screenshots/gui-details.png" alt="What each source found for LibreOffice, and how it voted" width="480"></a></td>
  </tr>
  <tr>
    <td colspan="2"><a href="screenshots/gui-settings.png"><img src="screenshots/gui-settings.png" alt="Settings: the categories and their descriptions, the sources to ask, and how long to remember results" width="600"></a></td>
  </tr>
</table>

#### Command line, several applications:

<img src="screenshots/cli-categories.svg" alt="appcategorizer GIMP Firefox Slack &quot;VS Code&quot; Steam AccuWeather" width="520">

#### Command line, with `--explain`:

<img src="screenshots/cli-explain.svg" alt="appcategorizer Kdenlive --explain" width="800">

## :satellite: Sources

| Source | What is read | Vote |
|---|---|---|
| Flathub | Categories and summary | Its own |
| Snapcraft | Categories and summary | Its own |
| Apple App Store | Genres and description | Its own |
| Microsoft Store | Categories and description | Its own |
| Debian | Section and description | One vote shared by the three Linux repositories |
| Fedora | Summary and description | One vote shared by the three Linux repositories |
| Arch Linux, and the AUR | Keywords and description | One vote shared by the three Linux repositories |
| Wikidata | "Instance of", genre and use, and description | Its own |
| Steam | Genres and description | One vote shared by the three game stores, at 0.7 weight |
| GOG | Genres | One vote shared by the three game stores, at 0.7 weight |
| itch.io | Genre, tags and description | One vote shared by the three game stores, at 0.7 weight |
| GitHub | Topics and description | Its own, and only asked when no other source found the application |

A source keeps a result only when the name is found as is: `Audacity` does not take `Audacious`, and `Zoom` does not take a "jQuery zoom plugin".
Names in any script are compared letter by letter, so `微信` finds WeChat's entries and `QQ音乐` does not take `QQ`.
Game stores need a closer match, and so do the Debian and AUR package searches, where `signal-estimator` is another program than `signal`.
GitHub needs the exact repository name and at least 100 stars (the repository with the most stars wins), and searches a name of several words again as one word, i.e., `Lazy Docker` finds `lazydocker`.

Wikidata also knows common short names, i.e., `VS Code` finds Visual Studio Code and `MS Word` finds Microsoft Word, and it skips what is not software, such as *opera* the art form.

The Linux repositories share one vote because they often carry the same description, and the game stores share one so that a game that happens to have the name of an application counts once.

A source that cannot answer (no connection, a timeout, a refusal) is not the same as a source that has nothing: the result then lists it in `failed_sources`, and is remembered for a day only. When no source can be reached at all, the result has an `error` instead of a category.

GitHub allows 10 searches a minute without an account, and AppCategorizer keeps to that pace. Set `GITHUB_TOKEN` to raise it to 30.
The Microsoft Store is asked once a second, as it refuses quicker searches for a while. The other sources are asked at full speed until one answers "too many requests": that source is then retried once and asked at its own, slower pace until it has been quiet for a minute (Apple: 20 searches a minute; Microsoft Store: one every 3 seconds).

## :package: Installation

### Desktop application

Download the installer for your system from the [releases page](https://github.com/behaveproject/AppCategorizer/releases).

| System | File | To install |
|--------|------|------------|
| Windows 10 and 11 | `AppCategorizer-<version>-windows-x64-setup.exe` | Run it. It installs for your user only, without administrator rights, unless you choose all users. An option adds the `appcategorizer` command to `PATH` |
| Windows, without installing | `AppCategorizer-<version>-windows-x64.zip` | Unzip it anywhere and run `appcategorizer-gui.exe` |
| macOS 14 or later, Apple silicon | `AppCategorizer-<version>-macos-arm64.dmg` | Open it and drag *AppCategorizer* onto *Applications* |
| macOS 14 or later, Intel | `AppCategorizer-<version>-macos-x64.dmg` | Same |
| Debian 10+, Ubuntu 20.04+ and derivatives | `appcategorizer_<version>-1_amd64.deb` | Open it, or `sudo apt install ./appcategorizer_<version>-1_amd64.deb` |
| RHEL, AlmaLinux and Rocky 8+, Fedora, openSUSE | `appcategorizer-<version>-1.x86_64.rpm` | Open it, or `sudo dnf install ./appcategorizer-<version>-1.x86_64.rpm` |
| Other Linux distributions | `AppCategorizer-<version>-x86_64.AppImage` | `chmod +x` it, then open it |

The installers are not signed yet. On Windows, SmartScreen may warn about an unknown publisher: click *More info*, then *Run anyway*. On macOS, the first launch is blocked: open *System Settings*, *Privacy & Security*, and click *Open Anyway*.

The `.deb` and `.rpm` packages install the application in `/opt/appcategorizer`, add it to the applications menu, and add the `appcategorizer` and `appcategorizer-gui` commands. The AppImage opens the window, or runs the command line version when given arguments, i.e., `./AppCategorizer-<version>-x86_64.AppImage GIMP`. On macOS, the command line version is `/Applications/AppCategorizer.app/Contents/MacOS/appcategorizer`.

Uninstalling keeps your settings and remembered results, which are in your user folders.

### With pip

```bash
pip install appcategorizer
```

This installs the library, the `appcategorizer` command, the `appcategorizer-gui` desktop application, and the model (about 23 MB, inside the package: nothing is downloaded later).

The desktop application uses Tkinter, which comes with Python. Some Linux distributions ship it as a separate package (`python3-tk`), and so does Homebrew Python on macOS (`python-tk`).

On RHEL 9 and its rebuilds (AlmaLinux, Rocky), the system Python is 3.9, which is too old. Install Python 3.12 alongside it:

```bash
sudo dnf install python3.12 python3.12-pip python3.12-tkinter
python3.12 -m pip install --user appcategorizer
```

### From the repository

```bash
git clone https://github.com/behaveproject/AppCategorizer
cd AppCategorizer
python -m pip install -e .
python app.py
```

`python app.py` with no arguments opens the GUI desktop application, and with arguments runs the command line version, i.e., `python app.py GIMP`.
With [uv](https://docs.astral.sh/uv/), `uv run app.py` installs what it needs on its own.

## :bulb: Usage

### GUI version

To run the desktop application, run `appcategorizer-gui` (or `python -m appcategorizer`, or `python app.py`, with no arguments).

Type an application name, or several separated by commas, or open a `.txt` or `.csv` list, choose how to classify, and press *Categorize*.
Each result is added to the list, and *Save CSV…* writes to a file. *Details*, or a double-click on a result, shows what each source found and how it voted.

*Settings* changes the categories (rename them, describe them, add or remove some, or import and export them as a JSON file, in the same format as `--categories`), the sources to ask, how long results are remembered, how long to wait for each source, and how many applications are looked up at the same time; it can also forget every remembered result. The choices are saved in `settings.json`, in your user configuration folder (see [LLM providers](#llm-providers) for where it is).

For the LLM modes, the provider, the model and the API key can be set in the popup window that opens when clicking *Change…*. The API key is used for the session only and is never saved: to keep one, put it in a `.env` file (see [LLM providers](#llm-providers)).

### Command line version

To categorize an application, give its name:

```bash
appcategorizer GIMP
```

It prints the category, `Media Creation`. With several applications, it prints a table of their categories and confidences, or one `name<TAB>category` line per application when the output goes to a pipe or a file.

If `appcategorizer` is not on your `PATH` (which is common on Windows), run `python -m appcategorizer` instead.

The following options are available:

| Option | What it does |
|---|---|
| `-h` | Show the help message |
| `--version` | Show the version number |
| `-f file` | Read the application names from a file: one per line, or a CSV file (`-` reads the standard input) |
| `--format text\|json\|csv` | Print the results as text (default), JSON with everything found, or CSV |
| `-o file` | Write the results to a file instead of the terminal |
| `--explain` | Show what each source found, and how it voted |
| `--mode local\|llm\|llm+metadata` | How to classify (default: `local`, see [Modes](#modes)) |
| `--categories file` | Use your own categories, from a JSON file |
| `--sources list` | Use only these sources, separated by commas, i.e., `flathub,debian,wikidata` |
| `--concurrency n` | How many applications are looked up at the same time (default: 4) |
| `--no-cache` | Neither use nor keep remembered results |
| `--clear-cache` | Forget every remembered result first |
| `--provider name` | The LLM provider, for the LLM modes |
| `--model name` | The LLM model (default: the provider's own, see [LLM providers](#llm-providers)) |
| `--api-key key` | The API key (better set in the environment or a `.env` file) |
| `--base-url url` | The server's address, needed with `custom` and optional with `ollama` |
| `--list-sources` | List the sources and stop |
| `--list-providers` | List the LLM providers and stop |
| `-v` | Show the debug logs |

#### Examples

```bash
# One application, classified on your computer
appcategorizer GIMP

# Several applications
appcategorizer GIMP Slack "VS Code"

# A whole list, saved as CSV
appcategorizer -f apps.txt --format csv -o categories.csv

# What each source found, and how it voted
appcategorizer GIMP --explain

# Ask OpenAI, with the key in OPENAI_API_KEY
appcategorizer Slack --mode llm --provider openai
```

#### Exporting to CSV

`--format csv` writes one row per application, after a header:

```
name,category,confidence,mode,cached,error
GIMP,Media Creation,0.88,local,False,
Slack,Communication & Collaboration,0.67,local,False,
```

`cached` is `True` for a result remembered from an earlier run. `error` says why an application could not be categorized, i.e., an LLM provider that refused the API key, or no source reachable. Its category is then `Others`.

With `-o`, the file is written in UTF-8 with a byte order mark, so Excel shows every name correctly, and a cell that starts with `=`, `+`, `-` or `@` gets a leading `'`, so Excel never runs it as a formula. The CSV printed on the terminal or to a pipe is left as it is.

The desktop application's *Save CSV…* writes the same columns.

#### Reading names from a file

`-f` reads text files with one name per line (lines starting with `#` are skipped), and CSV files with a column named `name`, `app`, `application`, `software`, `program`, `product`, `title` or `DisplayName` (otherwise the first column).
Files saved by Excel, Notepad or PowerShell all work: UTF-8, UTF-16 and Windows-1252, separated by `,`, `;` (Excel in many European languages) or tabs.

Installer file names work too: `vlc-3.0.20-win64.exe` is looked up as `vlc`, and `Firefox Setup 120.0.exe` as `Firefox`.

Ctrl+C stops a long run and still prints the results already found.

### Python library

After `pip install appcategorizer`, the same features are available from Python.

#### One application

```python
from appcategorizer import categorize

result = categorize("GIMP")
print(result.category)    # Media Creation
print(result.confidence)  # 0.877
```

`categorize` is a shortcut: it creates a `Categorizer`, looks the name up, and closes it again.

#### Many applications

```python
from appcategorizer import Categorizer

with Categorizer() as categorizer:
    for result in categorizer.categorize_many(["GIMP", "Slack", "Steam", "AccuWeather"]):
        print(result.name, "->", result.category)

# GIMP -> Media Creation
# Slack -> Communication & Collaboration
# Steam -> Out-of-browser Entertainment
# AccuWeather -> Others
```

Keep one `Categorizer` for all your lookups: it reuses its connections, the loaded model and the cache. Close it when done, with `with` as above or with `categorizer.close()`.

`categorize_many` looks up 4 applications at a time (`concurrency=8` for more), and returns one result per name, in the same order. Names that differ only in case, such as `GIMP` and `gimp`, are looked up once. A failure never stops the batch: that application's result has `error` set instead.

#### What a result holds

| Attribute | What it is |
|---|---|
| `name` | The name as you gave it |
| `category` | The category, or `Others` |
| `confidence` | From 0 to 1, see [Reading the results](#straight_ruler-reading-the-results) |
| `evidence` | What each source found: `source`, `matched_name`, `match`, `tags`, `texts` and `url` |
| `votes` | How each source (or group of sources) voted: `source`, `category`, `weight` and `method` |
| `scores` | The share of the votes each category got |
| `cached` | `True` if the result was remembered from an earlier run |
| `error` | Why the application could not be categorized, or `None` |
| `failed_sources` | The sources that did not answer: the result may be incomplete |

```python
result = categorize("Firefox")
for item in result.evidence:
    print(item.source, item.matched_name, item.tags)
# flathub Firefox ('network', 'WebBrowser')
# snapcraft firefox ('productivity',)
# apple Firefox Fast & Private Browser ('Utilities', 'Productivity')
# ...

data = result.to_dict()  # everything, ready for json.dumps
```

#### Choosing how to classify

`Categorizer` takes the same choices as the command line:

```python
# Ask an LLM, sending only the name (the key comes from OPENAI_API_KEY)
Categorizer(mode="llm", provider="openai")

# Ask a model running on your computer, with what the sources found
Categorizer(mode="llm+metadata", provider="ollama", model="llama3.2")

# Your own categories, each with a few words of description
Categorizer(categories={"Games": "video games and game launchers", "Office": "documents, spreadsheets, notes"})

# Only some sources, and nothing remembered
Categorizer(sources=["flathub", "debian", "wikidata"], cache=False)
```

| Option | What it does |
|---|---|
| `mode` | `"local"` (default), `"llm"` or `"llm+metadata"`, see [Modes](#modes) |
| `provider`, `model`, `api_key`, `base_url` | The LLM to ask, see [LLM providers](#llm-providers) |
| `categories` | Your own categories: a `{name: description}` dict, or a list of names |
| `sources` | The sources to ask (default: all of them, see `appcategorizer.SOURCES`) |
| `cache`, `cache_path`, `cache_days` | Remember results (default: yes, for 30 days, in your user cache folder) |
| `timeout` | Seconds to wait for each request (default: 10) |
| `on_progress` | A function called with `(name, message)` as each lookup goes along |

#### Async code

```python
import asyncio
from appcategorizer import Categorizer

async def main():
    async with Categorizer() as categorizer:
        result = await categorizer.acategorize("GIMP")
        results = await categorizer.acategorize_many(["Slack", "Steam"], concurrency=8)

asyncio.run(main())
```

The blocking methods (`categorize`, `categorize_many`) also work inside Jupyter and other code that already runs an event loop.

#### Following progress

```python
def show(result):
    print(f"{result.name}: {result.category}")

with Categorizer(on_progress=lambda name, message: print(name, message)) as categorizer:
    categorizer.categorize_many(names, on_result=show)  # show() is called as each one finishes
```

The callbacks run on the categorizer's own thread: use the async methods if you need to start another lookup from inside one.

The library writes nothing on the terminal: it logs through Python's `logging` module, under the `appcategorizer` logger. It reads API keys from the environment or from `api_key=`, and never from a `.env` file, which only the command line tool and the desktop application read.

## :gear: Configuration

### Modes

| Mode | What is sent, and where | Needs |
|---|---|---|
| `local` (default) | The application name goes to the public sources. Classifying is done on your computer. | Nothing |
| `llm` | Only the application name goes to the LLM provider. The fastest, but the model has to know the application. | An API key, or Ollama |
| `llm+metadata` | The application name, and what the sources found, go to the LLM provider. The best for little-known applications. | An API key, or Ollama |

### LLM providers

Each provider uses its newest small, low-cost model by default. `--model` (or `model=`) picks another one.

| `--provider` | Default model | API key from |
|---|---|---|
| `openai` (ChatGPT) | `gpt-5.4-mini` | `OPENAI_API_KEY` |
| `anthropic` (Claude) | `claude-haiku-5-5` | `ANTHROPIC_API_KEY` |
| `gemini` | `gemini-3.5-flash-lite` | `GEMINI_API_KEY` or `GOOGLE_API_KEY` |
| `mistral` | `mistral-small-latest` (also `ministral-8b-latest`, `ministral-3b-latest`) | `MISTRAL_API_KEY` |
| `deepseek` | `deepseek-flash`, with its thinking turned off | `DEEPSEEK_API_KEY` |
| `ollama` | `llama3.2`, running on your computer at `http://localhost:11434/v1` | None |
| `custom` | None, `--model` is needed | `LLM_API_KEY`, with `--base-url` pointing at any OpenAI-compatible server |

The command line tool and the desktop application read the keys from the environment, or from a `.env` file: copy [.env.example](.env.example) to `.env` and fill in the keys of the providers you use.
They look for `.env` in the current folder (and its parents), then in your user configuration folder: `%LOCALAPPDATA%\appcategorizer\` on Windows, `~/Library/Application Support/appcategorizer/` on macOS and `~/.config/appcategorizer/` on Linux. The second place also works for the desktop application started from a menu or shortcut. A key already set in the environment always wins.

The API key is only ever sent to the provider's own server: requests to LLM providers never follow redirects.

### Categories

The default categories are `Internet Browsers`, `Productivity Tools`, `Communication & Collaboration`, `Out-of-browser Entertainment`, `Utilities & Maintenance`, `Media Creation` and `Development & Programming`, and `Others` when none fits or nothing is found.
In local mode, `Others` covers everyday services such as weather, banking, shopping, food delivery, transport, travel, fitness or learning apps: a source whose description is closer to those than to any category votes `Others`, unless the store's own labels name a category.

With your own categories, the model always picks one of them when something is found, and `Others` only means that nothing was found.

To use your own, give each one a few words of description, as that is what the model compares the applications with:

```python
Categorizer(categories={"Games": "video games and game launchers", "Office": "documents, spreadsheets, notes"})
```

On the command line, write the same to a JSON file and pass it with `--categories my-categories.json`.

### Cache

Results are remembered for 30 days in your user cache folder, so asking again is instant. `cache_days` (or the desktop application's *Settings*) changes how long.
A result for which some sources did not answer is remembered for a day only, and a lookup where no source could be reached is not remembered at all.
`--no-cache` (or `Categorizer(cache=False)`, or unticking *Remember results* in the desktop application) turns that off, and `--clear-cache` (or `categorizer.clear_cache()`, or *Forget remembered results* in the desktop application's *Settings*) forgets every result.
A damaged cache file is ignored (with a warning), and clearing the cache deletes it.

## :straight_ruler: Reading the results

In local mode, a lookup goes as follows:

1. The name is cleaned (`gimp-2.10.exe` becomes `gimp`: file extensions, version numbers and installer words such as `setup` or `x64` are dropped) and sent to every source at the same time.
2. Labels the stores give by hand (Flathub `WebBrowser`, Steam `Indie`, Debian section `graphics`, Wikidata `web browser`, etc.) point to a category through a lookup table. Descriptions, and the other labels, are compared with the description of each category by the bundled [all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) model.
3. Each source's scores become shares that add up to 1, and its vote counts as much as its name matched. A source whose labels name no category, and whose description is about everyday services rather than any category, votes `Others`. The category with the highest total wins.

**`confidence` runs from 0 to 1**: it is the share of the votes that went to the winning category, lowered when fewer than two sources found the application. A confidence of `0` with the category `Others` means nothing was found at all.

In the `llm` and `llm+metadata` modes, the confidence is `1` when the LLM gave a category, and `0` when it gave `Others`.

On the lists we labelled by hand while developing it (in [tools/eval](tools/eval)), local mode put 63 of 63 well-known applications, and 61 of 62 little-known open source tools and independent games, in the expected category, and recognised 25 of 33 everyday services (weather, banking, shopping, travel, fitness, learning) as `Others`.
The lists were also used to tune the settings, so expect a lower accuracy on other applications. The usual cause of errors is an application sharing its name with another product. `python tools/evaluate.py` runs the lists again (see [doc.md](doc.md)).

## :floppy_disk: Development

```bash
python -m pip install -e ".[dev]"
python -m pytest
```

The tests need no network.

The bundled model is an 8-bit copy of all-MiniLM-L6-v2. To build it again from Hugging Face:

```bash
python tools/build_model.py
```

To build the package and check it:

```bash
python -m build
python -m twine check dist/*
```

Releases are published to PyPI by the [release workflow](.github/workflows/release.yml) when a GitHub release is created.

To build the desktop application and the installers of the system you are on, in `dist-desktop/`:

```bash
python -m pip install . pyinstaller
python tools/build_desktop.py
```

It uses [PyInstaller](https://pyinstaller.org), then [Inno Setup](https://jrsoftware.org/isinfo.php) on Windows, `hdiutil` on macOS, and [nfpm](https://nfpm.goreleaser.com) and [appimagetool](https://github.com/AppImage/appimagetool) on Linux. `--app-only` stops after PyInstaller. The [desktop workflow](.github/workflows/desktop.yml) builds them on each system, checks that they install and start, and attaches them to each GitHub release. The Linux packages are built on AlmaLinux 8, the oldest system they support.

On Windows, it also makes the Microsoft Store package, `dist-store/AppCategorizer-<version>-windows-x64.msix`, with `makeappx` and `makepri` from the [Windows SDK](https://developer.microsoft.com/windows/downloads/windows-sdk/). It is not signed: the Store signs the packages it publishes, and Windows does not install an unsigned one, so it is not attached to GitHub releases. The desktop workflow keeps it as the `store-windows` artifact, after installing a test-signed copy and starting both commands.


## :sparkles: What changed in version 2

Version 2 is a complete rewrite. It looks applications up with plain web requests instead of a headless web browser, and runs the model with its own code instead of PyTorch, so one `pip install` installs everything and nothing more has to be installed or downloaded later.

- **New**: the `llm+metadata` mode, which sends what the sources found to the LLM along with the name.
- **New**: DeepSeek as an LLM provider, and the newest small model of each provider by default.
- **New**: the confidence of each result, and what each source found and how it voted (`--explain`, *Details* in the desktop application, `evidence` and `votes` in Python).
- **New**: several applications at once, from the command line or a file (`-f`), written as text, JSON or CSV (`--format`).
- **New**: your own categories (`--categories`).
- **New**: results remembered for 30 days.
- **New**: installers for Windows, macOS and Linux (`.deb`, `.rpm` and AppImage), with Python included, and an application icon.
- **Removed**: the Ubuntu source, whose pages took about 20 seconds each, and the MyAbandonware source, which needed the headless browser.
- **Removed**: Playwright and Chromium, PyTorch and sentence-transformers, and the `[localml]` and `[gui]` extras.
- **Removed**: `--local-model`. The model is now part of the package.

Other main differences:

- `--mode cloud_llm` is now `--mode llm`, and `--llm-provider`, `--llm-model` and `--llm-base-url` are now `--provider`, `--model` and `--base-url`.
- `Categorizer.categorize()` returns a `Result` with the category, the confidence, what was found and the votes, instead of `resolve_and_classify()` returning the name of the category.
- Version 1 took a majority vote of each source's classification. Store labels now vote through a lookup table, each vote counts as much as the name matched, and the Linux repositories share one vote, as do the game stores.
- The desktop application was redesigned, and no longer needs ttkbootstrap.

## :newspaper: License

AppCategorizer is licensed under the GNU LGPL 3 license only (LGPL-3.0-only).

Copyright (c) 2026, Adel Noureddine.
All rights reserved. This program and the accompanying materials are made available under the terms of the GNU Lesser General Public License v3.0 only (LGPL-3.0-only) which accompanies this distribution, and is available at: https://www.gnu.org/licenses/lgpl-3.0.en.html

Third-party work and dependencies:
- all-MiniLM-L6-v2, by the sentence-transformers project, Apache License 2.0 (an 8-bit copy is bundled, with its license, in `src/appcategorizer/data/minilm/`).
- httpx and python-dotenv are licensed BSD-3-Clause.
- numpy is licensed BSD-3-Clause, with a few bundled parts under other permissive licenses.
- tokenizers and safetensors are licensed Apache 2.0.
- Beautiful Soup, platformdirs and Rich are licensed MIT.
- The desktop installers also include Python (PSF License 2.0) and the libraries built with it, such as Tcl/Tk, OpenSSL and SQLite, and the PyInstaller bootloader (GPL 2.0 or later, with an exception that allows it in any program). Their licenses are in the application's `_internal` folder.

Author : Prof. Adel Noureddine
