"""
Signal: which software vendors an account's own website links to or embeds.

Reads the homepage, the careers page if one is linked, and a few more first-party pages
whose link text matches `page_words` (for example a staff login or client portal link),
then matches each vendor's patterns against those pages. Everything about vendors comes
from the vertical's signals.yaml, so this module knows no vendor and no vertical:

  categories:  {key: label}. Each key becomes a column vendor_<key>, present even when empty
  vendors:     list of {name, category, domains, phrases, evidence}
                 domains  matched anywhere in the page source (links, script and iframe
                          sources, inline scripts) as a whole host name or a subdomain of it,
                          so "example.com" matches "app.example.com" but not
                          "myexample.com" or "example.com.au"
                 phrases  optional, matched in the page's visible text as whole words,
                          case ignored
                 evidence the public page where the pattern was seen; not read here
  page_words:  link texts or path words that point to first-party pages worth reading
  max_pages:   pages read per site, homepage included (default 4)

fetch(account, params) -> dict with keys:
  vendors_status        how far the check got, so "none found" is never confused with
                        "not checked":
                          no_website         no website on file; nothing was fetched
                          site_unreachable   the homepage did not respond, while our own
                                             connection was working
                          robots_disallowed  the site's robots.txt asks crawlers not to fetch it
                          none_found         pages read, no configured vendor seen
                          detected           at least one configured vendor seen
  vendors_found         vendor names seen, sorted, "; "-joined
  vendor_<category>     the vendor names seen in that category, "; "-joined
  vendors_evidence_url  the first page read on which a vendor was seen (the account's own site)

What this shows is what the pages showed on the day they were read: a link or an embed.
It does not show a purchase, a contract, how much the vendor is used, or for how long.
"""

import re
import threading
from collections import defaultdict
from urllib.parse import urljoin, urlparse

from src.signals import web
from src.signals.careers_page import _SKIP_EXT, _career_links

DEFAULT_MAX_PAGES = 4

_site_locks = defaultdict(threading.Lock)
_site_cache = {}
_STRIP = re.compile(r"<(script|style|noscript)\b.*?</\1\s*>|<[^>]+>", re.S | re.I)


def validate(params: dict) -> None:
    categories = params.get("categories") or {}
    if not categories:
        raise ValueError("site_vendors: no categories configured")
    for v in params.get("vendors") or []:
        if not v.get("name") or v.get("category") not in categories:
            raise ValueError(f"site_vendors: vendor {v.get('name')!r} needs a name and a category from {sorted(categories)}")
        if not (v.get("domains") or v.get("phrases")):
            raise ValueError(f"site_vendors: vendor {v['name']!r} has no domains or phrases")


def fetch(account: dict, params: dict) -> dict:
    validate(params)
    categories = params["categories"]
    result = {"vendors_status": "no_website", "vendors_found": None}
    for key in categories:
        result[f"vendor_{key}"] = None
    result["vendors_evidence_url"] = None

    url = (account.get("website") or "").strip()
    if not url:
        return result
    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    pages = _read_cached(url, tuple(params.get("page_words") or ()), int(params.get("max_pages", DEFAULT_MAX_PAGES)))
    if isinstance(pages, str):
        result["vendors_status"] = pages
        return result

    seen = match_vendors(pages, params.get("vendors") or [])
    if not seen:
        result["vendors_status"] = "none_found"
        return result

    result["vendors_status"] = "detected"
    result["vendors_found"] = "; ".join(sorted(seen))
    for key in categories:
        names = sorted(name for name, (cat, _) in seen.items() if cat == key)
        result[f"vendor_{key}"] = "; ".join(names) or None
    result["vendors_evidence_url"] = min(seen.values(), key=lambda v: v[1])[1][1]
    return result


def match_vendors(pages: list, vendors: list) -> dict:
    """{vendor name: (category, (page index, page url))} for the first page each vendor is on."""
    seen = {}
    compiled = [(v, [domain_pattern(d) for d in v.get("domains") or []],
                 [phrase_pattern(p) for p in v.get("phrases") or []]) for v in vendors]
    for index, (page_url, html) in enumerate(pages):
        source = html.lower()
        text = None
        for vendor, domains, phrases in compiled:
            if vendor["name"] in seen:
                continue
            hit = any(p.search(source) for p in domains)
            if not hit and phrases:
                text = text if text is not None else visible_text(html)
                hit = any(p.search(text) for p in phrases)
            if hit:
                seen[vendor["name"]] = (vendor["category"], (index, page_url))
    return seen


def domain_pattern(domain: str) -> re.Pattern:
    domain = domain.lower().strip().strip(".")
    return re.compile(r"(?<![a-z0-9-])" + re.escape(domain) + r"(?![a-z0-9-]|\.[a-z0-9])")


def phrase_pattern(phrase: str) -> re.Pattern:
    return re.compile(r"(?<!\w)" + re.escape(phrase.strip()) + r"(?!\w)", re.I)


def visible_text(html: str) -> str:
    return " ".join(_STRIP.sub(" ", html).split())


def _read_cached(url: str, page_words: tuple, max_pages: int):
    key = web.norm(url)
    with _site_locks[key]:
        if key not in _site_cache:
            _site_cache[key] = read_site(url, page_words, max_pages)
        return _site_cache[key]


def read_site(url: str, page_words: tuple, max_pages: int):
    """[(page url, html), ...] with the homepage first, or a status string if it could not be read."""
    try:
        home_url, home_html = web.get_page(url)
    except PermissionError:
        return "robots_disallowed"
    except web.Unreachable:
        return "site_unreachable"

    base = web.base_domain(home_url)
    pages = [(home_url, home_html)]
    seen = {web.norm(home_url), web.norm(url)}
    queue = _career_links(home_url, home_html, base, set(seen))[:1] + extra_links(home_url, home_html, base, page_words)
    for link in queue:
        if len(pages) >= max_pages:
            break
        if web.norm(link) in seen:
            continue
        seen.add(web.norm(link))
        try:
            pages.append(web.get_page(link))
        except (PermissionError, web.Unreachable):
            continue
    return pages


def extra_links(page_url: str, html: str, base: str, page_words: tuple) -> list:
    """First-party links whose text or path contains one of page_words, shortest path first."""
    words = [w.lower() for w in page_words]
    found = {}
    for href, text in web.links(html):
        if not words or href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        link = urljoin(page_url, href).split("#")[0]
        parsed = urlparse(link)
        if parsed.scheme not in ("http", "https") or web.base_domain(link) != base:
            continue
        if parsed.path.lower().endswith(_SKIP_EXT):
            continue
        label = " ".join(text.lower().split())
        if any(w in label or w in parsed.path.lower() for w in words):
            found.setdefault(link, len(parsed.path))
    return sorted(found, key=found.get)
