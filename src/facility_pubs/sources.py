"""Where papers and their full text come from.

UTUPub (University of Turku, DSpace 7 REST): every research output of the
  university, with DOI, the university's own list of affiliated authors,
  field-of-science codes and — for open or self-archived versions — an
  extracted-text bitstream.
Åbo Akademi research portal (Pure, OAI-PMH): same role for ÅA; files are PDFs.
Europe PMC: acknowledgement-section search across all open full texts, which
  catches users outside UTU/ÅA and papers not yet self-archived.
"""
import json
import re
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

from .http import fetch, fetch_result, get_json
from .text import pdf_text

UTUPUB = "https://www.utupub.fi/server/api"
ABO_OAI = "https://research.abo.fi/ws/oai"
OPENALEX = "https://api.openalex.org/works"
EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"

# Statistics Finland field-of-science top levels screened by default:
# 1 natural sciences, 2 engineering, 3 medical & health, 4 agricultural.
# 2025 check: the 993 UTUPub papers outside these fields gave 0 AIC leads.
SCIENCE_FIELDS = ("1", "2", "3", "4")


def is_science(item):
    """True when a UTUPub item has a science field code, or no field codes at all."""
    fields = item.get("fields") or []
    return not fields or any(str(f)[:1] in SCIENCE_FIELDS for f in fields)


def _warn(message):
    print(f"WARNING: {message}", file=sys.stderr, flush=True)


def clean_authors(names):
    """Drop UTUPub placeholder entries ("Dataimport, <unit>") that are not people."""
    return [n for n in names or [] if not n.lower().startswith(("dataimport", "data import"))]


def _norm_doi(value):
    """Canonicalize common DOI wrappers without damaging valid DOI punctuation. Repeated until nothing
    changes ("…/abstract/full"), so that a DOI is the same however often it is cleaned."""
    doi = _clean_doi(value)
    while doi and (again := _clean_doi(doi)) != doi:
        doi = again
    return doi


def _clean_doi(value):
    value = urllib.parse.unquote(str(value or "")).strip()
    value = re.sub(r"^(?:urn:doi:|doi:\s*)", "", value, flags=re.I)
    value = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", value, flags=re.I)
    value = value.strip().strip("<>\"'")
    match = re.search(r"10\.\d{4,9}/\S+", value, flags=re.I)
    if not match:
        return ""
    doi = match.group(0).lower()
    doi = re.split(r"[?#]|&amp;|&lt;|<", doi)[0]  # URL query strings, fragments, HTML junk
    doi = re.sub(r"/(full|abstract|pdf|epdf|html)(/pdf)?$", "", doi)  # publisher URL suffixes
    doi = doi.rstrip(".,;:")
    for opener, closer in (("(", ")"), ("[", "]"), ("{", "}")):
        while doi.endswith(closer) and doi.count(closer) > doi.count(opener):
            doi = doi[:-1]
    return doi


# --------------------------------------------------------------------- UTUPub
def _values(metadata: dict, key: str) -> list[str]:
    """The values of one DSpace metadata field."""
    return [v["value"] for v in metadata.get(key) or [] if (v.get("value") or "").strip()]


def _dspace_failure(base_url, page):
    """Why the repository search stopped, and what to do about it."""
    r = fetch_result(base_url, tries=1)
    if r.error == "bot_challenge":
        return (f"{base_url} asks automated clients to pass a browser check (Cloudflare), so its records "
                f"cannot be harvested from this machine. Ask the repository's administrators to allow this "
                f"tool on the REST API, or try from another network. Nothing was changed for this year.")
    return f"repository search at {base_url} failed on page {page} ({r.error or 'unreadable answer'}): try again later"


def utupub_items(year, base_url=UTUPUB, query="dc.year.issued:{year} AND dc.relation.doi:[* TO *]",
                 doi_fields=("dc.relation.doi", "dc.identifier.doi")):
    """All items of a DSpace 7 repository with a DOI issued in `year` (metadata only).
    Defaults: UTUPub. Other DSpace 7 instances: set base_url/query in facility.yaml."""
    items, page = [], 0
    while True:
        q = urllib.parse.urlencode({
            "query": query.format(year=year),
            "dsoType": "ITEM", "size": 100, "page": page})
        d = get_json(f"{base_url}/discover/search/objects?{q}")
        if not d:
            raise RuntimeError(_dspace_failure(base_url, page))
        try:
            res = d["_embedded"]["searchResult"]
            pages = res["page"]["totalPages"]
            found = [o["_embedded"]["indexableObject"] for o in res["_embedded"]["objects"]]
            found = [(it["uuid"], it["metadata"]) for it in found if it]
        except (KeyError, TypeError):
            raise RuntimeError(f"repository search at {base_url}: unexpected answer on page {page}") from None
        if not found and page < pages:       # never take a part of the year for all of it
            raise RuntimeError(f"repository search at {base_url}: page {page} of {pages} is empty: try again later")
        for uuid, m in found:
            g = lambda k, m=m: _values(m, k)
            items.append({
                "doi": next((d for f in doi_fields for d in map(_norm_doi, g(f)) if d), ""),
                "title": (g("dc.title") or [""])[0],
                "journal": (g("dc.relation.ispartofjournal") or [""])[0],
                "year": year,
                "type": (g("dc.okm.type") or [""])[0],
                "fields": sorted({x.split()[0] for x in g("dc.okm.discipline")}),
                "local_authors": clean_authors(g("dc.okm.affiliatedauthor")),
                "units": [re.sub(r"^fi=[^|]*\|en=|\|$", "", u) for u in g("dc.contributor.organization")],
                "utupub_uuid": uuid,
                "dspace_base": base_url,
            })
        page += 1
        if page >= pages:
            return items


