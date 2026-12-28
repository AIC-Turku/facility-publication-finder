"""Tests for sweep refresh semantics."""
import json

from facility_pubs import sweep
from facility_pubs.sweep import completed_dois


def test_no_text_rows_are_retried(tmp_path):
    path = tmp_path / "screened.jsonl"
    rows = [
        {"doi": "10.1000/complete", "has_text": True},
        {"doi": "10.1000/retry", "has_text": False, "category": "N"},
    ]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    assert completed_dois(path) == {"10.1000/complete"}


def test_latest_row_wins_for_refresh_state(tmp_path):
    path = tmp_path / "screened.jsonl"
    rows = [
        {"doi": "10.1000/x", "has_text": False},
        {"doi": "10.1000/x", "has_text": True},
    ]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    assert completed_dois(path) == {"10.1000/x"}


def test_cache_sidecar_preserves_provenance(monkeypatch, tmp_path):
    monkeypatch.setenv("PUBS_DATA", str(tmp_path))
    sweep._store(
        2025,
        "10.1000/x",
        "article text",
        "openalex_oa",
        metadata={
            "url": "https://example.org/x.pdf",
            "license": "cc-by",
            "version": "acceptedVersion",
            "quality": "high",
        },
    )
    text, source = sweep.cached_text(2025, "10.1000/x")
    meta = sweep.cached_text_metadata(2025, "10.1000/x")
    assert text == "article text"
    assert source == "openalex_oa"
    assert meta["url"] == "https://example.org/x.pdf"
    assert meta["license"] == "cc-by"
    assert meta["version"] == "acceptedVersion"
    assert meta["quality"] == "high"


def test_legacy_cache_without_sidecar_still_loads(monkeypatch, tmp_path):
    monkeypatch.setenv("PUBS_DATA", str(tmp_path))
    path = sweep._cache_path(2025, "10.1000/legacy")
    path.parent.mkdir(parents=True, exist_ok=True)
    import gzip
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        handle.write("utupub\nlegacy text")
    assert sweep.cached_text(2025, "10.1000/legacy") == ("legacy text", "utupub")
    assert sweep.cached_text_metadata(2025, "10.1000/legacy") == {}


def test_completed_dois_with_year_requires_reusable_cache(monkeypatch, tmp_path):
    monkeypatch.setenv("PUBS_DATA", str(tmp_path))
    screened = tmp_path / "2025" / "screened.jsonl"
    screened.parent.mkdir(parents=True, exist_ok=True)
    rows = [
        {"doi": "10.1000/full", "has_text": True},
        {"doi": "10.1000/partial", "has_text": True},
        {"doi": "10.1000/short", "has_text": True},
    ]
    screened.write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n",
        encoding="utf-8",
    )

    sweep._store(
        2025,
        "10.1000/full",
        ("Methods and results from a complete article. " * 400),
        "europepmc",
        metadata={"scope": "full", "quality": "high"},
    )
    sweep._store(
        2025,
        "10.1000/partial",
        ("Article preview text. " * 300),
        "publisher_html",
        metadata={"scope": "partial", "quality": "low"},
    )
    sweep._store(
        2025,
        "10.1000/short",
        "too short",
        "europepmc",
        metadata={"scope": "full", "quality": "high"},
    )

    assert sweep.completed_dois(screened, year=2025) == {"10.1000/full"}


def test_legacy_trusted_full_source_can_be_reused(monkeypatch, tmp_path):
    monkeypatch.setenv("PUBS_DATA", str(tmp_path))
    path = sweep._cache_path(2025, "10.1000/legacy-full")
    path.parent.mkdir(parents=True, exist_ok=True)
    import gzip
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        handle.write("utupub\n" + ("Full article methods and results. " * 400))
    assert sweep.cache_is_reusable(2025, "10.1000/legacy-full") is True


ARTICLE = ("Images were acquired on a Zeiss LSM880. We thank the Cell Imaging and Cytometry Core. "
           + "Cells were imaged by confocal microscopy. " * 80)


