from facility_pubs import fulltext

ARTICLE = "The invented article about microscopy methods and fluorescent cells in detail. " * 40


def test_crossref_links_only_keep_textual_content(monkeypatch):
    monkeypatch.setattr(
        fulltext.sources,
        "crossref_work",
        lambda doi: {
            "link": [
                {"URL": "https://example.org/a.pdf", "content-type": "application/pdf"},
                {"URL": "https://example.org/a.xml", "content-type": "application/xml"},
                {"URL": "https://example.org/data.zip", "content-type": "application/zip"},
                {"URL": "https://example.org/similarity.pdf", "content-type": "application/pdf",
                 "intended-application": "similarity-checking"},
            ]
        },
    )
    links = fulltext.crossref_text_links("10.1000/x")
    assert [x["url"] for x in links] == [
        "https://example.org/a.pdf",
        "https://example.org/a.xml",
    ]


def test_openalex_oa_locations_require_open_pdf(monkeypatch):
    monkeypatch.setattr(
        fulltext,
        "openalex_record",
        lambda doi, api_key=None: {
            "locations": [
                {"pdf_url": "https://example.org/open.pdf", "is_oa": True,
                 "license": "cc-by", "version": "acceptedVersion"},
                {"pdf_url": "https://example.org/closed.pdf", "is_oa": False},
                {"landing_page_url": "https://example.org/no-pdf", "is_oa": True},
            ]
        },
    )
    rows = fulltext.openalex_oa_locations("10.1000/x")
    assert rows == [{
        "url": "https://example.org/open.pdf",
        "license": "cc-by",
        "version": "acceptedVersion",
        "landing_page_url": None,
    }]


def test_resolver_prefers_local_repository(monkeypatch):
    article = "Cells were imaged by confocal microscopy in this local repository text. " * 60
    monkeypatch.setattr(fulltext.sources, "utupub_text", lambda uuid, base=None, accept=None: article)
    monkeypatch.setattr(fulltext, "crossref_text_links", lambda doi: (_ for _ in ()).throw(
        AssertionError("Crossref should not be reached")
    ))
    result = fulltext.resolve_text({"doi": "10.1000/x", "utupub_uuid": "u1"})
    assert result.text == article
    assert result.source == "utupub"


def test_resolver_uses_crossref_before_openalex(monkeypatch):
    monkeypatch.setattr(fulltext.sources, "europepmc_lookup_doi", lambda doi: None)
    monkeypatch.setattr(
        fulltext,
        "crossref_text_links",
        lambda doi: [{"url": "https://publisher.example/full.xml"}],
    )
    monkeypatch.setattr(fulltext, "_download_text", lambda url: ARTICLE)
    monkeypatch.setattr(fulltext, "openalex_oa_locations", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("OpenAlex should not be reached")
    ))
    result = fulltext.resolve_text({"doi": "10.1000/x"})
    assert result.source == "crossref_fulltext"
    assert result.text == ARTICLE


def test_crossref_text_links_deduplicate_urls(monkeypatch):
    monkeypatch.setattr(
        fulltext.sources,
        "crossref_work",
        lambda doi: {
            "link": [
                {"URL": "https://example.org/a.pdf", "content-type": "application/pdf"},
                {"URL": "https://example.org/a.pdf", "content-type": "application/pdf"},
            ]
        },
    )
    rows = fulltext.crossref_text_links("10.1000/x")
    assert [row["url"] for row in rows] == ["https://example.org/a.pdf"]


def test_openalex_locations_are_deduplicated_and_version_ranked(monkeypatch):
    monkeypatch.setattr(
        fulltext,
        "openalex_record",
        lambda doi, api_key=None: {
            "locations": [
                {
                    "pdf_url": "https://example.org/preprint.pdf",
                    "is_oa": True,
                    "version": "submittedVersion",
                },
                {
                    "pdf_url": "https://example.org/published.pdf",
                    "is_oa": True,
                    "version": "publishedVersion",
                },
                {
                    "pdf_url": "https://example.org/published.pdf",
                    "is_oa": True,
                    "version": "publishedVersion",
                },
                {
                    "pdf_url": "https://example.org/accepted.pdf",
                    "is_oa": True,
                    "version": "acceptedVersion",
                },
            ]
        },
    )
    rows = fulltext.openalex_oa_locations("10.1000/x")
    assert [row["version"] for row in rows] == [
        "publishedVersion",
        "acceptedVersion",
        "submittedVersion",
    ]


def test_whitespace_repository_text_falls_through_to_abo(monkeypatch):
    """10.1016/j.matdes.2025.114920: UTUPub TEXT was 12 newlines, the ÅA PDF acknowledges AIC."""
    article = "The Cell Imaging and Cytometry Core is acknowledged for imaging support. " * 60
    monkeypatch.setattr(fulltext.sources, "utupub_text", lambda uuid, base=None, accept=None: "\n" * 12)
    monkeypatch.setattr(fulltext.sources, "abo_text", lambda files: article)
    result = fulltext.resolve_text({"doi": "10.1000/x", "utupub_uuid": "u1", "abo_files": ["f"]})
    assert result.source == "abo" and result.text == article


