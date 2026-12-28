"""The validation tables of a year, as CSV files in the working-data folder (<data>/<year>/).

  validate.csv       the papers to check, most likely first, with the reason and evidence:
                     * new: acknowledges the facility (not yet a confirmed paper)
                     * new: facility instrument, no acknowledgement
                     * new: Europe PMC match, no full text to check
                     * reads like facility papers (embedding check list, top N not yet flagged)
                     and the staff's verdict (yes / likely / no), reason and note, filled in the
                     notebook (review.py) or by hand.
  contacts.csv       the corresponding authors of the facility's papers of the year (confirmed,
                     or validated yes / likely): one row per e-mail address, with its papers,
                     whether each acknowledges the facility and cites the grant. For an e-mail
                     blast. Rewritten on every refresh (edit a copy).
                     Contacts are looked up only for these papers (data minimisation).
  search_misses.csv  confirmed papers the search did not flag, and why (to improve the rules).

Verdicts already given are always carried over (also for papers that left the list or are filed).
E-mail addresses live only in the facility's working-data folder (Drive), never in the repo.
"""
from collections.abc import Callable, Iterable
from pathlib import Path
import csv
import io
import os
import re
from concurrent.futures import ThreadPoolExecutor

from .config import load
from .config import data_root
from .sources import _norm_doi
from .sweep import cached_text, load_screened
from .text import matches_paper

VERDICTS = ["yes", "likely", "no"]
REASONS = {     # why staff decided; feeds `validation.feedback` (how to improve rules and ranking)
    "yes": ["acknowledges the facility", "facility instrument or staff named", "staff know the project",
            "authors confirmed", "other"],
    "likely": ["instrument matches, not credited", "imaging matches the facility", "other"],
    "no": ["no imaging", "imaging done elsewhere", "only an affiliation or name match",
           "review or no new data", "other"],
}
VALIDATE_COLUMNS = ["why", "doi", "link", "title", "journal", "acknowledges_facility", "evidence",
                    "priority", "embedding_rank", "verdict", "reason", "note"]
CONTACT_COLUMNS = ["name", "email", "status", "papers", "dois", "titles", "acknowledges_facility",
                   "grant_cited"]
MISSES_COLUMNS = ["doi", "link", "title", "why_missed", "priority", "category", "score_reasons"]
DECISION = ("verdict", "reason", "note")
TABLES = {"validate": VALIDATE_COLUMNS, "contacts": CONTACT_COLUMNS, "search_misses": MISSES_COLUMNS}
WHY_ACK = "new: acknowledges the facility"
WHY_INSTRUMENT = "new: facility instrument, no acknowledgement"
WHY_UNREAD = "new: Europe PMC match, no full text to check"
WHY_SIMILAR = "reads like facility papers"
WHY_EARLIER = "earlier verdict (no longer a candidate)"


def _ranked(year):
    """{doi: rank} from data/<year>/embedding_ranked.csv (written by `facility-pubs embed`)."""
    path = data_root() / str(year) / "embedding_ranked.csv"
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as f:
        return {r["doi"]: int(r["rank"]) for r in csv.DictReader(f) if r.get("rank", "").isdigit()}


def _verdicts(rows):
    """{doi: (verdict, reason, note)} from rows of an existing validate table. A verdict other
    than yes / likely / no is an error (never guessed)."""
    out = {}
    for r in rows or []:
        v, why, n = decision(r)
        if v and v not in VERDICTS:
            raise ValueError(f"{r.get('doi')}: verdict {v!r} is not one of {', '.join(VERDICTS)}")
        if r.get("doi") and (v or why or n):
            out[str(r["doi"]).strip().lower()] = (v, why, n)
    return out


def _paper_text(year, doi, title=""):
    """Full text from the year's sweep cache, else the confirmed-paper cache (which may fetch it
    once from Europe PMC / Crossref and keep it)."""
    from .embeddings import _known_text
    text = cached_text(year, doi)[0]
    return text if text and matches_paper(text, doi, title) else _known_text({"doi": doi, "year": year, "title": title})


