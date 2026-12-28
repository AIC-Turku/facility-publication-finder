"""Small HTTP helper with bounded retries and explicit request provenance."""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass, replace

# UTUPub lets the tool in by this name (National Library of Finland, 12/2026): do not change it.
USER_AGENT = "Mozilla/5.0 (compatible; facility-publication-finder/0.1)"


# Hosts that said they are out of budget for this run (circuit breaker).
_EXHAUSTED = set()
_LOCK = threading.Lock()
LONG_WAIT_SECONDS = 120
MAX_REDIRECTS = 10


def _host(url):
    return urllib.parse.urlsplit(url).netloc.lower()


# Until when a host asked to be left alone, requests in a row it did not answer, and all of those not answered.
_NOT_BEFORE = {}
_FAILING_SINCE = {}      # {host: [requests in a row, time of the first]}
_UNANSWERED = {}
# A host is down after this many unanswered requests in a row (each tried three times) over this many
# seconds. A short interruption must not end a run of hours.
STOP_AFTER = 5
DOWN_SECONDS = 1200


def reset_circuit_breaker():
    """A new run: ask every host again, except one whose requested pause is not over."""
    with _LOCK:
        _EXHAUSTED.intersection_update({h for h, t in _NOT_BEFORE.items() if t > time.monotonic()})
        _FAILING_SINCE.clear()
        _UNANSWERED.clear()


def unanswered():
    """{host: requests it did not answer, or that were not sent for that reason} since the last reset: their papers may have a text after all."""
    with _LOCK:
        return dict(_UNANSWERED)


def _note(url, result):
    """Stop asking a host that has stopped answering: with timeouts each paper costs minutes."""
    host = _host(result.final_url or url)      # after a redirect: the one that failed
    challenged = result.error == "bot_challenge"
    with _LOCK:
        if _temporary(result) or challenged:
            _UNANSWERED[host] = _UNANSWERED.get(host, 0) + 1
            failing = _FAILING_SINCE.setdefault(host, [0, time.monotonic()])
            failing[0] += 1
            if failing[0] >= STOP_AFTER and (challenged or time.monotonic() - failing[1] >= DOWN_SECONDS):
                _EXHAUSTED.add(host)
        elif result.ok or result.status < 500:
            _FAILING_SINCE.pop(host, None)
            _FAILING_SINCE.pop(_host(url), None)      # it redirected, so it answered too


# Hosts asked slowly, one request at a time: {host: [lock, seconds, earliest start of the next request]}.
# Crossref allows 5 requests a second and one at a time (x-rate-limit-limit, x-concurrency-limit; 12/2026).
_SLOW = {"api.crossref.org": [threading.Lock(), 0.21, float("-inf")]}

_FAILURES = threading.local()
_SERVICES = {"www.ebi.ac.uk", "api.crossref.org", "api.openalex.org"}


def temporary_failures():
    """How many requests of this thread to Europe PMC, Crossref or OpenAlex have failed for a reason
    that may pass (no connection, too many requests, server error). Compare before and after: "no
    text" is only certain without any. A publisher's dead link is no such reason."""
    return getattr(_FAILURES, "count", 0)


def _temporary(result):
    if result.status is None or result.status == 429:
        return True
    # Europe PMC answers 500 for each text that is not open access
    return result.status > 500 or result.status == 500 and not (result.final_url or "").endswith("/fullTextXML")


def _site(url):
    return _host(url).removeprefix("www.")


def ask_slowly(url, seconds):
    """From now on send the host of `url` one request at a time, at least `seconds` apart,
    whatever the number of threads (facility.yaml `seconds_between_requests`)."""
    with _LOCK:
        _SLOW.setdefault(_site(url), [threading.Lock(), 0, float("-inf")])[1] = seconds


@contextmanager
def _turn(url):
    slow = _SLOW.get(_site(url))
    if not slow:
        yield
        return
    with slow[0]:
        while (wait := slow[2] - time.monotonic()) > 0:   # again: the host may have asked for a longer pause
            time.sleep(wait)
        slow[2] = time.monotonic() + slow[1]
        yield


def _put_off(url, seconds):
    """A slow host said when to come back: no thread asks it before."""
    slow = _SLOW.get(_site(url))
    if slow:
        slow[2] = max(slow[2], time.monotonic() + seconds)


class _Redirected(Exception):
    def __init__(self, request):
        self.request = request


class _HostExhausted(Exception):
    pass


def _heed_too_many(exc, url):
    """Out of budget, or told to wait for a long time: stop asking this host for the rest of the
    run instead of stalling every later request. Otherwise a slow host gets the pause it asked for."""
    raw = _retry_after_raw(exc.headers)
    try:
        body = exc.read(2000).decode("utf-8", "ignore").lower()
    except Exception:
        body = ""
    if (raw is not None and raw > LONG_WAIT_SECONDS) or "budget" in body:
        with _LOCK:
            _EXHAUSTED.add(_host(url))
            _NOT_BEFORE[_host(url)] = time.monotonic() + (raw or 0)
        raise _HostExhausted from exc
    _put_off(url, _retry_after_seconds(exc.headers, 10))