def test_preprint_full_text_via_europepmc_ppr_id(monkeypatch):
    """10.1101/2025.00.00.000009: acknowledges the CIC; Europe PMC serves it as PPR1017423."""
    article = "Imaging was performed at the Cell Imaging and Cytometry Core, Turku Bioscience Centre. " * 40
    monkeypatch.setattr(fulltext.sources, "europepmc_lookup_doi",
                        lambda doi: {"pmcid": None, "epmc_id": "PPR1017423"})
    monkeypatch.setattr(fulltext.sources, "europepmc_text",
                        lambda i: article if i == "PPR1017423" else None)
    monkeypatch.setattr(fulltext, "crossref_text_links", lambda doi: [])
    r = fulltext.resolve_text({"doi": "10.1101/2025.00.00.000009"})
    assert r.source == "europepmc" and r.text == article


def test_europe_pmc_is_not_asked_for_text_it_never_serves(monkeypatch):
    from facility_pubs import fulltext
    asked = []
    monkeypatch.setattr(fulltext.sources, "europepmc_text", lambda i: asked.append(i))
    monkeypatch.setattr(fulltext, "crossref_text_links", lambda doi: [])
    fulltext.resolve_text({"doi": "10.1000/a", "pmcid": "PMC1", "epmc_id": "PPR1", "open_access": False})
    assert asked == ["PPR1"]                       # the preprint is still tried
    fulltext.resolve_text({"doi": "10.1000/a", "pmcid": "PMC1"})
    assert asked == ["PPR1", "PMC1"]


def test_a_publisher_link_is_really_downloaded(monkeypatch):
    """Through the download function itself (once two functions shared its name: endless recursion)."""
    from facility_pubs import fulltext
    from facility_pubs.http import FetchResult
    page = "<html><body>doi 10.1000/a " + "We imaged cells on a confocal microscope. " * 300 + "</body></html>"
    monkeypatch.setattr(fulltext, "fetch_result", lambda url, **k: FetchResult(page.encode(), 200, url, "text/html"))
    monkeypatch.setattr(fulltext.sources, "europepmc_lookup_doi", lambda doi: None)
    monkeypatch.setattr(fulltext, "crossref_text_links", lambda doi: [{"url": "https://publisher.example.org/a"}])
    result = fulltext.resolve_text({"doi": "10.1000/a"})
    assert result.source == "crossref_fulltext" and "confocal microscope" in result.text


def test_the_text_of_another_article_is_never_taken(monkeypatch):
    """A wrong file was cached, and the right one was then never looked for."""
    monkeypatch.setattr(fulltext.sources, "europepmc_lookup_doi", lambda doi: None)
    monkeypatch.setattr(fulltext, "crossref_text_links", lambda doi: [{"url": "https://x.example/wrong"}])
    monkeypatch.setattr(fulltext, "openalex_oa_locations", lambda *a, **k: [
        {"url": "https://x.example/wrong"}, {"url": "https://x.example/right"}])
    right = "Synthetic lipid droplets regulate imaginary organelles. " + ARTICLE
    monkeypatch.setattr(fulltext, "_download_text", lambda url: right if url.endswith("right") else ARTICLE)
    result = fulltext.resolve_text({"doi": "10.1000/x", "title": "Synthetic lipid droplets regulate imaginary organelles"},
                                   openalex_api_key="k")
    assert result.url == "https://x.example/right"


def test_a_short_web_page_is_an_abstract_not_the_full_text(monkeypatch):
    """Kept as the full text, it hid that the acknowledgements were never read."""
    from facility_pubs import http
    page = "<p>" + ARTICLE + "</p>"
    monkeypatch.setattr(fulltext, "fetch_result", lambda url, timeout: http.FetchResult(page.encode(), 200, url, "text/html"))
    assert fulltext._download("https://x.example/a").reason == "abstract_page"
    page = "<p>" + ARTICLE * 5 + "</p>"
    assert fulltext._download("https://x.example/a").text


def test_journal_xml_with_styled_content_is_read_quickly():
    import time
    start = time.monotonic()
    text = fulltext._html_text("<styled-content>word</styled-content> <style>x</style>" * 2000)
    assert "word" in text and "x" not in text and time.monotonic() - start < 5


def test_every_file_of_a_record_is_tried(monkeypatch):
    texts = {"supplement": "A supplement. " * 200, "article": "Synthetic droplets regulate organelles. " + ARTICLE}
    title = "Synthetic droplets regulate organelles"
    monkeypatch.setattr(fulltext.sources, "abo_text", lambda files: texts[files[0]])
    result = fulltext.resolve_text({"title": title, "abo_files": ["supplement", "article"]})
    assert (result.source, result.url) == ("abo", "article")
    monkeypatch.setattr(fulltext.sources, "get_json", lambda url: {"_embedded": {"bundles": [{"name": "TEXT", "_embedded": {
        "bitstreams": {"_embedded": {"bitstreams": [{"_links": {"content": {"href": k}}} for k in texts]}}}}]}})
    monkeypatch.setattr(fulltext.sources, "fetch", texts.get)
    assert fulltext.resolve_text({"title": title, "utupub_uuid": "u"}).text == texts["article"]


def test_short_publisher_xml_is_a_full_text(monkeypatch):
    from facility_pubs import http
    page = "<article><body><sec>" + ARTICLE * 2 + "</sec></body></article>"
    monkeypatch.setattr(fulltext, "fetch_result", lambda url, timeout: http.FetchResult(page.encode(), 200, url, "text/xml"))
    assert fulltext._download("https://x.example/a.xml").text
