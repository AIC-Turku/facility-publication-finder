import pytest

import urllib.parse

from facility_pubs import sources


def test_abo_oai_xml_parser_handles_namespaces_and_escaping(monkeypatch):
    xml = """<?xml version="1.0" encoding="UTF-8"?>
<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"
         xmlns:dc="http://purl.org/dc/elements/1.1/"
         xmlns:oai_dc="http://www.openarchives.org/OAI/2.0/oai_dc/">
  <ListRecords>
    <record>
      <header><identifier>oai:pure.abo.fi:1</identifier></header>
      <metadata>
        <oai_dc:dc>
          <dc:title>A &amp; B microscopy paper</dc:title>
          <dc:creator>Example, Erik</dc:creator>
          <dc:identifier>https://doi.org/10.1000/ABC</dc:identifier>
          <dc:identifier>https://research.abo.fi/ws/files/123/article.pdf</dc:identifier>
        </oai_dc:dc>
      </metadata>
    </record>
    <resumptionToken></resumptionToken>
  </ListRecords>
</OAI-PMH>"""
    monkeypatch.setattr(sources, "fetch", lambda url, timeout=120: xml)
    rows = sources.abo_items(2025)
    assert rows == {
        "10.1000/abc": {
            "title": "A & B microscopy paper",
            "files": ["https://research.abo.fi/ws/files/123/article.pdf"],
            "authors": ["Example, Erik"],
        }
    }


def test_abo_oai_xml_parser_follows_resumption_token(monkeypatch):
    pages = [
        """<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"
                     xmlns:dc="http://purl.org/dc/elements/1.1/"
                     xmlns:oai_dc="http://www.openarchives.org/OAI/2.0/oai_dc/">
          <ListRecords>
            <record><metadata><oai_dc:dc>
              <dc:title>First</dc:title>
              <dc:identifier>10.1000/first</dc:identifier>
            </oai_dc:dc></metadata></record>
            <resumptionToken>next page</resumptionToken>
          </ListRecords>
        </OAI-PMH>""",
        """<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"
                     xmlns:dc="http://purl.org/dc/elements/1.1/"
                     xmlns:oai_dc="http://www.openarchives.org/OAI/2.0/oai_dc/">
          <ListRecords>
            <record><metadata><oai_dc:dc>
              <dc:title>Second</dc:title>
              <dc:identifier>10.1000/second</dc:identifier>
            </oai_dc:dc></metadata></record>
            <resumptionToken></resumptionToken>
          </ListRecords>
        </OAI-PMH>""",
    ]
    calls = []
    def fake(url, timeout=120):
        calls.append(url)
        return pages[len(calls) - 1]

    monkeypatch.setattr(sources, "fetch", fake)
    rows = sources.abo_items(2025)
    assert set(rows) == {"10.1000/first", "10.1000/second"}
    assert "resumptionToken=next%20page" in calls[1]


def test_abo_oai_ignores_doi_outside_identifier(monkeypatch):
    xml = """<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"
                     xmlns:dc="http://purl.org/dc/elements/1.1/"
                     xmlns:oai_dc="http://www.openarchives.org/OAI/2.0/oai_dc/">
      <ListRecords>
        <record><metadata><oai_dc:dc>
          <dc:title>Paper</dc:title>
          <dc:description>Previous work 10.1000/not-this-paper is discussed.</dc:description>
          <dc:identifier>https://doi.org/10.1000/actual</dc:identifier>
        </oai_dc:dc></metadata></record>
        <resumptionToken></resumptionToken>
      </ListRecords>
    </OAI-PMH>"""
    monkeypatch.setattr(sources, "fetch", lambda url, timeout=120: xml)
    rows = sources.abo_items(2025)
    assert set(rows) == {"10.1000/actual"}


def test_abo_text_detects_pdf_without_pdf_suffix(monkeypatch):
    monkeypatch.setattr(
        sources,
        "fetch",
        lambda url, binary=True: b"%PDF fake bytes",
    )
    monkeypatch.setattr(sources, "pdf_text", lambda data: "full article text")
    assert sources.abo_text(
        ["https://research.abo.fi/ws/files/12345/download"]
    ) == "full article text"


def test_europepmc_ack_search_respects_page_limit(monkeypatch):
    calls = []
    def fake(url, timeout=60):
        calls.append(url)
        page = len(calls)
        return {
            "resultList": {"result": [{
                "doi": f"10.1000/{page}",
                "title": f"Paper {page}",
                "journalTitle": "J",
            }]},
            "nextCursorMark": f"cursor-{page}",
        }

    monkeypatch.setattr(sources, "get_json", fake)
    rows = sources.europepmc_ack_search(
        2025,
        ["Advanced Imaging Core"],
        timeout=5,
        max_pages=2,
        page_size=1,
    )
    assert [row["doi"] for row in rows] == ["10.1000/1", "10.1000/2"]
    assert len(calls) == 2
    assert all("pageSize=1" in url for url in calls)
    assert all(row["discovery_truncated"] is True for row in rows)


def test_a_challenged_repository_says_what_to_do(monkeypatch):
    import pytest
    from facility_pubs.http import FetchResult
    monkeypatch.setattr(sources, "get_json", lambda url, **k: None)
    monkeypatch.setattr(sources, "fetch_result", lambda url, **k: FetchResult(None, 403, url, None, "bot_challenge"))
    with pytest.raises(RuntimeError, match="administrators"):
        sources.utupub_items(2024)