def utupub_text(uuid, base_url=UTUPUB, accept=str.strip):
    """The first extracted full text that `accept`s (an item may start with a supplement), or None
    when there is no such file or it is embargoed."""
    b = get_json(f"{base_url or UTUPUB}/core/items/{uuid}/bundles?embed=bitstreams")
    for bundle in (b or {}).get("_embedded", {}).get("bundles", []):
        if bundle["name"] != "TEXT":
            continue
        for bs in bundle["_embedded"]["bitstreams"]["_embedded"]["bitstreams"]:
            t = fetch(bs["_links"]["content"]["href"])
            if t and accept(t):  # some TEXT files are only whitespace
                return t
    return None


# ------------------------------------------------------------ Åbo Akademi Pure
def _xml_local(tag):
    return tag.rsplit("}", 1)[-1]


def abo_items(year, base_url=ABO_OAI, set_spec="publications:year{year}", file_prefix=None):
    """Publications of `year` from a Pure OAI-PMH endpoint (default: Åbo Akademi).

    Parse OAI as XML rather than with regexes so namespaces, escaped text and
    harmless formatting changes do not alter the harvest.
    """
    out = {}
    file_prefix = file_prefix or base_url.rsplit("/oai", 1)[0] + "/files/"
    url = f"{base_url}?verb=ListRecords&metadataPrefix=oai_dc&set={set_spec.format(year=year)}"
    while url:
        x = fetch(url, timeout=120)
        if x is None:
            raise RuntimeError("ÅA OAI-PMH harvest failed")
        try:
            root = ET.fromstring(x)
        except ET.ParseError as exc:
            raise RuntimeError("ÅA OAI-PMH returned invalid XML") from exc
        for node in root.iter():
            # a year without a list: noRecordsMatch, or badArgument "The specified set is … not supported"
            if _xml_local(node.tag) == "error" and node.get("code") != "noRecordsMatch" and not (
                    node.get("code") == "badArgument" and "set" in (node.text or "") and not out):
                raise RuntimeError(f"ÅA OAI-PMH harvest stopped: {node.get('code')} {node.text or ''}".strip())

        for rec in (node for node in root.iter() if _xml_local(node.tag) == "record"):
            identifiers = []
            titles = []
            creators = []
            files = []
            for node in rec.iter():
                text = (node.text or "").strip()
                if not text:
                    continue
                local = _xml_local(node.tag)
                if local == "title":
                    titles.append(text)
                elif local == "creator":
                    creators.append(text)
                elif local == "identifier":
                    identifiers.append(text)
                    if text.startswith(file_prefix):
                        files.append(text)

            identifier_blob = "\n".join(identifiers)
            dois = {
                _norm_doi(match)
                for match in re.findall(r"10\.\d{4,9}/[^\s<>\"']+", identifier_blob)
            }
            for doi in dois:
                entry = out.setdefault(
                    doi,
                    {"title": titles[0] if titles else "", "files": [], "authors": []},
                )
                entry["files"] = sorted(set(entry["files"]) | set(files))
                entry["authors"] = sorted(set(entry["authors"]) | set(creators))

        if not out:
            _warn(f"{base_url} lists no papers for {year}: is that right for this year (see `set` in facility.yaml)?")
        token = next(
            (
                (node.text or "").strip()
                for node in root.iter()
                if _xml_local(node.tag) == "resumptionToken" and (node.text or "").strip()
            ),
            "",
        )
        url = (
            f"{base_url}?verb=ListRecords&resumptionToken={urllib.parse.quote(token)}"
            if token else None
        )
    return out

def abo_text(files):
    """Return text from the first readable deposited PDF.

    Pure file URLs are not required to end in .pdf; inspect the bytes instead.
    """
    for url in files:
        data = fetch(url, binary=True)
        if data and data[:4] == b"%PDF":
            text = pdf_text(data)
            if text and text.strip():
                return text
    return None