def _default_contacts(year, workers=8):
    """contacts(dois) -> {doi: [{"name", "email"}]} from the full text and the Crossref
    author list (network: one Crossref request per paper)."""
    from .contacts import author_names, corresponding_contacts
    from .sources import crossref_work
    rows = {r["doi"]: r for r in load_screened(year)} if (data_root() / str(year) / "screened.jsonl").exists() else {}

    from .papers import load_papers
    titles = {**{p["doi"]: p.get("title") or "" for p in load_papers()},
              **{d: r["title"] for d, r in rows.items() if r.get("title")}}

    def one(doi):
        text = _paper_text(year, doi, titles.get(doi, ""))
        if not text:
            return doi, []
        authors = author_names(crossref_work(doi)) + list(rows.get(doi, {}).get("local_authors") or [])
        return doi, corresponding_contacts(text, authors)

    def contacts(dois):
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return dict(pool.map(one, sorted(set(dois))))
    return contacts


def build(year: int, previous: Iterable[dict] = (), top_n: int = 200,
          contacts: Callable[[list[str]], dict[str, list[dict]]] | None = None,
          confirmed: list[dict] | None = None,
          text: Callable[[str], str | None] | None = None) -> tuple[dict[str, list[dict]], str]:
    """({table: [row dicts]}, the new "yes" DOIs to file, one "doi year" per line) for `year`.

    previous: rows of the existing validate table (verdicts are carried over).
    text: function(doi) -> full text or None (default: _paper_text(year, doi)).
    contacts: function(dois) -> {doi: [{"name", "email"}]} (default: _default_contacts(year)).
    confirmed: [{doi, year, source, title, journal}] (default: the facility's papers)."""
    from .papers import load_papers
    from .validation import year_summary
    cfg = load()
    rows = {r["doi"]: r for r in load_screened(year)}
    if confirmed is None:
        confirmed = load_papers()
    conf = {p["doi"]: p for p in confirmed if int(p["year"]) == int(year)}
    all_confirmed = {p["doi"] for p in confirmed}
    previous = list(previous or [])
    kept = _verdicts(previous)
    text = text or (lambda d: _paper_text(year, d, (rows.get(d) or {}).get("title") or conf.get(d, {}).get("title") or ""))
    summary = year_summary(year) if rows else {"new_report": [], "new_check": [], "missed": {}}
    flagged = {d for d, r in rows.items() if r.get("priority") in ("report", "check")}
    ranked = _ranked(year)
    by_rank = lambda ds: sorted(ds, key=lambda d: (ranked.get(d, 10**9), d))

    # most likely first: acknowledged, then instrument evidence, then the check list by rank
    cand = [(WHY_ACK, d) for d in by_rank(summary["new_report"]) if d not in all_confirmed]
    check = [d for d in by_rank(summary["new_check"]) if d not in all_confirmed]
    groups = {d: WHY_ACK if rows[d].get("acknowledgement") else WHY_INSTRUMENT if rows[d].get("has_text") else
              WHY_UNREAD for d in check}
    cand += [(why, d) for why in (WHY_ACK, WHY_INSTRUMENT, WHY_UNREAD) for d in check if groups[d] == why]
    similar = [d for d in by_rank(ranked) if d not in all_confirmed and d not in flagged]
    cand += [(f"{WHY_SIMILAR} (rank {ranked[d]})", d) for d in similar[:top_n]]
    listed = {d for _, d in cand}
    before = {(r.get("doi") or "").strip().lower(): r for r in previous or []}
    for d in sorted((set(kept) & set(before)) - listed):
        if d not in all_confirmed:
            cand.append((WHY_EARLIER, d))
        elif kept[d][0]:      # filed since: the decision still tells how well the search works
            cand.append((before[d].get("why") or WHY_EARLIER, d))
            ranked.setdefault(d, before[d].get("embedding_rank") or "")

    validated = {d: v for d, (v, _, _) in kept.items() if v in ("yes", "likely") and d not in all_confirmed}
    contacts = contacts or _default_contacts(year)
    who = contacts(list(conf) + list(validated))      # contacts only for facility papers
    grants = [g for g in cfg.raw.get("europepmc_grant_numbers") or []]
    grant_rx = re.compile(r"\b(" + "|".join(map(re.escape, grants)) + r")\b") if grants else None

    from .text import normalise

    def ack(d):
        r = rows.get(d)
        if r and r.get("has_text"):
            return "yes" if r.get("acknowledgement") else "no"
        t = text(d)                                   # a confirmed paper outside the sweep
        if not t:
            return "unknown (no full text)"
        t = normalise(t)
        return "yes" if any(p.search(t) for p in cfg.acknowledgement) else "no"

    def grant(d):
        if not grant_rx:
            return ""
        t = text(d)
        if not t:
            return "unknown"
        return "yes" if grant_rx.search(t) else "no"

    validate = []
    for why, d in cand:
        r = rows.get(d, {})
        evidence = " | ".join(list(r.get("score_reasons") or []) + list(r.get("acknowledgement") or [])
                              + list(r.get("evidence") or []))[:1500]
        v, reason, n = kept.get(d, ("", "", ""))
        validate.append({"why": why, "doi": d, "link": f"https://doi.org/{d}", "title": r.get("title", ""),
                         "journal": r.get("journal", ""), "acknowledges_facility": ack(d),
                         "evidence": evidence, "priority": r.get("priority", ""),
                         "embedding_rank": ranked.get(d, ""), "verdict": v, "reason": reason, "note": n})

    facility_papers = []
    for d in sorted(set(conf) | set(validated)):
        p, r = conf.get(d, {}), rows.get(d, {})
        facility_papers.append({"doi": d, "title": p.get("title") or r.get("title", ""),
                                "status": "likely" if validated.get(d) == "likely" else "confirmed",
                                "acknowledges_facility": ack(d), "grant_cited": grant(d),
                                "contacts": who.get(d, [])})

    misses = [{"doi": d, "link": f"https://doi.org/{d}", "title": (conf.get(d) or rows.get(d) or {}).get("title", ""),
               "why_missed": why, "priority": rows.get(d, {}).get("priority", ""),
               "category": rows.get(d, {}).get("category", ""),
               "score_reasons": "; ".join(rows.get(d, {}).get("score_reasons") or [])}
              for d, why in sorted(summary["missed"].items())]

    to_file = "\n".join(f"{d} {year}" for d, v in sorted(validated.items()) if v == "yes")
    return {"validate": validate, "contacts": contact_rows(facility_papers), "search_misses": misses}, to_file


