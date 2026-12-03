from pathlib import Path

import pytest
import yaml

from src.signals import site_vendors as sv
from src.signals import web

PARAMS = {
    "categories": {"scheduling": "Scheduling", "payroll": "Payroll", "chat": "Web chat"},
    "vendors": [
        {"name": "Acme Schedule", "category": "scheduling", "domains": ["acmeschedule.example"]},
        {"name": "Bolt Pay", "category": "payroll", "domains": ["boltpay.example"]},
        {"name": "Chatty", "category": "chat", "domains": ["cdn.chatty.example"], "phrases": ["Powered by Chatty"]},
    ],
    "page_words": ["login", "portal"],
    "max_pages": 4,
}


@pytest.fixture
def site(monkeypatch):
    """Serve fixture pages instead of the network, and start each test with empty caches."""
    pages = {}

    def get_page(url):
        if url not in pages:
            raise web.Unreachable(url)
        if pages[url] is PermissionError:
            raise PermissionError(url)
        return url, pages[url]

    monkeypatch.setattr(web, "get_page", get_page)
    monkeypatch.setattr(sv, "_site_cache", {})
    return pages


def test_detects_by_link_script_and_phrase(site):
    site["https://biz.example"] = """
      <a href="https://app.acmeschedule.example/login">Staff login</a>
      <script src="https://cdn.chatty.example/widget.js"></script>
    """
    out = sv.fetch({"website": "biz.example"}, PARAMS)
    assert out["vendors_status"] == "detected"
    assert out["vendors_found"] == "Acme Schedule; Chatty"
    assert out["vendor_scheduling"] == "Acme Schedule" and out["vendor_chat"] == "Chatty"
    assert out["vendor_payroll"] is None
    assert out["vendors_evidence_url"] == "https://biz.example"

    phrase_only = [("https://x.example", "<footer>powered by chatty</footer>")]
    assert set(sv.match_vendors(phrase_only, PARAMS["vendors"])) == {"Chatty"}


def test_domain_must_be_the_host_or_a_subdomain():
    vendors = [{"name": "Acme", "category": "scheduling", "domains": ["acme.com"]}]
    for html in ('<a href="https://myacme.com">', '<a href="https://acme.com.au">', '<a href="https://acme.company">',
                 "<p>acme-com</p>"):
        assert sv.match_vendors([("u", html)], vendors) == {}, html
    for html in ('<a href="https://acme.com">', '<a href="https://app.acme.com/x">', "src='//ACME.COM/a.js'"):
        assert set(sv.match_vendors([("u", html)], vendors)) == {"Acme"}, html


def test_phrase_matches_visible_text_only_as_whole_words():
    vendors = [{"name": "Chatty", "category": "chat", "phrases": ["Chatty"]}]
    assert sv.match_vendors([("u", "<p>chattyness</p>")], vendors) == {}
    assert sv.match_vendors([("u", "<script>var Chatty = 1;</script><p>hello</p>")], vendors) == {}
    assert set(sv.match_vendors([("u", "<p>Chat with us (Chatty)</p>")], vendors)) == {"Chatty"}


def test_reads_portal_and_careers_pages_but_never_another_site(site):
    site["https://biz.example"] = """
      <a href="/careers">Careers</a>
      <a href="/employee-portal">Employees</a>
      <a href="https://elsewhere.example/login">Partner login</a>
    """
    site["https://biz.example/careers"] = "<p>Join us</p>"
    site["https://biz.example/employee-portal"] = '<iframe src="https://boltpay.example/sso"></iframe>'
    site["https://elsewhere.example/login"] = '<a href="https://acmeschedule.example">'
    out = sv.fetch({"website": "https://biz.example"}, PARAMS)
    assert out["vendors_found"] == "Bolt Pay"
    assert out["vendors_evidence_url"] == "https://biz.example/employee-portal"


def test_max_pages_caps_reading(site):
    site["https://biz.example"] = '<a href="/login">Login</a><a href="/portal">Portal</a>'
    site["https://biz.example/login"] = "<p>nothing</p>"
    site["https://biz.example/portal"] = '<a href="https://boltpay.example">'
    out = sv.fetch({"website": "biz.example"}, dict(PARAMS, max_pages=2))
    assert out["vendors_status"] == "none_found"