# -------------------------------------------------------------------- OpenAlex
OPENALEX_TYPES = "article|review|preprint|book-chapter|conference-paper|letter"  # not abstracts, datasets, errata


def openalex_items(year, institutions, *, science_only=True, skip_hosts=(), api_key=None):
    """Papers of `year` with an author at one of the institutions (ROR ids), from OpenAlex.

    One hundred per page, first 10,000 only: that is the paging open to users without a key. A free
    key (OPENALEX_API_KEY) gives ten times the daily budget. science_only drops papers whose main
    topic is in the social sciences. skip_hosts: PDF links there are left out."""
    rors = {r.rsplit("/", 1)[-1] for r in institutions}
    params = {"filter": f"institutions.ror:{'|'.join(sorted(rors))},publication_year:{year},type:{OPENALEX_TYPES}",
              "per-page": 100, "select": "doi,title,type,primary_topic,primary_location,locations,authorships"}
    if api_key:
        params["api_key"] = api_key

    def fetch_page(page):
        r = fetch_result(f"{OPENALEX}?{urllib.parse.urlencode({**params, 'page': page})}", timeout=90)
        if not r.ok:
            hint = "" if api_key else " (a free key, OPENALEX_API_KEY, raises the daily budget)"
            raise RuntimeError(f"OpenAlex search failed on page {page}: {r.error}{hint}")
        return json.loads(r.body)

    first = fetch_page(1)
    count = first["meta"]["count"]
    if count > 10000:
        raise RuntimeError(f"OpenAlex lists {count} papers for {year}, more than the 10,000 it pages "
                           f"through: name fewer institutions in facility.yaml")
    with ThreadPoolExecutor(4) as pool:
        pages = [first, *pool.map(fetch_page, range(2, (count + 99) // 100 + 1))]
    return [_openalex_row(w, year, rors, skip_hosts) for data in pages for w in data["results"]
            if w.get("doi") and not (science_only and _topic_domain(w) == "Social Sciences")]


def _topic_domain(work):
    return ((work.get("primary_topic") or {}).get("domain") or {}).get("display_name")


def _openalex_row(work, year, rors, skip_hosts):
    local = [a for a in work.get("authorships") or []
             if any((i.get("ror") or "").rsplit("/", 1)[-1] in rors for i in a.get("institutions") or [])]
    pdfs = [loc["pdf_url"] for loc in work.get("locations") or [] if loc.get("is_oa") and loc.get("pdf_url")]
    return {
        "doi": _norm_doi(work["doi"]),
        "title": work.get("title") or "",
        "journal": ((work.get("primary_location") or {}).get("source") or {}).get("display_name") or "",
        "year": year,
        "type": work.get("type") or "",
        "local_authors": [_last_first((a.get("author") or {}).get("display_name")) for a in local],
        "units": sorted({u for a in local for u in a.get("raw_affiliation_strings") or []}),
        "oa_pdfs": [u for u in dict.fromkeys(pdfs) if urllib.parse.urlsplit(u).netloc not in skip_hosts],
    }


def _last_first(name):
    """"Anna Maria Example" -> "Example, Anna Maria", the form the repositories use."""
    first, _, last = (name or "").strip().rpartition(" ")
    return f"{last}, {first}" if first else last


# ------------------------------------------------------------------ Europe PMC
def europepmc_ack_search(year, names, grants=(), *, timeout=60, max_pages=20,
                           page_size=1000):
    """Papers whose acknowledgement, funding or methods sections name the facility."""
    terms = " OR ".join(f'ACK_FUND:"{n}" OR METHODS:"{n}"' for n in names)
    query = f"(({terms}) AND (ACK_FUND:Turku OR METHODS:Turku OR AFF:Turku))"
    if grants:
        query += " OR " + " OR ".join(f'ACK_FUND:"{g}"' for g in grants)
    return _europepmc_rows(f"({query}) AND PUB_YEAR:{year}", year, timeout, max_pages, page_size)


def europepmc_fulltext_search(year, affiliations, terms, *, timeout=60, max_pages=20, page_size=1000):
    """Papers with a local affiliation whose text names a facility instrument or the facility.

    Europe PMC also searches papers whose text it does not hand out, so this reaches papers no
    other source has text for."""
    if not (affiliations and terms):
        return []
    anyof = lambda values: " OR ".join(f'"{v}"' for v in values)
    query = f"AFF:({anyof(affiliations)}) AND ({anyof(terms)}) AND PUB_YEAR:{year}"
    return _europepmc_rows(query, year, timeout, max_pages, page_size)


def _europepmc_rows(query, year, timeout, max_pages, page_size):
    """Candidate rows of a Europe PMC query, with bounded cursor pagination."""
    hits, cursor, pages = [], "*", 0
    page_size = max(1, min(int(page_size), 1000))
    while cursor and pages < int(max_pages):
        pages += 1
        q = urllib.parse.urlencode({
            "query": query,
            "format": "json",
            "pageSize": page_size,
            "cursorMark": cursor,
            "resultType": "lite",
        })
        d = get_json(f"{EPMC}/search?{q}", timeout=timeout)
        if not d or not isinstance(d.get("resultList"), dict):
            # never return silently truncated results: 8 papers in 2025 came only from here
            raise RuntimeError(f"Europe PMC search failed after {len(hits)} hits: try again later")
        page = d["resultList"].get("result") or []
        hits += page
        nxt = d.get("nextCursorMark")
        if not page or not nxt or nxt == cursor:
            cursor = None
            if len(hits) < 0.95 * int(d.get("hitCount") or 0) - 1:      # the count may be off by a few
                raise RuntimeError(f"Europe PMC gave {len(hits)} of {d['hitCount']} hits: try again later")
            if len(hits) < int(d.get("hitCount") or 0):
                _warn(f"Europe PMC gave {len(hits)} of the {d['hitCount']} hits it counted for {year}")
            break
        cursor = nxt

    truncated = bool(cursor and pages >= int(max_pages))
    rows = [{
        "doi": _norm_doi(h.get("doi")),
        "title": h.get("title", ""),
        "journal": h.get("journalTitle", ""),
        "pmcid": h.get("pmcid"),
        # preprints have no PMCID; their full text is served under the PPR id
        "epmc_id": h.get("id") if h.get("source") == "PPR" else None,
        "open_access": h.get("isOpenAccess") != "N",
        "year": year,
    } for h in hits if _norm_doi(h.get("doi"))]
    if truncated:
        for row in rows:
            row["discovery_truncated"] = True
    return rows


def europepmc_text(pmcid):
    if not pmcid:
        return None
    x = fetch(f"{EPMC}/{pmcid}/fullTextXML")
    import html  # entities such as "Cell Imaging &amp; Cytometry Core" must be decoded
    return html.unescape(re.sub(r"<[^>]+>", " ", x)) if x else None


def europepmc_lookup_doi(doi):
    """Resolve a DOI to a Europe PMC record/PMCID even when it was not found by
    the acknowledgement search.
    """
    q = urllib.parse.urlencode({
        "query": f'DOI:"{_norm_doi(doi)}"',
        "format": "json",
        "pageSize": 5,
        "resultType": "lite",
    })
    data = get_json(f"{EPMC}/search?{q}", timeout=60) or {}
    hits = (data.get("resultList") or {}).get("result") or []
    if not hits:
        return None
    hit = hits[0]
    return {
        "doi": _norm_doi(hit.get("doi") or doi),
        "pmcid": hit.get("pmcid"),
        "epmc_id": hit.get("id") if hit.get("source") == "PPR" else None,
        "open_access": hit.get("isOpenAccess") != "N",
        "title": hit.get("title", ""),
        "journal": hit.get("journalTitle", ""),
    }


# -------------------------------------------------------------------- Crossref
CROSSREF = "https://api.crossref.org/works"


def crossref_work(doi: str) -> dict:
    """The Crossref record ("message") of a DOI, or {} when Crossref does not know it."""
    url = f"{CROSSREF}/{urllib.parse.quote(_norm_doi(doi), safe='')}"
    return (get_json(url, timeout=60) or {}).get("message") or {}


# ------------------------------------------- facility website (benchmark only)
def website_list(year, page_url, core_slug):
    """DOIs on the facility's own publication page for `year`.

    The page is cached, so its AJAX nonce is stale; a cache-busting query
    string yields a fresh one.
    """
    import http.cookiejar
    import random
    import urllib.request
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    ua = {"User-Agent": "Mozilla/5.0"}
    html = opener.open(urllib.request.Request(f"{page_url}?nc={random.randint(1, 10**9)}", headers=ua),
                       timeout=60).read().decode("utf-8", "ignore")
    nonce = re.search(r'data-nonce="([^"]+)"', html).group(1)
    ajax = re.search(r'"ajax_url"\s*:\s*"([^"]+)"', html)
    ajax = ajax.group(1).replace("\\/", "/") if ajax else "https://bioscience.fi/wp-admin/admin-ajax.php"
    body = urllib.parse.urlencode({"action": "load_publications_by_year", "security": nonce,
                                   "year": year, "core": core_slug}).encode()
    resp = json.loads(opener.open(urllib.request.Request(ajax, data=body, headers=ua), timeout=60).read())
    h = resp["data"]["html"]
    return sorted({_norm_doi(d) for d in re.findall(r'doi\.org/(10\.[^"\s<>]+)', h)})
