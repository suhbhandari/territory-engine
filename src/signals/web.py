"""
Polite fetching of an account's own web pages, shared by the signals that read websites.

Every request:
  - honours the host's robots.txt (PermissionError when a page is disallowed)
  - is spaced at least HOST_DELAY seconds from the last request to the same host
  - reads at most MAX_BYTES of the body
Pages are kept in a small cache for the run, so two signals reading the same homepage in
one enrichment batch fetch it once. The cache is bounded, because enrich runs every signal
on one batch of accounts before moving on, so only recent pages are ever asked for twice.

A page that cannot be read raises Unreachable, unless our own connection is down, in which
case require_online() raises so the account is retried on the next run instead of being
saved as unreachable.
"""

import threading
import time
from collections import OrderedDict, defaultdict
from html.parser import HTMLParser
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import requests

from src.signals.online import require_online

UA = "territory-engine/1.0 (account research; honours robots.txt)"
HEADERS = {"User-Agent": UA, "Accept": "text/html,application/json;q=0.9,*/*;q=0.5"}
TIMEOUT = 12
HOST_DELAY = 1.5
MAX_BYTES = 3_000_000
PAGE_CACHE_SIZE = 400

_host_locks = defaultdict(threading.Lock)
_host_last = {}
_robots = {}
_page_cache = OrderedDict()
_page_lock = threading.Lock()


class Unreachable(Exception):
    pass


class LinkParser(HTMLParser):
    """Collects (href, link text) for every <a>, and (src, name or title) for frames."""

    def __init__(self):
        super().__init__()
        self.links = []
        self._href = None
        self._text = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a" and attrs.get("href"):
            self._href = attrs["href"]
            self._text = []
        elif tag in ("frame", "iframe") and attrs.get("src"):
            self.links.append((attrs["src"], attrs.get("name") or attrs.get("title") or ""))

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join(self._text)))
            self._href = None


def links(html: str) -> list:
    parser = LinkParser()
    try:
        parser.feed(html)
    except Exception:
        return []
    return parser.links


def base_domain(url: str) -> str:
    return ".".join(urlparse(url).netloc.lower().split(":")[0].split(".")[-2:])


def norm(url: str) -> str:
    p = urlparse(url)
    return p.netloc.lower().replace("www.", "") + p.path.rstrip("/") + ("?" + p.query if p.query else "")


def allowed(url: str) -> bool:
    parsed = urlparse(url)
    root = f"{parsed.scheme}://{parsed.netloc}"
    if root not in _robots:
        rp = RobotFileParser()
        try:
            resp = requests.get(root + "/robots.txt", headers=HEADERS, timeout=TIMEOUT)
            rp.parse(resp.text.splitlines() if resp.status_code == 200 else [])
        except requests.RequestException:
            rp.parse([])
        _robots[root] = rp
    return _robots[root].can_fetch(UA, url)


def request(method: str, url: str, **kwargs):
    host = urlparse(url).netloc
    with _host_locks[host]:
        if not allowed(url):
            raise PermissionError(f"robots.txt disallows {url}")
        wait = _host_last.get(host, 0) + HOST_DELAY - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            return requests.request(method, url, headers=HEADERS, timeout=TIMEOUT, **kwargs)
        finally:
            _host_last[host] = time.monotonic()


def get_page(url: str):
    """(final url, html) for a page, from the run's cache when it was read recently."""
    key = norm(url)
    with _page_lock:
        if key in _page_cache:
            _page_cache.move_to_end(key)
            return _page_cache[key]
    page = _fetch_page(url)
    with _page_lock:
        _page_cache[key] = page
        while len(_page_cache) > PAGE_CACHE_SIZE:
            _page_cache.popitem(last=False)
    return page


def _fetch_page(url: str):
    try:
        resp = request("GET", url, allow_redirects=True, stream=True)
        if resp.status_code >= 400:
            raise Unreachable(f"{resp.status_code} for {url}")
        if "html" not in resp.headers.get("Content-Type", "html"):
            raise Unreachable(f"not html: {url}")
        body = resp.raw.read(MAX_BYTES, decode_content=True)
        return resp.url, body.decode(resp.encoding or "utf-8", errors="ignore")
    except requests.RequestException as exc:
        require_online()  # raises if our own connection is down, so this is retried, not saved
        raise Unreachable(f"{type(exc).__name__} for {url}") from exc


def get_json(url: str, body=None):
    resp = request("POST" if body is not None else "GET", url, json=body)
    resp.raise_for_status()
    return resp.json()
