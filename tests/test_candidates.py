from facility_pubs import candidates


def test_institutional_universe_science_gate_is_configurable(monkeypatch):
    monkeypatch.setattr(
        candidates.sources,
        "utupub_items",
        lambda year, **kw: [{
            "doi": "10.1000/x",
            "title": "Interdisciplinary paper",
            "year": year,
            "fields": ["6"],
            "local_authors": ["Example, Erik"],
        }],
    )
    monkeypatch.setattr(candidates.sources, "abo_items", lambda year, **kw: {})
    monkeypatch.setattr(candidates.sources, "openalex_items", lambda *args, **kw: [])
    # default: humanities-only item (field 6) is skipped (2025: 993 such papers, 0 AIC leads)
    assert "10.1000/x" not in candidates.institutional_universe(2025)
    # institutional_fields: all
    assert "10.1000/x" in candidates.institutional_universe(2025, science_only=False)


OPENALEX = {"name": "openalex", "adapter": "openalex", "institutions": ["0local"]}


def test_an_optional_source_that_fails_is_reported_and_the_others_are_used(monkeypatch):
    import pytest

    def blocked(year, **kw):
        raise RuntimeError("browser check")
    monkeypatch.setattr(candidates.sources, "utupub_items", blocked)
    monkeypatch.setattr(candidates.sources, "openalex_items", lambda *a, **k: [{"doi": "10.1000/x", "title": "T"}])
    repo = {"name": "repo", "adapter": "dspace7", "optional": True}
    failed = {}
    papers = candidates.institutional_universe(2024, institutional_sources=[repo, OPENALEX], failed=failed)
    assert papers["10.1000/x"]["sources"] == ["openalex"] and failed == {"repo": "browser check"}
    with pytest.raises(RuntimeError):                      # nothing left to use
        candidates.institutional_universe(2024, institutional_sources=[repo], failed={})
    with pytest.raises(RuntimeError):                      # not marked optional
        candidates.institutional_universe(2024, institutional_sources=[{**repo, "optional": False}, OPENALEX], failed={})