def contact_rows(facility_papers: list[dict]) -> list[dict]:
    """One row per e-mail address (an author of several papers is written to once), with that
    address's papers; a paper without any address found gets a row with an empty e-mail, for
    staff to fill in. status: "confirmed" when one of the papers is, else "likely"."""
    by_email, out = {}, []
    for p in facility_papers:
        found = [c for c in p["contacts"] if c.get("email")]
        if not found:
            out.append({"name": "", "email": "", "status": p["status"], "papers": 1, "dois": p["doi"],
                        "titles": p["title"], "acknowledges_facility": p["acknowledges_facility"],
                        "grant_cited": p["grant_cited"]})
        for c in found:
            e = by_email.setdefault(c["email"].lower(), {"name": "", "email": c["email"], "papers": []})
            e["name"] = e["name"] or c.get("name", "")
            e["papers"].append(p)
    for e in sorted(by_email.values(), key=lambda e: e["email"].lower()):
        ps = e["papers"]
        out.append({"name": e["name"], "email": e["email"],
                    "status": "confirmed" if any(p["status"] == "confirmed" for p in ps) else "likely",
                    "papers": len(ps), **{k: "; ".join(p[f] for p in ps) for k, f in
                                          (("dois", "doi"), ("titles", "title"),
                                           ("acknowledges_facility", "acknowledges_facility"),
                                           ("grant_cited", "grant_cited"))}})
    return sorted(out, key=lambda r: (r["email"] == "", r["status"] != "confirmed", r["email"].lower()))


def table_path(year: int, name: str) -> Path:
    """<data>/<year>/<name>.csv (name: validate, contacts or search_misses)."""
    if name not in TABLES:
        raise ValueError(f"unknown table {name!r}: one of {', '.join(TABLES)}")
    return data_root() / str(year) / f"{name}.csv"