class _OneHop(urllib.request.HTTPRedirectHandler):
    """Hands a redirect back instead of following it, so that every hop waits for its host's turn."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        fp.close()
        raise _Redirected(super().redirect_request(req, fp, code, msg, headers, newurl))


def _urlopen(request, timeout):
    return urllib.request.build_opener(_OneHop).open(request, timeout=timeout)


@contextmanager
def _open(request, timeout):
    """The response, after any redirects; each request takes its own turn."""
    for _ in range(MAX_REDIRECTS + 1):
        try:
            with _turn(request.full_url):
                if _host(request.full_url) in _EXHAUSTED:   # said so while this request waited
                    raise _HostExhausted
                try:
                    response = _urlopen(request, timeout=timeout)
                except _Redirected as hop:
                    request = hop.request
                    continue
                except urllib.error.HTTPError as exc:
                    if exc.code == 429:   # noted while this is still our turn: the next request must see it
                        _heed_too_many(exc, request.full_url)
                    raise
                with response:
                    yield response
                return
        except Exception as exc:
            exc.asked = request.full_url     # the hop that failed
            raise
    raise urllib.error.URLError("too many redirects")


def _retry_after_raw(headers):
    try:
        return int(headers.get("Retry-After")) if headers else None
    except (TypeError, ValueError):
        return None


def _retry_after_seconds(headers, default):
    if not headers:
        return default
    value = headers.get("Retry-After")
    try:
        return max(0, min(120, int(value)))
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class FetchResult:
    body: bytes | None
    status: int | None
    final_url: str | None
    content_type: str | None
    error: str | None = None

    @property
    def ok(self):
        return self.body is not None and self.status is not None and 200 <= self.status < 300


def fetch_result(url, timeout=60, tries=3, data=None, headers=None):
    """_fetch(), counting the failures that may pass (temporary_failures)."""
    result = _fetch(url, timeout, tries, data, headers)
    if not result.ok and _temporary(result) and _host(result.final_url or url) in _SERVICES:
        _FAILURES.count = temporary_failures() + 1
    _note(url, result)
    return result


def _fetch(url, timeout, tries, data, headers):
    """Fetch bytes and preserve HTTP/transport outcome.

    401/403/404/410 are returned immediately as explicit failures. 429 and
    transient failures are retried with bounded backoff.
    """
    hdrs = {"User-Agent": USER_AGENT, **(headers or {})}
    host = _host(url)
    if host in _EXHAUSTED:
        return FetchResult(None, 429, url, None, "host_exhausted")
    last = None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers=hdrs)
            with _open(req, timeout) as response:
                return FetchResult(
                    body=response.read(),
                    status=getattr(response, "status", None) or response.getcode(),
                    final_url=response.geturl(),
                    content_type=response.headers.get_content_type()
                    if response.headers else None,
                )
        except _HostExhausted as exc:
            return FetchResult(None, 429, getattr(exc, "asked", url), None, "host_exhausted")
        except urllib.error.HTTPError as exc:
            last = FetchResult(
                body=None,
                status=exc.code,
                final_url=getattr(exc, "url", url),
                content_type=exc.headers.get_content_type() if exc.headers else None,
                error=f"http_{exc.code}",
            )
            if exc.headers and exc.headers.get("cf-mitigated") == "challenge":
                # the site wants a browser with JavaScript; retrying cannot help
                return replace(last, error="bot_challenge")
            if exc.code in (401, 403, 404, 410):
                return last
            if exc.code == 429:
                if attempt + 1 < tries:
                    time.sleep(_retry_after_seconds(exc.headers, 10 * (attempt + 1)))
                continue
        except urllib.error.URLError as exc:
            last = FetchResult(None, None, getattr(exc, "asked", url), None, f"url_error:{exc.reason}")
        except TimeoutError as exc:
            last = FetchResult(None, None, getattr(exc, "asked", url), None, "timeout")
        except Exception as exc:
            last = FetchResult(None, None, getattr(exc, "asked", url), None, f"{type(exc).__name__}:{exc}")
        if attempt + 1 < tries:  # no wait after the last attempt
            time.sleep(2 ** attempt)
    return last or FetchResult(None, None, url, None, "unknown_error")


def fetch(url, binary=False, timeout=60, tries=3, data=None, headers=None):
    """Compatibility wrapper returning body or None."""
    result = fetch_result(
        url,
        timeout=timeout,
        tries=tries,
        data=data,
        headers=headers,
    )
    if not result.ok:
        return None
    return result.body if binary else result.body.decode("utf-8", "ignore")


def get_json(url, **kw):
    text = fetch(url, **kw)
    try:
        return json.loads(text) if text else None
    except ValueError:
        return None