def _fake_run(monkeypatch, tmp_path, papers, resolve):
    """Run sweep.run offline: fixed candidate list, fake resolver, no network."""
    from facility_pubs.fulltext import TextResult
    monkeypatch.setenv("PUBS_DATA", str(tmp_path))
    monkeypatch.setattr(sweep, "collect", lambda year, cfg: {p["doi"]: dict(p) for p in papers})
    monkeypatch.setattr(sweep, "resolve_text", lambda p, **k: TextResult(*resolve(p)))
    monkeypatch.setattr(sweep, "load_bookings", lambda: {})
    monkeypatch.setattr(sweep, "load_staff", lambda: set())
    sweep.run(2025, workers=2)
    return {r["doi"]: r for r in sweep.load_screened(2025)}


def test_failed_refetch_never_replaces_a_good_row(monkeypatch, tmp_path):
    papers = [{"doi": "10.1000/a", "sources": ["utupub"]}]
    first = _fake_run(monkeypatch, tmp_path, papers, lambda p: (ARTICLE, "utupub"))
    assert first["10.1000/a"]["category"] == "A"
    for f in (tmp_path / "cache").rglob("*"):   # cache lost (e.g. fresh Colab without Drive)
        if f.is_file():
            f.unlink()
    second = _fake_run(monkeypatch, tmp_path, papers, lambda p: (None, None))
    assert second["10.1000/a"]["category"] == "A"


def test_one_failing_paper_does_not_abort_the_sweep(monkeypatch, tmp_path):
    papers = [{"doi": f"10.1000/p{i}", "sources": ["utupub"]} for i in range(6)]

    def resolve(p):
        if p["doi"] == "10.1000/p2":
            raise KeyError("_embedded")
        return ARTICLE, "utupub"

    rows = _fake_run(monkeypatch, tmp_path, papers, resolve)
    assert set(rows) == {f"10.1000/p{i}" for i in range(6)} - {"10.1000/p2"}


def test_rows_outside_the_universe_are_dropped(monkeypatch, tmp_path):
    papers = [{"doi": "10.1000/keep", "sources": ["utupub"]}]
    (tmp_path / "2025").mkdir(parents=True)
    (tmp_path / "2025" / "screened.jsonl").write_text(
        json.dumps({"doi": "10.1000/stale&lt;br", "has_text": True, "category": "A"}) + "\n")
    rows = _fake_run(monkeypatch, tmp_path, papers, lambda p: (ARTICLE, "utupub"))
    assert set(rows) == {"10.1000/keep"}


def _row(doi, **extra):
    return json.dumps({"doi": doi, "has_text": True, "category": "A", "sources": ["utupub"], **extra})


def test_a_sweep_cut_off_mid_write_resumes(monkeypatch, tmp_path):
    papers = [{"doi": d, "sources": ["utupub"]} for d in ("10.1000/a", "10.1000/b")]
    out = tmp_path / "2025" / "screened.jsonl"
    out.parent.mkdir(parents=True)
    out.write_text(_row("10.1000/a") + "\n" + _row("10.1000/b")[:25])
    assert set(_fake_run(monkeypatch, tmp_path, papers, lambda p: (ARTICLE, "utupub"))) == {"10.1000/a", "10.1000/b"}
    assert all(json.loads(line) for line in out.read_text().splitlines())


def test_a_damaged_line_in_the_middle_is_an_error_not_a_silent_loss(tmp_path):
    import pytest
    path = tmp_path / "screened.jsonl"
    path.write_text(_row("10.1000/a")[:25] + "\n" + _row("10.1000/b") + "\n")
    with pytest.raises(ValueError, match="line 1 is damaged"):
        sweep._read_rows(path)


def test_a_truncated_cache_file_counts_as_missing(monkeypatch, tmp_path):
    monkeypatch.setenv("PUBS_DATA", str(tmp_path))
    sweep._store(2025, "10.1000/a", ARTICLE, "utupub")
    assert sweep.cached_text(2025, "10.1000/a") == (ARTICLE, "utupub")
    path = sweep._cache_path(2025, "10.1000/a")
    path.write_bytes(path.read_bytes()[:30])
    assert sweep.cached_text(2025, "10.1000/a") == (None, None)