def _write(path: Path, columns: list[str], rows: list[dict]) -> None:
    """Atomic: a reader (or a crash) never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".csv.tmp")
    with tmp.open("w", newline="", encoding="utf-8-sig") as f:      # the mark makes Excel read ä and ö
        w = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    try:
        os.replace(tmp, path)
    except PermissionError:       # Windows: a file open in Excel cannot be replaced
        raise PermissionError(f"cannot write {path}: close it in Excel (or any other program) and try again") from None


def write_tables(year: int, tables: dict[str, list[dict]]) -> list[Path]:
    """Write the tables of `year` (build's first value); returns the paths."""
    paths = []
    for name, rows in tables.items():
        _write(table_path(year, name), TABLES[name], rows)
        paths.append(table_path(year, name))
    return paths


def read_validate(year: int) -> list[dict]:
    """Rows of the year's validate.csv ([] before the first `build`). Excel may have saved it with
    semicolons or tabs. A file whose papers and verdicts cannot be read is an error: taken for an
    empty one, the next refresh would erase every verdict."""
    path = table_path(year, "validate")
    if not path.exists():
        return []
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(f"{path} is not saved as UTF-8: save it in Excel as 'CSV UTF-8'") from None
    for delimiter in ",;\t":
        rows = csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter)
        names = rows.fieldnames or []
        if {"doi", "verdict"} <= set(names) and not any(";" in n for n in names):
            rows = [r for r in rows if any(r.values())]
            for r in rows:      # e.g. Excel put each line into one cell
                doi = _norm_doi(r["doi"])
                if None in r or not doi:
                    raise ValueError(f"{path}: the columns of a line are mixed up ({str(next(iter(r.values())))[:60]!r}). "
                                     "Restore an earlier version of the file, and open it in Excel with "
                                     "Data > From Text/CSV (nothing was changed)")
                r.update({k: v or "" for k, v in r.items()}, doi=doi)      # Excel leaves out empty last cells
            return _one_row_per_paper(rows, path)
    raise ValueError(f"{path} has no 'doi' and 'verdict' columns, or they are mixed up: restore its first line, or an earlier version of "
                     "the file (nothing was changed)")


def _one_row_per_paper(rows, path):
    """A paper listed twice (a pasted line) keeps its decision, whichever row holds it."""
    out = {}
    for r in rows:
        first = out.setdefault(r["doi"], r)
        verdicts = {decision(x)[0] for x in (first, r)} - {""}
        if len(verdicts) > 1:
            raise ValueError(f"{path}: {r['doi']} is listed twice, with the verdicts {' and '.join(sorted(verdicts))}. "
                             "Delete one of the two lines (nothing was changed)")
        for k in DECISION:
            first[k] = (first.get(k) or "").strip() or r.get(k) or ""
    return list(out.values())


def keep_latest(rows: list[dict], latest: list[dict]) -> list[dict]:
    """`rows` (a new validate table) with the decisions of `latest` (the file as it is now), so that
    those saved while the table was being made are kept."""
    now = {(r.get("doi") or "").strip().lower(): r for r in latest}
    out = []
    for r in rows:
        new = now.pop(r["doi"], None)
        out.append({**r, **{k: new.get(k) or "" for k in DECISION}} if new else r)
    return out + [r for d, r in now.items() if d and str(r.get("verdict") or "").strip()]


def set_verdict(year: int, doi: str, verdict: str, reason: str = "", note: str = "",
                shown: dict | None = None) -> None:
    """Record one decision in validate.csv (re-read first, so decisions saved meanwhile from
    another session are kept). verdict "" clears it. shown: the row the decision was based on; when
    somebody decided this paper since, it is an error and their decision stays."""
    verdict = verdict.strip().lower()
    if verdict and verdict not in VERDICTS:
        raise ValueError(f"verdict {verdict!r} is not one of {', '.join(VERDICTS)}")
    rows = read_validate(year)
    hit = [r for r in rows if r.get("doi", "").strip().lower() == doi.strip().lower()]
    if not hit:
        raise ValueError(f"{doi} is not in {table_path(year, 'validate')}")
    if shown is not None and decision(hit[0]) != decision(shown):
        v, why, n = decision(hit[0])
        raise ValueError(f"decided by somebody else meanwhile: {v or 'no verdict'} {why} {n}".strip()
                         + ". Theirs is kept; 'skip' goes on")
    hit[0].update(verdict=verdict, reason=reason, note=note)
    _write(table_path(year, "validate"), VALIDATE_COLUMNS, rows)


def decision(row: dict) -> tuple[str, ...]:
    """(verdict, reason, note) of a row of validate.csv."""
    v, why, n = (str(row.get(k) or "").strip() for k in DECISION)
    return v.lower(), why, n


def decisions(years: Iterable[int]) -> list[dict]:
    """Every decision of `years`: [{year, doi, why, embedding_rank, verdict, reason, note}]."""
    out = []
    for y in years:
        for r in read_validate(y):
            v = str(r.get("verdict") or "").strip().lower()
            if v:
                out.append({"year": int(y), "doi": r["doi"].strip().lower(), "why": r.get("why") or "",
                            "embedding_rank": r.get("embedding_rank", ""), "verdict": v,
                            "reason": r.get("reason", ""), "note": r.get("note", "")})
    return out
