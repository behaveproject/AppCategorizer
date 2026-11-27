# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""Terminal tool: ``appcategorizer GIMP`` or ``appcategorizer -f apps.csv --format csv``."""

import argparse
import codecs
import csv
import io
import json
import logging
import sqlite3
import sys
from pathlib import Path
from typing import TextIO

from ._version import COPYRIGHT, LICENSE_TEXT, PROJECT_URL, __version__
from .api import MODES, Categorizer
from .cache import ResultCache
from .llm import PROVIDERS, LLMError
from .results import Result
from .sources import SOURCES

EXAMPLES = """\
examples:
  appcategorizer GIMP                      one app, local mode (default)
  appcategorizer GIMP Slack "VS Code"      several apps
  appcategorizer -f apps.txt --format csv -o results.csv
                                           one name per line (or a CSV with a 'name' column)
  appcategorizer GIMP --explain            show what each source said
  appcategorizer Slack --mode llm --provider openai
"""
# Column names that hold the app name in a CSV file (compared in lowercase).
NAME_COLUMNS = ("name", "app", "application", "app_name", "app name", "software", "program",
                "product", "title", "displayname", "display name")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="appcategorizer",
        description="Find out what kind of software each application is, from its name.",
        epilog=f"{EXAMPLES}\n{COPYRIGHT} {LICENSE_TEXT}\n{PROJECT_URL}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("names", nargs="*", metavar="NAME", help="application names")
    parser.add_argument("-f", "--file", type=Path, help="read names from a text or CSV file ('-' for stdin)")
    parser.add_argument("--format", choices=("text", "json", "csv"), default="text", help="output format (default: text)")
    parser.add_argument("-o", "--output", type=Path, metavar="FILE",
                        help="write the results to FILE (UTF-8; CSV opens directly in Excel)")
    parser.add_argument("--explain", action="store_true", help="show each source's evidence and vote")

    mode = parser.add_argument_group("classification")
    mode.add_argument("--mode", choices=MODES, default="local",
                      help="local: stores + bundled model, offline classification (default); "
                           "llm: send the name to an LLM; llm+metadata: send the name and store metadata")
    mode.add_argument("--categories", type=Path, metavar="FILE",
                      help="JSON file with your own categories: {\"name\": \"description\", ...} or a list of names")
    mode.add_argument("--sources", metavar="LIST", help=f"comma-separated sources to use (default: all): {','.join(SOURCES)}")
    mode.add_argument("--concurrency", type=int, default=4, metavar="N", help="apps looked up at the same time (default: 4)")
    mode.add_argument("--no-cache", action="store_true", help="ignore and do not store cached results")
    mode.add_argument("--clear-cache", action="store_true", help="delete all cached results first")

    llm = parser.add_argument_group("LLM options (--mode llm or llm+metadata)")
    llm.add_argument("--provider", choices=list(PROVIDERS), help="LLM provider")
    llm.add_argument("--model", help="model name (default depends on the provider)")
    llm.add_argument("--api-key", help="API key (better: set it in the environment or a .env file)")
    llm.add_argument("--base-url", help="API base URL (required for 'custom', optional for 'ollama')")

    info = parser.add_argument_group("information")
    info.add_argument("--list-sources", action="store_true", help="list metadata sources and exit")
    info.add_argument("--list-providers", action="store_true", help="list LLM providers and exit")
    info.add_argument("-v", "--verbose", action="store_true", help="show debug logs")
    info.add_argument("--version", action="version", version=f"appcategorizer {__version__}")
    return parser


def read_names(path: Path) -> list[str]:
    """Names from a text file (one per line, ``#`` comments) or a CSV file; ``-`` is stdin."""
    data = sys.stdin.buffer.read() if str(path) == "-" else path.read_bytes()
    text = decode(data)
    return names_from_csv(text) if path.suffix.lower() == ".csv" else names_from_lines(text)


