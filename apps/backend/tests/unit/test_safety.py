import pytest

from comi_worker.safety import UnsafeURLError, check_url, is_public_address, normalize_url


def fake_resolver(mapping):
    def resolve(host, port):
        return mapping[host]
    return resolve


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("HTTPS://Example.COM", "https://example.com/"),
        ("https://example.com:443/pricing/", "https://example.com/pricing/"),
        ("https://example.com/a/./b/../pricing#plans", "https://example.com/a/pricing"),
        ("https://example.com/pricing?utm_source=x&currency=EUR&plan=pro", "https://example.com/pricing?currency=EUR&plan=pro"),
        ("https://bücher.example/preise", "https://xn--bcher-kva.example/preise"),
    ],
)
def test_normalize_preserves_meaningful_query(raw, expected):
    assert normalize_url(raw).url == expected


@pytest.mark.parametrize(
    "raw,reason",
    [
        ("ftp://example.com/x", "unsafe_scheme"),
        ("file:///etc/passwd", "unsafe_scheme"),
        ("javascript:alert(1)", "unsafe_scheme"),
        ("https://user:pass@example.com/", "credentials_in_url"),
        ("https://example.com:8080/", "non_default_port"),
        ("https://exa\nmple.com/", "invalid_url"),
        ("", "invalid_url"),
    ],
)
def test_normalize_rejects(raw, reason):
    with pytest.raises(UnsafeURLError) as exc:
        normalize_url(raw)
    assert exc.value.reason == reason


@pytest.mark.parametrize(
    "addr,public",
    [
        ("93.184.216.34", True),
        ("2606:2800:220:1:248:1893:25c8:1946", True),
        ("127.0.0.1", False),
        ("10.1.2.3", False),
        ("172.16.0.1", False),
        ("192.168.1.1", False),
        ("169.254.169.254", False),
        ("100.64.0.1", False),
        ("0.0.0.0", False),
        ("::1", False),
        ("fe80::1", False),
        ("fd00:ec2::254", False),
        ("::ffff:127.0.0.1", False),
        ("64:ff9b::7f00:1", False),
        ("224.0.0.1", False),
    ],
)
def test_public_address_classification(addr, public):
    assert is_public_address(addr) is public


def test_all_dns_answers_must_be_public():
    resolver = fake_resolver({"mixed.example": ["93.184.216.34", "10.0.0.5"]})
    with pytest.raises(UnsafeURLError) as exc:
        check_url("https://mixed.example/pricing", resolver)
    assert exc.value.reason == "non_public_address"


def test_public_destination_is_vetted():
    resolver = fake_resolver({"ok.example": ["93.184.216.34"]})
    dest = check_url("https://ok.example/pricing", resolver)
    assert dest.addresses == ("93.184.216.34",)


@pytest.mark.parametrize("url", [
    "http://localhost/", "http://metadata.google.internal/", "http://printer.local/", "http://intranet/",
    "http://169.254.169.254/latest/meta-data/", "http://[::1]/", "http://2130706433/",
])
def test_internal_destinations_rejected(url):
    with pytest.raises(UnsafeURLError):
        check_url(url)