def test_fulltext_search_needs_a_local_affiliation_and_keeps_the_open_access_flag(monkeypatch):
    seen = []

    def fake(url, **kwargs):
        seen.append(urllib.parse.unquote_plus(url))
        return {"resultList": {"result": [
            {"doi": "10.1000/A", "title": "T", "pmcid": "PMC1", "isOpenAccess": "N"}]}}

    monkeypatch.setattr(sources, "get_json", fake)
    rows = sources.europepmc_fulltext_search(2024, ["Sometown"], ["Scope 1", "Example Core"])
    assert 'AFF:("Sometown") AND ("Scope 1" OR "Example Core") AND PUB_YEAR:2024' in seen[0]
    assert rows[0]["doi"] == "10.1000/a" and rows[0]["open_access"] is False
    assert sources.europepmc_fulltext_search(2024, [], ["Scope 1"]) == [] and len(seen) == 1


def test_openalex_rows_have_local_authors_units_and_open_pdfs(monkeypatch):
    import json
    from facility_pubs.http import FetchResult
    here = {"institutions": [{"ror": "https://ror.org/0local"}], "raw_affiliation_strings": ["Dept of Biomedicine"]}
    work = {"doi": "https://doi.org/10.1000/A", "title": "T", "type": "article",
            "primary_topic": {"domain": {"display_name": "Life Sciences"}},
            "authorships": [{**here, "author": {"display_name": "Anna Maria Example"}},
                            {"author": {"display_name": "Else Where"}, "institutions": []}],
            "locations": [{"is_oa": True, "pdf_url": "https://blocked.example.org/a.pdf"},
                          {"is_oa": True, "pdf_url": "https://open.example.org/a.pdf"}]}
    social = {**work, "doi": "https://doi.org/10.1000/b", "primary_topic": {"domain": {"display_name": "Social Sciences"}}}
    pages = []

    def fake(url, **kwargs):
        pages.append(url)
        body = {"meta": {"count": 101}, "results": [work] if "page=1" in url.split("&")[-1] else [social]}
        return FetchResult(json.dumps(body).encode(), 200, url, "application/json")
    monkeypatch.setattr(sources, "fetch_result", fake)
    rows = sources.openalex_items(2024, ["0local"], skip_hosts=("blocked.example.org",))
    assert len(pages) == 2 and [r["doi"] for r in rows] == ["10.1000/a"]
    assert rows[0]["local_authors"] == ["Example, Anna Maria"] and rows[0]["units"] == ["Dept of Biomedicine"]
    assert rows[0]["oa_pdfs"] == ["https://open.example.org/a.pdf"]


@pytest.mark.parametrize("answer", [{"errCode": 500}, {"resultList": None},
                                    {"hitCount": 3, "resultList": {"result": [{"doi": "10.1000/a"}]}}])
def test_a_partial_europe_pmc_listing_is_an_error(monkeypatch, answer):
    monkeypatch.setattr(sources, "get_json", lambda url, timeout: answer)
    with pytest.raises(RuntimeError, match="Europe PMC"):
        sources.europepmc_ack_search(2025, ["Invented Core"])


def test_an_oai_error_is_not_the_end_of_the_list(monkeypatch):
    answer = '<OAI-PMH><error code="{}">x</error></OAI-PMH>'
    monkeypatch.setattr(sources, "fetch", lambda url, timeout: answer.format("badResumptionToken"))
    with pytest.raises(RuntimeError, match="badResumptionToken"):
        sources.abo_items(2025)
    monkeypatch.setattr(sources, "fetch", lambda url, timeout: answer.format("noRecordsMatch"))
    assert sources.abo_items(2025) == {}


def _dspace(objects, pages):
    return {"_embedded": {"searchResult": {"_embedded": {"objects": objects}, "page": {"totalPages": pages}}}}


def test_an_unexpected_repository_answer_is_reported_as_one(monkeypatch):
    for answer in ({"error": "x"}, _dspace([None], 1), _dspace([], 2)):
        monkeypatch.setattr(sources, "get_json", lambda url, answer=answer: answer)
        with pytest.raises(RuntimeError, match="repository search"):      # so `optional: true` applies
            sources.utupub_items(2025)
    item = {"uuid": "u", "metadata": {"dc.identifier.doi": [{"value": "10.1000/a"}], "dc.okm.discipline": [
        {"value": " "}, {"value": None}, {"value": "3111 Biomedicine"}]}}
    monkeypatch.setattr(sources, "get_json", lambda url: _dspace([{"_embedded": {"indexableObject": item}}], 1))
    assert sources.utupub_items(2025)[0]["fields"] == ["3111"]


def test_cleaning_a_doi_twice_changes_nothing():
    assert sources._norm_doi("https://doi.org/10.1000/a/abstract/full") == "10.1000/a"


def test_an_empty_europe_pmc_answer_does_not_lose_the_paper(monkeypatch):
    monkeypatch.setattr(sources, "get_json", lambda url, timeout: {"resultList": None})
    assert sources.europepmc_lookup_doi("10.1000/a") is None


def test_europe_pmc_records_without_a_usable_doi_are_skipped(monkeypatch):
    monkeypatch.setattr(sources, "get_json", lambda url, timeout: {"hitCount": 2, "resultList": {"result": [
        {"doi": "unknown"}, {"doi": "10.1000/a/abstract/full"}]}})
    assert [r["doi"] for r in sources.europepmc_ack_search(2025, ["Invented Core"])] == ["10.1000/a"]


def test_a_year_without_a_list_has_no_papers(monkeypatch):
    """What Åbo Akademi answers for a year it has no set for (12/2026)."""
    monkeypatch.setattr(sources, "fetch", lambda url, timeout: '<OAI-PMH><error code="badArgument">The specified set '
                        'is either not supported or has been disabled!</error></OAI-PMH>')
    assert sources.abo_items(2031) == {}
