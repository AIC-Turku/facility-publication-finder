"""Year sweep: collect candidates from UTUPub, ÅA and Europe PMC, fetch full
text, screen, and append one JSON line per paper to data/<year>/screened.jsonl.

Re-running skips DOIs already in that file, so an interrupted run (e.g. a
Colab disconnect) resumes where it stopped.
"""
import gzip
import hashlib
import json
import os
import sys
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import sources
from . import candidates, http
from .config import data_root, load, private_root
from .bookings import load_bookings, load_staff
from .screen import screen
from .fulltext import MIN_WEB_PAGE_CHARS, resolve_text
from .text import matches_paper



def _log(*a):
    print(*a, file=sys.stderr, flush=True)


def replace_file(path, write):
    """Write through a temporary file, then rename: an interrupted save never leaves a
    truncated file behind (on Drive a Colab disconnect mid-save is common)."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    with open(tmp, "wb") as f:
        write(f)
    os.replace(tmp, path)


def _read_rows(path):
    """Rows of a JSON-lines file. A broken last line (a disconnect mid-write) is ignored: that
    paper is simply screened again. A broken line anywhere else is an error."""
    lines = [(n, s) for n, s in enumerate(Path(path).read_bytes().split(b"\n"), 1) if s.strip()]
    rows = []
    for n, line in lines:
        try:
            rows.append(json.loads(line))
        except ValueError:
            if n == lines[-1][0]:
                break
            raise ValueError(f"{path}, line {n} is damaged: delete that line (the paper is screened "
                             f"again by the next sweep)") from None
    return rows


def _repair_tail(path):
    """Make an interrupted JSON-lines file safe to append to: drop a partial last line."""
    if not path.exists():
        return
    data = path.read_bytes()
    head, _, tail = data.rpartition(b"\n")
    if not tail:
        return
    try:
        json.loads(tail)
        fixed = data + b"\n"
    except ValueError:
        fixed = head + b"\n" if head else b""
    replace_file(path, lambda f: f.write(fixed))


def collect(year, cfg):
    """Complete local DOI universe plus global acknowledgement/funding leads."""
    science_only = cfg.raw.get("institutional_fields", "science") != "all"
    failed = {}
    papers = candidates.institutional_universe(year, science_only=science_only,
                                               institutional_sources=cfg.institutional_sources, failed=failed)
    for name, why in failed.items():
        _log(f"WARNING: {name} was NOT read, the other sources are used. {why}")
    if failed and (data_root() / str(year) / "screened.jsonl").exists():
        # keep what earlier runs found through the source that is unavailable today
        earlier = [r for r in load_screened(year) if set(failed) & set(r.get("sources") or [])]
        for r in earlier:
            for name in r["sources"]:
                candidates.merge_candidate(papers, {k: r.get(k) for k in ("doi", *META_KEYS)}, name)
        _log(f"  {len(earlier)} papers kept from the earlier harvest")
    _log(f"Institutional {year}: {len(papers)} DOI records ({' + '.join(sorted(cfg.local_sources))}; "
         f"{'science fields only' if science_only else 'all fields'})")

    epmc = sources.europepmc_ack_search(
        year,
        cfg.raw["europepmc_search_terms"],
        cfg.raw.get("europepmc_grant_numbers", ()),
    )
    _log(f"Europe PMC acknowledgement search {year}: {len(epmc)} papers")
    named = sources.europepmc_fulltext_search(
        year, cfg.raw.get("europepmc_affiliations", ()), cfg.raw.get("europepmc_fulltext_terms", ()))
    _log(f"Europe PMC full-text search {year}: {len(named)} papers")
    for source, hits in (("europepmc_ack", epmc), ("europepmc_text", named)):
        for hit in hits:
            candidates.merge_candidate(papers, hit, source)
            for key in ("pmcid", "epmc_id", "open_access"):
                if hit.get(key) is not None:
                    papers[hit["doi"]][key] = hit[key]
    return papers

def _cache_path(year, doi):
    return data_root() / "cache" / str(year) / (hashlib.sha1(doi.encode()).hexdigest() + ".txt.gz")


def _cache_meta_path(year, doi):
    return data_root() / "cache" / str(year) / (hashlib.sha1(doi.encode()).hexdigest() + ".meta.json")


def cached_text_metadata(year, doi):
    """Structured provenance for cached text, or {} for legacy/no metadata."""
    path = _cache_meta_path(year, doi)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def cached_text(year: int | str, doi: str) -> tuple[str | None, str | None]:
    """(text, source) from the local full-text cache, or (None, None) when it is missing or
    damaged (an interrupted write): the next sweep then fetches it again."""
    path = _cache_path(year, doi)
    if not path.exists():
        return None, None
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            src, _, text = f.read().partition("\n")
    except (EOFError, gzip.BadGzipFile, zlib.error, UnicodeDecodeError):
        return None, None
    meta = cached_text_metadata(year, doi)
    return text, meta.get("source") or src


def _store(year, doi, text, src, metadata=None):
    """Cache text plus structured source provenance.

    The gzip format remains backward compatible; the JSON sidecar carries richer
    metadata for new cache entries.
    """
    path = _cache_path(year, doi)
    meta_path = _cache_meta_path(year, doi)
    path.parent.mkdir(parents=True, exist_ok=True)
    replace_file(path, lambda f: f.write(gzip.compress(f"{src}\n{text}".encode("utf-8", "replace"))))
    meta = {"source": src, **(metadata or {})}
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")


def cache_is_reusable(year, doi):
    """Whether cached text is suitable to skip retrieval on a future sweep."""
    text, source = cached_text(year, doi)
    if not text:
        return False
    meta = cached_text_metadata(year, doi)
    if source in ("crossref_fulltext", "openalex_oa") and len(text) < MIN_WEB_PAGE_CHARS:
        return False      # perhaps only an abstract page: look again (this text is kept if nothing is found)
    scope = meta.get("scope")
    if scope == "partial":
        return False
    from .text import validate_article_text
    accepted, _, _ = validate_article_text(text)
    if not accepted:
        return False
    if scope == "full":
        return True
    # Legacy entries have no scope. Only sources that historically represented
    # complete article text are trusted as reusable.
    return source in {
        "utupub",
        "abo",
        "europepmc",
        "crossref_fulltext",
        "openalex_oa",
    }


def completed_dois(path, year=None):
    """DOIs with usable reusable full text.

    Rows without text are intentionally *not* considered complete. Repository
    deposits often appear months after publication, so a later sweep must retry
    them rather than permanently freezing the first failed fetch.
    """
    path = Path(path)
    if not path.exists():
        return set()
    latest = {row["doi"]: row for row in _read_rows(path)}
    complete = {doi for doi, row in latest.items() if row.get("has_text")}
    if year is None:
        return complete
    return {doi for doi in complete if cache_is_reusable(year, doi)}


def run(year: int, config_path: Path | None = None, workers: int = 4, limit: int | None = None,
        openalex_api_key: str | None = None) -> None:
    http.reset_circuit_breaker()
    cfg = load(config_path) if config_path else load()
    out_dir = data_root() / str(year)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "screened.jsonl"
    done = completed_dois(out, year=year)
    papers = collect(year, cfg)
    todo = [p for d, p in sorted(papers.items()) if d not in done][:limit]
    _log(f"{len(papers)} candidate DOIs, {len(done)} complete, {len(todo)} to fetch/screen")
    # the year's DOI universe: rows outside it (e.g. junk DOIs from older parsers) are ignored
    (out_dir / "universe.json").write_text(json.dumps(sorted(papers), indent=0), encoding="utf-8")
    previous = {r["doi"]: r for r in load_screened(year)} if out.exists() else {}

    history = _acknowledging_authors(exclude_year=year)
    private = {"bookings": load_bookings(), "staff": load_staff()}

    def work(p):
        try:
            return _work(p)
        except Exception as exc:  # one bad record must not abort the whole sweep
            _log(f"  error on {p.get('doi')}: {type(exc).__name__}: {exc}")
            return None

    def _work(p):
        cached, cached_src = cached_text(year, p["doi"])
        if cached is not None and not matches_paper(cached, p["doi"], p.get("title")):
            cached = None     # another paper's text: look for the right one
        text, src = (cached, cached_src) if cached is not None and cache_is_reusable(year, p["doi"]) \
            else (None, None)
        if text is None:
            result = resolve_text(p, openalex_api_key=openalex_api_key)
            text, src = result.text, result.source
            if not text and cached:  # a failed re-fetch falls back to what we already had
                text, src = cached, cached_src
            if not text and previous.get(p["doi"], {}).get("has_text"):
                return None  # never replace a screened row that had text with a "no text" row
            if text:
                _store(
                    year,
                    p["doi"],
                    text,
                    src,
                    metadata={
                        "url": result.url,
                        "license": result.license,
                        "version": result.version,
                    },
                )
        row = {k: p.get(k) for k in ("doi", "title", "journal", "year", "type", "fields",
                                     "local_authors", "units", "sources")}
        row["text_source"] = src
        row.update(screen(text, cfg, local=bool(cfg.local_sources & set(p["sources"])),
                          meta={**row, "history": history, **private}))
        return row

    side = private_dir(year) / "scores.jsonl"
    for path in (out, side):
        _repair_tail(path)
    with ThreadPoolExecutor(workers) as ex, out.open("a", encoding="utf-8") as f, \
            side.open("a", encoding="utf-8") as fp:
        for n, row in enumerate(ex.map(work, todo), 1):
            if row is None:
                continue
            row, priv = _split_private(row)
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            fp.write(json.dumps(priv or {"doi": row["doi"]}, ensure_ascii=False) + "\n")
            fp.flush()
            if n % 100 == 0:
                _log(f"  screened {n}/{len(todo)}")
    for host, n in sorted(http.unanswered().items()):
        if host in _source_hosts(cfg):
            _log(f"WARNING: {host} failed for {n} requests. Papers may lack their text for that reason: "
                 f"run this year again later, it only looks for the missing ones.")
    # re-apply the rules to every cached paper with today's repository metadata
    # (author lists, units and field codes change after the first harvest)
    rescreen(year, config_path=config_path, fresh=papers)
    return out


def _source_hosts(cfg):
    """The servers most texts come from (publishers' own sites often refuse programs, which is normal)."""
    own = [s.get("base_url") for s in cfg.institutional_sources]
    return {http._host(u) for u in (*own, sources.UTUPUB, sources.ABO_OAI, sources.EPMC, sources.CROSSREF) if u}


def private_dir(year: int) -> Path:
    """Folder for anything derived from private inputs: next to the private inputs themselves
    ($PUBS_PRIVATE, the temporary Colab disk in the notebooks; private/ otherwise), never in
    the working-data folder in Drive."""
    d = private_root() / "derived" / str(year)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _split_private(row):
    """Remove the private-input part of a screened row (never goes to screened.jsonl)."""
    private = row.pop("private", None)
    return row, ({"doi": row["doi"], **private} if private else None)


def load_private(year):
    """{doi: {"score", "priority", "reasons"}} from the private sidecar, or {}."""
    path = private_dir(year) / "scores.jsonl"
    return {r["doi"]: r for r in _read_rows(path)} if path.exists() else {}


def _acknowledging_authors(exclude_year):
    """UTU authors of acknowledging papers in every other screened year."""
    names = set()
    for f in data_root().glob("*/screened.jsonl"):
        if f.parent.name == str(exclude_year):
            continue
        for r in _read_rows(f):
            if r.get("category") == "A":
                names.update(sources.clean_authors(r.get("local_authors")))
    return names


META_KEYS = ("title", "journal", "year", "type", "fields", "local_authors", "units", "sources")


def _rescreen_one(args):
    year, r, config_path, history, private, fresh = args
    if fresh:
        r = {**r, **{k: fresh[k] for k in META_KEYS if fresh.get(k)}}
    cfg = load(config_path) if config_path else load()
    text, _ = cached_text(year, r["doi"])
    if text is None:
        return r, False
    if not matches_paper(text, r["doi"], (fresh or {}).get("title") or r.get("title")):
        text = ""  # cached text belongs to another paper: screen as "no usable text"
    keep = ("doi", "title", "journal", "year", "type", "fields", "local_authors", "units",
            "sources", "text_source")
    base = {k: r.get(k) for k in keep}
    base["local_authors"] = sources.clean_authors(base.get("local_authors"))
    local = bool(cfg.local_sources & set(r.get("sources") or []))
    return {**base, **screen(text, cfg, local=local,
                             meta={**base, "history": history, **private})}, True


def rescreen(year: int, config_path: Path | None = None, processes: int | None = None,
             fresh: dict | None = None) -> None:
    """Re-apply the rules to every paper using cached full text (no downloads).

    Papers whose text is not cached keep their previous result.
    """
    from multiprocessing import Pool
    path = data_root() / str(year) / "screened.jsonl"
    rows = load_screened(year)
    history = _acknowledging_authors(exclude_year=year)
    private = {"bookings": load_bookings(), "staff": load_staff()}
    with Pool(processes) as pool:
        res = pool.map(_rescreen_one,
                       [(year, r, config_path, history, private, (fresh or {}).get(r["doi"]))
                        for r in rows], chunksize=20)
    n = sum(ok for _, ok in res)
    old_private = load_private(year)
    split = [_split_private(dict(r)) if ok else (dict(r), old_private.get(r["doi"]))
             for r, ok in res]  # rows without cached text keep their previous private entry
    for target, items in ((path, [r for r, _ in split]),
                          (private_dir(year) / "scores.jsonl", [p for _, p in split if p])):
        body = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in items).encode("utf-8")
        replace_file(target, lambda f, body=body: f.write(body))
    _log(f"re-screened {n}/{len(rows)} papers from the cache")
    return path


def load_screened(year: int) -> list[dict]:
    """Current screened rows for a year.

    * Later rows win, except that a row without text never replaces one with text.
    * When a DOI universe snapshot exists (written by `sweep`), rows outside it are
      dropped (stale DOIs from older harvests or parsers).
    """
    path = data_root() / str(year) / "screened.jsonl"
    rows = {}
    for r in _read_rows(path):
        old = rows.get(r["doi"])
        if old and old.get("has_text") and not r.get("has_text"):
            continue
        rows[r["doi"]] = r
    universe = data_root() / str(year) / "universe.json"
    if universe.exists():
        keep = set(json.loads(universe.read_text(encoding="utf-8")))
        rows = {d: r for d, r in rows.items() if d in keep}
    return list(rows.values())