def decode(data: bytes) -> str:
    """Text from a file saved by any common Windows, macOS or Linux program.

    UTF-8 or UTF-16 with a byte-order mark (what PowerShell 5.1's ``>`` writes),
    else UTF-8, else Windows-1252 (Excel's "CSV (Comma delimited)").
    """
    for bom, encoding in ((codecs.BOM_UTF8, "utf-8-sig"), (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16")):
        if data.startswith(bom):
            return data.decode(encoding)
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def names_from_lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]


def names_from_csv(text: str) -> list[str]:
    # Excel writes ";" instead of "," in many European languages.
    try:
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = [row for row in csv.reader(io.StringIO(text), dialect) if any(cell.strip() for cell in row)]
    if not rows:
        return []
    header = [cell.strip().lower() for cell in rows[0]]
    for column in NAME_COLUMNS:
        if column in header:
            index = header.index(column)
            return [row[index].strip() for row in rows[1:] if len(row) > index and row[index].strip()]
    return [row[0].strip() for row in rows if row and row[0].strip()]


def setup_logging(verbose: bool) -> None:
    from rich.console import Console
    from rich.logging import RichHandler

    # Logs go to stderr, so that they never mix with JSON or CSV on stdout.
    logging.basicConfig(
        level=logging.WARNING, format="%(message)s", datefmt="[%X]",
        handlers=[RichHandler(console=Console(stderr=True), show_path=False, rich_tracebacks=verbose)],
    )
    logging.getLogger("appcategorizer").setLevel(logging.DEBUG if verbose else logging.WARNING)
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def load_dotenv_file() -> None:
    """API keys from a .env file: in the current folder (or a parent), then in the user's config folder.

    Variables already set in the environment always win.
    """
    try:
        from dotenv import find_dotenv, load_dotenv
    except ImportError:
        return
    load_dotenv(find_dotenv(usecwd=True))
    from platformdirs import user_config_dir

    user_env = Path(user_config_dir("appcategorizer", appauthor=False)) / ".env"
    if user_env.is_file():
        load_dotenv(user_env)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    setup_logging(args.verbose)
    load_dotenv_file()

    from rich.console import Console

    out, err = Console(), Console(stderr=True)

    if args.list_sources:
        return print_sources(out)
    if args.list_providers:
        return print_providers(out)

    names = list(args.names)
    if args.file:
        try:
            names += read_names(args.file)
        except OSError as exc:
            parser.error(f"cannot read {args.file}: {exc}")
    elif not names and not sys.stdin.isatty() and not args.clear_cache:
        if err.is_terminal:  # e.g. Git Bash, where an empty stdin is a pipe that waits
            err.print("Reading app names from standard input (end with Ctrl+D, or Ctrl+Z then Enter on Windows)…")
        names = names_from_lines(decode(sys.stdin.buffer.read()))

    if args.clear_cache:
        try:
            err.print(f"Cleared {ResultCache().clear()} cached results.")
        except (OSError, sqlite3.Error) as exc:
            err.print(f"[red]error:[/] cannot clear the cache: {escape(str(exc))}")
            return 2
        if not names:
            return 0
    if not names:
        parser.error("give at least one application name (or --file)")

    try:
        categories = json.loads(args.categories.read_text(encoding="utf-8")) if args.categories else None
        categorizer = Categorizer(
            args.mode,
            categories=categories,
            sources=args.sources.split(",") if args.sources else None,
            provider=args.provider, model=args.model, api_key=args.api_key, base_url=args.base_url,
            cache=not args.no_cache,
        )
    except (OSError, json.JSONDecodeError, ValueError, LLMError) as exc:
        err.print(f"[red]error:[/] {escape(str(exc))}")
        return 2

    done: list[Result] = []
    interrupted = False
    with categorizer:
        try:
            results = run(categorizer, names, args, err, done)
        except KeyboardInterrupt:  # Ctrl+C: closing the Categorizer cancels the rest
            interrupted = True
    if interrupted:
        order = {name: i for i, name in enumerate(names)}
        results = sorted(done, key=lambda r: order.get(r.name, len(order)))
        err.print(f"Interrupted: {len(results)} of {len(names)} apps were done.")

    try:
        write_results(results, args, out)
    except OSError as exc:
        err.print(f"[red]error:[/] cannot write {args.output}: {escape(str(exc))}")
        return 2

    for r in results:
        if r.error:
            err.print(f"[red]error[/] for {escape(repr(r.name))}: {escape(r.error)}")
    incomplete = [r for r in results if r.failed_sources and not r.error]
    if incomplete:
        silent = sorted({s for r in incomplete for s in r.failed_sources})
        err.print(f"[yellow]note:[/] {len(incomplete)} app(s) were categorized without an answer from "
                  f"{', '.join(silent)}; these results are kept for a day only.")
    if interrupted:
        return 130
    return 1 if any(r.error for r in results) else 0


def run(categorizer: Categorizer, names: list[str], args, err, done: list[Result]) -> list[Result]:
    """Categorize with a spinner or progress bar on a terminal; ``done`` collects finished results."""
    interactive = err.is_terminal and not args.verbose
    if not interactive:
        return categorizer.categorize_many(names, concurrency=args.concurrency, on_result=done.append)
    if len(names) == 1:
        with err.status("Starting…", spinner="dots") as status:
            categorizer.on_progress = lambda _name, message: status.update(escape(message))
            return categorizer.categorize_many(names, on_result=done.append)

    from rich.progress import BarColumn, MofNCompleteColumn, Progress, TextColumn, TimeRemainingColumn

    with Progress(TextColumn("{task.description}"), BarColumn(), MofNCompleteColumn(), TimeRemainingColumn(), console=err) as bar:
        task = bar.add_task("Categorizing", total=len(names))

        def finished(result: Result) -> None:
            done.append(result)
            bar.advance(task)

        return categorizer.categorize_many(names, concurrency=args.concurrency, on_result=finished)


def write_results(results: list[Result], args, out) -> None:
    """Print the results, or write them to ``--output`` (UTF-8, with a BOM for Excel's sake in CSV)."""
    from rich.console import Console

    if args.output is None:
        _utf8_stdout()
        stream: TextIO = sys.stdout
        console = out
    else:
        stream = open(args.output, "w", encoding="utf-8-sig" if args.format == "csv" else "utf-8", newline="")
        console = Console(file=stream, width=200)
    try:
        if args.format == "json":
            data = json.dumps([r.to_dict() for r in results], ensure_ascii=False, indent=2)
            if console.is_terminal:
                console.print_json(data)
            else:
                stream.write(data + "\n")
        elif args.format == "csv":
            # A file is meant for a spreadsheet: neutralize cells Excel would run as formulas.
            cell = _spreadsheet_safe if args.output else str
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(["name", "category", "confidence", "mode", "cached", "error"])
            for r in results:
                writer.writerow([cell(r.name), cell(r.category), f"{r.confidence:.2f}", r.mode, r.cached,
                                 cell(r.error or "")])
        else:
            print_text(console, stream, results, args.explain)
    finally:
        if stream is not sys.stdout:
            stream.close()


def _utf8_stdout() -> None:
    # Redirected output ("> out.txt") uses the ANSI code page on Windows before
    # Python 3.15, which cannot write most non-English names.
    if not sys.stdout.isatty() and hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except (ValueError, OSError):
            pass


def _spreadsheet_safe(value: str) -> str:
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def escape(text: str) -> str:
    """Show text as it is: brackets in names and descriptions are not Rich markup."""
    from rich.markup import escape as rich_escape

    return rich_escape(text)


def print_text(console, stream: TextIO, results: list[Result], explain: bool) -> None:
    from rich.table import Table

    if explain:
        for r in results:
            print_explanation(console, r)
    elif len(results) == 1:
        stream.write(results[0].category + "\n")
    elif not console.is_terminal:  # piped or a file: one "name<TAB>category" line per app
        for r in results:
            stream.write(f"{r.name}\t{r.category}\n")
    else:
        table = Table("name", "category", "confidence")
        for r in results:
            table.add_row(escape(r.name), "[red]error[/]" if r.error else escape(r.category), f"{r.confidence:.2f}")
        console.print(table)


def _shorten(text: str, limit: int) -> str:
    """At most ``limit`` characters, cut between words."""
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(" ,.;:") + "…"


def print_explanation(console, r: Result) -> None:
    from rich.table import Table

    cached = ", cached" if r.cached else ""
    console.print(f"\n[bold]{escape(r.name)}[/] → [bold cyan]{escape(r.category)}[/]  "
                  f"(confidence {r.confidence:.2f}, {r.mode}{cached})")
    if r.evidence:
        table = Table(pad_edge=False)
        for column in ("source", "matched", "match", "labels", "text"):
            table.add_column(column, overflow="fold")
        for e in r.evidence:
            table.add_row(escape(e.source), escape(e.matched_name), f"{e.match:.2f}",
                          escape(", ".join(e.tags[:6])), escape(_shorten(" ".join(e.texts), 100)))
        console.print(table)
    if r.votes:
        votes = ", ".join(f"{v.source} → {v.category} (weight {v.weight:.2f}, {v.method})" for v in r.votes)
        console.print("votes: " + escape(votes))
    if r.failed_sources:
        console.print("no answer from: " + escape(", ".join(r.failed_sources)))


def print_sources(console) -> int:
    from rich.table import Table

    table = Table("name", "source", "notes")
    for name, cls in SOURCES.items():
        notes = []
        if cls.group:
            notes.append(f"shares one vote with the other '{cls.group}' sources")
        if cls.weight != 1.0:
            notes.append(f"weight {cls.weight}")
        if cls.last_resort:
            notes.append("only when nothing else found the app")
        table.add_row(name, cls.label, "; ".join(notes))
    console.print(table)
    return 0


def print_providers(console) -> int:
    from rich.table import Table

    table = Table("provider", "default model", "API key from")
    for p in PROVIDERS.values():
        table.add_row(p.name, p.default_model or "(required)", " or ".join(p.env_keys) or "(none needed)")
    console.print(table)
    return 0


if __name__ == "__main__":
    sys.exit(main())
