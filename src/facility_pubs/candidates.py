"""Build and merge institutional publication candidate sets."""
from __future__ import annotations

import os

from . import sources


def merge_candidate(target, incoming, source):
    doi = sources._norm_doi(incoming.get("doi"))
    if not doi:
        return
    row = target.setdefault(doi, {"doi": doi, "sources": []})
    if source not in row["sources"]:
        row["sources"].append(source)
    for key, value in incoming.items():
        if key in ("doi", "sources"):
            continue
        if value and not row.get(key):
            row[key] = value


def institutional_universe(year, science_only=True, institutional_sources=None, failed=None):
    """DOI-bearing records of the year from the facility's institutional sources
    (facility.yaml `institutional_sources`; default: UTUPub and Åbo Akademi).

    science_only keeps DSpace items in field-of-science groups 1-4 (or without a field
    code) for sources with `science_fields_only`. Measured on 2025 (UTUPub): the 993 excluded
    papers held 0 AIC leads, and screening them costs ~30 % more downloads. Set
    `institutional_fields: all` in facility.yaml to include everything.

    A source marked `optional: true` that cannot be read is reported in `failed` ({name: why})
    and the others are used; without a `failed` dict, or for any other source, it is an error.
    """
    if institutional_sources is None:
        from .config import load
        institutional_sources = load().institutional_sources
    if not institutional_sources:
        raise ValueError("facility.yaml has no institutional_sources: the candidate backbone is empty")
    papers = {}
    for src in institutional_sources:
        try:
            for item in _source_items(src, year, science_only):
                merge_candidate(papers, item, src["name"])
        except RuntimeError as exc:
            if not src.get("optional") or failed is None:
                raise
            failed[src["name"]] = str(exc)
    if failed and len(failed) == len(institutional_sources):
        raise RuntimeError("no institutional source could be read: " + "; ".join(failed.values()))
    return papers


def _source_items(src, year, science_only):
    """The candidate rows of one institutional source."""
    name, adapter = src["name"], src.get("adapter")
    gate = science_only and src.get("science_fields_only", False)
    if adapter == "dspace7":
        kw = {k: src[k] for k in ("base_url", "query") if src.get(k)}
        if src.get("doi_fields"):
            kw["doi_fields"] = tuple(src["doi_fields"])
        return [item for item in sources.utupub_items(year, **kw)
                if item.get("doi") and (not gate or sources.is_science(item))]
    if adapter == "pure_oai":
        kw = {k2: src[k] for k, k2 in (("base_url", "base_url"), ("set", "set_spec"),
                                       ("file_prefix", "file_prefix")) if src.get(k)}
        return [{"doi": doi, "title": item.get("title", ""), "year": year,
                 "abo_files": item.get("files") or [], "authors": item.get("authors") or []}
                for doi, item in sources.abo_items(year, **kw).items()]
    if adapter == "openalex":
        if not src.get("institutions"):
            raise ValueError(f"institutional source {name!r}: list the ROR ids under `institutions`")
        return sources.openalex_items(year, src["institutions"], science_only=gate,
                                      skip_hosts=tuple(src.get("skip_hosts") or ()),
                                      api_key=os.getenv("OPENALEX_API_KEY"))
    raise ValueError(f"institutional source {name!r}: unknown adapter {adapter!r} "
                     f"(dspace7, pure_oai or openalex; add one in sources.py)")
