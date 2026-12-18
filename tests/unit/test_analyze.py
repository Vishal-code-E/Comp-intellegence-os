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