def test_private_scores_are_read_from_where_they_are_written(monkeypatch, tmp_path):
    monkeypatch.setenv("PUBS_DATA", str(tmp_path))
    row = {"doi": "10.1000/a", "score": 7, "priority": "check", "reasons": ["+2 x"]}
    (sweep.private_dir(2025) / "scores.jsonl").write_text(json.dumps(row) + "\n")
    assert sweep.load_private(2025) == {"10.1000/a": row}


def test_papers_of_a_blocked_source_are_kept_from_the_earlier_harvest(monkeypatch, tmp_path):
    from facility_pubs.config import load
    monkeypatch.setenv("PUBS_DATA", str(tmp_path))
    (tmp_path / "2025").mkdir()
    (tmp_path / "2025" / "screened.jsonl").write_text(_row("10.1000/old", title="Old") + "\n")

    def universe(year, failed=None, **kw):
        failed["utupub"] = "browser check"
        return {"10.1000/new": {"doi": "10.1000/new", "sources": ["openalex"]}}
    monkeypatch.setattr(sweep.candidates, "institutional_universe", universe)
    monkeypatch.setattr(sweep.sources, "europepmc_ack_search", lambda *a, **k: [])
    monkeypatch.setattr(sweep.sources, "europepmc_fulltext_search", lambda *a, **k: [])
    papers = sweep.collect(2025, load())
    assert set(papers) == {"10.1000/old", "10.1000/new"}
    assert papers["10.1000/old"]["sources"] == ["utupub"] and papers["10.1000/old"]["title"] == "Old"


def test_a_cached_text_of_another_article_is_replaced(monkeypatch, tmp_path):
    monkeypatch.setenv("PUBS_DATA", str(tmp_path))
    title = "Synthetic lipid droplets regulate imaginary organelles"
    other = "The invented article about microscopy methods and fluorescent cells in detail. " * 40
    sweep._store(2025, "10.1000/x", other, "crossref_fulltext")
    monkeypatch.setattr(sweep, "collect", lambda year, cfg: {"10.1000/x": {"doi": "10.1000/x", "title": title,
                                                                           "sources": ["utupub"]}})
    found = [title + ". " + other]
    monkeypatch.setattr(sweep, "resolve_text", lambda p, **k: sweep.sources and type(
        "R", (), {"text": found[0], "source": "abo", "url": None, "license": None, "version": None})())
    sweep.run(2025)
    assert sweep.load_screened(2025)[0]["has_text"] and sweep.cached_text(2025, "10.1000/x") == (found[0], "abo")


def test_a_source_that_failed_during_the_run_is_reported(monkeypatch, tmp_path, capsys):
    from facility_pubs import http

    def resolve(p):
        http._note("https://www.utupub.fi/x", http.FetchResult(None, None, "", None, "timeout"))
        http._note("https://publisher.example/x", http.FetchResult(None, None, "", None, "timeout"))
        return None, None
    _fake_run(monkeypatch, tmp_path, [{"doi": "10.1000/a", "sources": ["utupub"]}], resolve)
    said = capsys.readouterr().err
    assert "www.utupub.fi failed for 1 requests" in said and "publisher.example" not in said
    http.reset_circuit_breaker()


def test_a_short_text_from_the_web_is_looked_up_again(monkeypatch, tmp_path):
    monkeypatch.setenv("PUBS_DATA", str(tmp_path))
    words = "The invented article about microscopy methods and fluorescent cells in detail. "
    sweep._store(2025, "10.1000/a", words * 50, "crossref_fulltext")
    sweep._store(2025, "10.1000/b", words * 200, "crossref_fulltext")
    sweep._store(2025, "10.1000/c", words * 50, "utupub")
    assert [sweep.cache_is_reusable(2025, f"10.1000/{x}") for x in "abc"] == [False, True, True]
