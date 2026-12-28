"""The steps of notebook 2, as functions the notebook calls (no logic lives in notebooks).

Everything a step writes is in the working-data folder (<data>/<year>/: validate.csv,
contacts.csv, search_misses.csv; <data>/feedback.txt), i.e. the facility's Google Drive.
"""
from collections.abc import Callable
from pathlib import Path
import urllib.parse

from . import embeddings, sheet
from .config import data_root


def swept_years(folder: Path | None = None) -> list[int]:
    """Years with screening results (built by notebook 1) in `folder` (default: the working-data folder)."""
    folder = data_root() if folder is None else folder
    return sorted(int(p.parent.name) for p in folder.glob("*/screened.jsonl") if p.parent.name.isdigit())


def _decisions(years: list[int], progress: Callable[[str], None]) -> list[dict]:
    """The decisions of `years`. A table that cannot be read is reported and left out: it must not stop
    the ranking after hours of reading, or the filing of another year."""
    done = []
    for y in years:
        try:
            done += sheet.decisions([y])
        except ValueError as exc:
            progress(f"⚠️ the verdicts of {y} are not used: {exc}")
    return done


def rank(years: list[int], progress: Callable[[str], None] = print, **options) -> list[dict]:
    """Embedding check lists for `years`, learning also from the decisions not yet filed:
    "yes" as positives, "no" as negatives."""
    done = _decisions(swept_years(), progress)
    extra = [{"doi": d["doi"], "year": d["year"]} for d in done if d["verdict"] == "yes"]
    rejected = {d["doi"] for d in done if d["verdict"] == "no"}
    return embeddings.run(sorted(set(years)), extra_known=extra, rejected=rejected, progress=progress, **options)


def refresh(year: int, top_n: int) -> tuple[list[Path], str]:
    """Write the year's tables again. Returns (their paths, the new "yes" DOIs to file)."""
    tables, to_file = sheet.build(year, previous=sheet.read_validate(year), top_n=top_n)
    # contacts take minutes to look up: keep what was decided meanwhile
    tables["validate"] = sheet.keep_latest(tables["validate"], sheet.read_validate(year))
    return sheet.write_tables(year, tables), to_file


def prepare(year: int, top_n: int = 200, progress: Callable[[str], None] = print) -> list[Path]:
    """Rank the year and write its tables (decisions already made are kept)."""
    if year not in swept_years():
        raise SystemExit(f"{year} is not built yet: run notebook 1 (facility-pubs sweep --year {year}) first")
    for s in rank([year, *swept_years()], progress):
        if s["year"] == year:
            progress(embeddings.format_summary(s))
    return refresh(year, top_n)[0]


def collect(year: int, top_n: int = 200, progress: Callable[[str], None] = print) -> tuple[Path, str]:
    """After reviewing: refresh the tables. Returns (contacts.csv, the new "yes" DOIs to file)."""
    _, to_file = refresh(year, top_n)
    elsewhere = {d["doi"]: d["year"] for d in _decisions([y for y in swept_years() if y != year], progress)
                 if d["verdict"] == "yes"}
    for doi in [line.split()[0] for line in to_file.splitlines()]:
        if doi in elsewhere:
            progress(f"⚠️ {doi} is also marked yes in {elsewhere[doi]}. A paper is filed under one year: the last "
                     f"one sent. Remove it from the issue of the wrong year.")
    return sheet.table_path(year, "contacts"), to_file


def issue_link(repo: str, facility: str, dois: str) -> str:
    """A link that opens a new "Add papers" issue (.github/ISSUE_TEMPLATE/add-papers.yml) with
    the facility and the DOIs filled in."""
    query = urllib.parse.urlencode({"template": "add-papers.yml", "facility": facility, "dois": dois})
    return f"{repo.removesuffix('.git').rstrip('/')}/issues/new?{query}"


def learn(year: int, top_n: int = 200, progress: Callable[[str], None] = lambda _: None) -> list[int]:
    """Re-rank every swept year with the new decisions and refresh the other years' tables.
    Returns the years refreshed."""
    rank(swept_years(), progress)
    again = [y for y in swept_years() if y != year and sheet.table_path(y, "validate").exists()]
    done = []
    for y in again:
        try:
            refresh(y, top_n)
            done.append(y)
        except ValueError as exc:
            progress(f"⚠️ {y} was not refreshed: {exc}")
    return done


def feedback(years: list[int] | None = None, progress: Callable[[str], None] = print) -> tuple[str, Path]:
    """What the decisions of `years` (default: every swept year) say about the rules and the
    ranking; also written to <data>/feedback.txt. Returns (report, path)."""
    from .validation import feedback as summarise, format_feedback
    text = format_feedback(summarise(_decisions(years or swept_years(), progress)))
    path = data_root() / "feedback.txt"
    path.write_text(text + "\n", encoding="utf-8")
    return text, path
