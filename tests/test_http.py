import urllib.error

from facility_pubs import http


class _Headers:
    def __init__(self, content_type="text/plain", **headers):
        self._content_type = content_type
        self._headers = headers

    def get(self, name, default=None):
        return self._headers.get(name.replace("-", "_"), default)

    def get_content_type(self):
        return self._content_type


class _Response:
    def __init__(self, body=b"ok", status=200, url="https://example.org/final",
                 content_type="text/plain"):
        self._body = body
        self.status = status
        self._url = url
        self.headers = _Headers(content_type)

    def read(self):
        return self._body

    def getcode(self):
        return self.status

    def geturl(self):
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_fetch_result_preserves_success_metadata(monkeypatch):
    monkeypatch.setattr(
        http.urllib.request,
        "urlopen",
        lambda req, timeout=60: _Response(
            body=b"article",
            status=200,
            url="https://publisher.example/article",
            content_type="text/html",
        ),
    )
    result = http.fetch_result("https://doi.org/10.1000/x", tries=1)
    assert result.ok
    assert result.body == b"article"
    assert result.status == 200
    assert result.final_url == "https://publisher.example/article"
    assert result.content_type == "text/html"


def test_fetch_result_preserves_restricted_status(monkeypatch):
    def denied(req, timeout=60):
        raise urllib.error.HTTPError(
            req.full_url,
            403,
            "Forbidden",
            _Headers("text/html"),
            None,
        )

    monkeypatch.setattr(http.urllib.request, "urlopen", denied)
    result = http.fetch_result("https://example.org/restricted", tries=1)
    assert not result.ok
    assert result.status == 403
    assert result.error == "http_403"
    assert http.fetch("https://example.org/restricted", tries=1) is None


def test_retry_after_header_is_bounded():
    headers = {"Retry-After": "17"}
    assert http._retry_after_seconds(headers, 10) == 17
    assert http._retry_after_seconds({"Retry-After": "999"}, 10) == 120
    assert http._retry_after_seconds({"Retry-After": "n/a"}, 10) == 10


def test_exhausted_host_is_skipped_for_the_rest_of_the_run(monkeypatch):
    """OpenAlex answers anonymous requests with 429 'Insufficient budget'; retrying
    stalled every later request for minutes (seen 2026-09-28)."""
    import io
    import urllib.error
    from facility_pubs import http

    http.reset_circuit_breaker()
    calls = []

    from email.message import Message
    headers = Message()
    headers["Retry-After"] = "40000"

    def fake_urlopen(req, timeout=None):
        calls.append(req.full_url)
        raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", headers,
                                     io.BytesIO(b'{"message": "Insufficient budget."}'))

    monkeypatch.setattr(http.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(http.time, "sleep", lambda s: (_ for _ in ()).throw(AssertionError("slept")))
    first = http.fetch_result("https://api.openalex.org/works?x=1")
    second = http.fetch_result("https://api.openalex.org/works?x=2")
    assert first.error == second.error == "host_exhausted"
    assert len(calls) == 1  # the second request never leaves the machine
    http.reset_circuit_breaker()


def test_openalex_is_not_called_without_a_key(monkeypatch):
    from facility_pubs import fulltext

    monkeypatch.delenv("OPENALEX_API_KEY", raising=False)
    monkeypatch.setattr(fulltext.sources, "europepmc_lookup_doi", lambda doi: None)
    monkeypatch.setattr(fulltext, "crossref_text_links", lambda doi: [])
    monkeypatch.setattr(fulltext, "openalex_oa_locations",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("OpenAlex called")))
    assert fulltext.resolve_text({"doi": "10.1000/x"}).text is None


def test_a_browser_challenge_is_named_and_never_retried(monkeypatch):
    calls = []

    def challenged(request, timeout):
        calls.append(1)
        raise urllib.error.HTTPError(request.full_url, 403, "Forbidden",
                                     _Headers("text/html", cf_mitigated="challenge"), None)

    monkeypatch.setattr(http.urllib.request, "urlopen", challenged)
    assert http.fetch_result("https://repository.example.org/api").error == "bot_challenge"
    assert len(calls) == 1


def test_no_wait_after_the_last_attempt(monkeypatch):
    waits = []

    def broken(request, timeout):
        raise urllib.error.URLError("down")

    monkeypatch.setattr(http.urllib.request, "urlopen", broken)
    monkeypatch.setattr(http.time, "sleep", waits.append)
    assert not http.fetch_result("https://example.org/x", tries=3).ok
    assert waits == [1, 2]


def test_a_slow_host_gets_one_request_at_a_time_and_apart(monkeypatch):
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor

    monkeypatch.setattr(http, "_SLOW", {})
    starts, open_now, most = [], [], []
    guard = threading.Lock()

    class Answer:
        status, headers = 200, None

        def __enter__(self):
            with guard:
                open_now.append(1)
                most.append(len(open_now))
            time.sleep(0.02)
            return self

        def __exit__(self, *exc):
            with guard:
                open_now.pop()

        def read(self):
            return b"ok"

        def geturl(self):
            return ""

    def urlopen(request, timeout):
        starts.append(time.monotonic())
        return Answer()

    monkeypatch.setattr(http.urllib.request, "urlopen", urlopen)
    http.ask_slowly("https://www.repository.example.org/server/api", 0.1)
    urls = ["https://www.repository.example.org/a", "https://repository.example.org/b"] * 2   # with and without www
    with ThreadPoolExecutor(4) as pool:
        assert all(r.ok for r in pool.map(http.fetch_result, urls))
    assert max(most) == 1 and min(b - a for a, b in zip(starts, starts[1:])) > 0.09

    starts.clear(), most.clear()
    with ThreadPoolExecutor(4) as pool:                                    # other hosts are not slowed down
        list(pool.map(http.fetch_result, ["https://other.example.org/a"] * 4))
    assert max(most) > 1


def test_retries_of_a_slow_host_also_wait_their_turn(monkeypatch):
    import time
    monkeypatch.setattr(http, "_SLOW", {})
    waits, clock = [], [100.0]

    def sleep(seconds):
        waits.append(seconds)
        clock[0] += seconds

    def broken(request, timeout):
        raise urllib.error.URLError("down")
    monkeypatch.setattr(http.time, "sleep", sleep)
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(http.urllib.request, "urlopen", broken)
    http.ask_slowly("https://repository.example.org", 5)
    assert not http.fetch_result("https://repository.example.org/x", tries=2).ok
    assert waits == [1, 4]                                                 # the retry pause, then the rest of the 5 s