@pytest.mark.parametrize("pages,expected", [
    ({}, "site_unreachable"),
    ({"https://biz.example": PermissionError}, "robots_disallowed"),
    ({"https://biz.example": "<p>plain site</p>"}, "none_found"),
])
def test_could_not_check_is_kept_apart_from_none_found(site, pages, expected):
    site.update(pages)
    out = sv.fetch({"website": "biz.example"}, PARAMS)
    assert out["vendors_status"] == expected and out["vendors_found"] is None


def test_no_website_fetches_nothing(site):
    out = sv.fetch({"website": ""}, PARAMS)
    assert out["vendors_status"] == "no_website"
    assert set(out) == {"vendors_status", "vendors_found", "vendor_scheduling", "vendor_payroll", "vendor_chat",
                        "vendors_evidence_url"}


def test_category_columns_follow_config(site):
    params = dict(PARAMS, categories={"anything_new": "New"},
                  vendors=[{"name": "Acme Schedule", "category": "anything_new", "domains": ["acmeschedule.example"]}])
    site["https://biz.example"] = '<a href="https://acmeschedule.example">'
    out = sv.fetch({"website": "biz.example"}, params)
    assert out["vendor_anything_new"] == "Acme Schedule"


def test_bad_config_fails_loudly():
    with pytest.raises(ValueError):
        sv.validate(dict(PARAMS, vendors=[{"name": "X", "category": "unknown", "domains": ["x.example"]}]))
    with pytest.raises(ValueError):
        sv.validate(dict(PARAMS, vendors=[{"name": "X", "category": "payroll"}]))
    with pytest.raises(ValueError):
        sv.validate({"vendors": []})


def test_shared_page_cache_fetches_a_page_once(monkeypatch):
    calls = []
    monkeypatch.setattr(web, "_page_cache", web.OrderedDict())
    monkeypatch.setattr(web, "_fetch_page", lambda url: calls.append(url) or (url, "<p>x</p>"))
    web.get_page("https://biz.example/")
    web.get_page("https://www.biz.example")
    assert calls == ["https://biz.example/"]


VERTICALS = sorted(p.parent.name for p in Path(__file__).parent.parent.glob("config/verticals/*/signals.yaml"))


def _cfg(vertical, name):
    return yaml.safe_load(open(Path(__file__).parent.parent / "config" / "verticals" / vertical / name))


@pytest.mark.parametrize("vertical", VERTICALS)
def test_each_vertical_wires_vendors_through(vertical):
    signal = _cfg(vertical, "signals.yaml")["signals"].get("site_vendors")
    if signal is None:
        pytest.skip("vertical does not run site_vendors")
    sv.validate(signal)
    assert all(v.get("evidence") for v in signal["vendors"]), "every vendor needs an evidence page"

    watched = {w["column"] for w in _cfg(vertical, "triggers.yaml")["watch"]}
    assert {f"vendor_{k}" for k in signal["categories"]} <= watched

    public = {f["from"]: f for f in _cfg(vertical, "public.yaml")["fields"]}
    assert public["vendors_found"]["publish"] == "hidden" and public["vendors_found"]["hide_in_text"]
    assert "vendors_evidence_url" not in public  # the account's own site

    from src.brief import build_facts
    brief = _cfg(vertical, "brief.yaml")
    row = {k: "" for k in ("license_type", "npi_enrolled_year", "npi_age_years", "address", "city", "state", "zip",
                           "phone", "website", "entity_id", "jobs_status", "jobs_ats", "jobs_total", "source")}
    row.update(vendors_status="detected", vendors_found="Acme; Bolt Pay",
               vendors_evidence_url="https://biz.example/login", signals_fetched_at="2026-12-03T00:00:00")
    vendor_facts = [f for f in build_facts(row, brief) if "Acme; Bolt Pay" in f["text"]]
    assert len(vendor_facts) == 1 and vendor_facts[0]["source_url"] == "https://biz.example/login"
    assert {"switched", "contract", "renewal"} <= set(brief["claim_words"])
