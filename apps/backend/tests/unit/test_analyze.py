from comi_worker.analyze import candidate_urls, classify_input, highlights, text_to_html, _plans
from comi_worker.extract.pricing import extract_pricing


def test_classify_input():
    assert classify_input("https://acme.com/pricing") == "url"
    assert classify_input("acme.com") == "url"
    assert classify_input("http://127.0.0.1:8080/x") == "url"
    assert classify_input("Acme Boards") == "name"
    assert classify_input("<div class='plan'><h3>Pro</h3></div>") == "html"
    assert classify_input("Pro\n$29 / month") == "text"
    assert classify_input("   ") == "invalid"


def test_candidate_urls():
    assert candidate_urls("acme.com", "url") == [
        "https://acme.com/pricing", "https://acme.com/plans", "https://acme.com/"]
    assert candidate_urls("https://acme.com/en/pricing", "url") == ["https://acme.com/en/pricing"]
    assert candidate_urls("Acme Boards", "name")[0] == "https://acmeboards.com/pricing"


PASTED_BLOCKS = """Starter
Free
Up to 3 projects

Team
$12 per user / month
14-day free trial

Business
$49 / month

Enterprise
Contact sales
"""

PASTED_TIGHT = """Basic
$9/mo
Plus
$19/mo
"""


def _analyze_text(text):
    return _plans(extract_pricing(text_to_html(text)))


def test_pasted_text_blocks():
    plans = {p.name: p for p in _analyze_text(PASTED_BLOCKS)}
    assert list(plans) == ["Starter", "Team", "Business", "Enterprise"]
    assert plans["Starter"].kind == "free"
    assert plans["Team"].price == "$12 per user / month" and plans["Team"].trial_days == 14
    assert plans["Business"].amount_minor == 4900
    assert plans["Enterprise"].kind == "contact_sales"


def test_pasted_text_without_blank_lines():
    plans = _analyze_text(PASTED_TIGHT)
    assert [(p.name, p.price) for p in plans] == [("Basic", "$9 / month"), ("Plus", "$19 / month")]


def test_highlights():
    out = highlights(_analyze_text(PASTED_BLOCKS))
    assert out[0] == "4 plans found"
    assert "Has a free plan" in out
    assert "Cheapest paid plan: Team at $12 per user / month" in out
    assert "Has a sales-led (contact us) tier" in out
    assert "Free trial: 14 days" in out


# ------------------------------------------------- names, sites, budget

from types import SimpleNamespace  # noqa: E402

from comi_worker.analyze import analyze, name_from_host, origin_of, resolving_sites  # noqa: E402
from comi_worker.fetch import RequestBudget  # noqa: E402
from comi_worker.safety import UnsafeURLError  # noqa: E402


def _resolver(known):
    def resolve(host, port):
        if host not in known:
            raise UnsafeURLError("dns_failure", host)
        return known[host]
    return resolve


def _fetcher(known):
    """Enough of SafeFetcher for name resolution; any fetch is a test failure."""
    def fetch(*_a, **_k):
        raise AssertionError("no page should be fetched")
    return SimpleNamespace(resolver=_resolver(known), settings=SimpleNamespace(private_host_allowlist=set()),
                           fetch=fetch)


def test_origin_and_name_from_host():
    assert origin_of("https://Acme.com:8443/pricing?x=1") == "https://acme.com:8443"
    assert name_from_host("https://www.acme-boards.io/pricing") == "Acme boards"
    assert name_from_host("http://127.0.0.1:8910/acme/pricing") == "127.0.0.1"


def test_name_resolving_to_several_sites_asks_the_user_to_choose():
    fetcher = _fetcher({"acme.com": ["93.184.216.34"], "acme.io": ["93.184.216.35"]})
    result = analyze("Acme", fetcher)
    assert result.input_kind == "name" and result.status == "choose"
    assert result.candidates == ["https://acme.com", "https://acme.io"]
    assert result.competitor_name == "Acme" and not result.can_track and not result.plans


def test_name_resolving_to_nothing_asks_for_a_link():
    result = analyze("Nowhere Labs", _fetcher({}))
    assert result.status == "not_found" and "link" in result.message
    assert result.competitor_name == "Nowhere Labs"


def test_private_addresses_are_not_candidates():
    fetcher = _fetcher({"acme.com": ["10.0.0.1"], "acme.ai": ["93.184.216.34"]})
    urls = ["https://acme.com/pricing", "https://acme.io/pricing", "https://acme.ai/pricing"]
    assert resolving_sites(urls, fetcher) == ["https://acme.ai"]


def test_spent_budget_stops_before_fetching():
    fetcher = _fetcher({"acme.com": ["93.184.216.34"]})
    result = analyze("https://acme.com/pricing", fetcher, robots=SimpleNamespace(),
                     budget=RequestBudget(0))
    assert result.status == "not_found"
    assert "request budget for this analysis used up" in result.warnings


def test_pasted_text_never_fetches():
    result = analyze("Pro\n$29 / month\n\nTeam\n$99 / month", _fetcher({}))
    assert result.input_kind == "text" and len(result.plans) == 2
    assert result.source_url is None and result.website is None and not result.can_track
