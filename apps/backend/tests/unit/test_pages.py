"""Changelog and product page extraction and comparison."""

from comi_worker.diff import FieldSnapshot, compare_releases, compare_sections
from comi_worker.extract.pages import extract_changelog, extract_product


def releases(html):
    return [(f.plan_name, f.date) for f in extract_changelog(html).fields]


def snaps(extraction):
    return [FieldSnapshot(f.field_key, f.plan_key, f.normalized(), f.confidence, f.method) for f in extraction.fields]


def changelog(*entries):
    return extract_changelog("<main><h1>Changelog</h1>" + "".join(
        f"<article><time datetime='{d}'>x</time><h2>{t}</h2><p>{b}</p></article>" for t, d, b in entries) + "</main>")


def product(*sections):
    return extract_product("<main><h1>Acme</h1>" + "".join(
        f"<section><h2>{t}</h2><p>{b}</p></section>" for t, b in sections) + "</main>")


def test_changelog_layouts():
    # Containers with a <time>; sub-headings are not releases.
    assert releases("<main><h1>News</h1><article><time datetime='2026-12-10T09:00Z'>Dec 10</time><h2>Faster search</h2>"
                    "<h3>Fixes</h3><p>a</p></article><article><time datetime='2026-12-01'>Dec 1</time><h2>API keys</h2>"
                    "<p>b</p></article></main>") == [("Faster search", "2026-12-10"), ("API keys", "2026-12-01")]
    # Keep-a-changelog headings.
    assert releases("<h1>Changelog</h1><h2>[2.3.0] - 2026-12-01</h2><h3>Added</h3><ul><li>X</li></ul>"
                    "<h2>[2.2.0] - 2026-11-01</h2><h3>Fixed</h3><ul><li>Y</li></ul>"
                    ) == [("2.3.0", "2026-12-01"), ("2.2.0", "2026-11-01")]
    # Month headings with the releases underneath.
    assert releases("<h2>December 2026</h2><h3>Dark mode</h3><p>a</p><h3>SSO</h3><h2>Nov 2026</h2><h3>Exports</h3>"
                    ) == [("Dark mode", "2026-12-01"), ("SSO", "2026-12-01"), ("Exports", "2026-11-01")]
    # Date-only headings take their first line; the date may also sit above a flat heading.
    assert releases("<h2>December 3, 2026</h2><ul><li>Added webhooks</li></ul><h2>3 Nov 2026</h2><p>Fixed login</p>"
                    ) == [("Added webhooks", "2026-12-03"), ("Fixed login", "2026-11-03")]
    assert releases("<h1>C</h1><p>Dec 3, 2026</p><h2>Aaa</h2><p>q</p><p>Dec 1, 2026</p><h2>Bbb</h2><p>w</p>"
                    ) == [("Aaa", "2026-12-03"), ("Bbb", "2026-12-01")]


def test_a_page_without_dates_or_versions_is_not_a_changelog():
    page = extract_changelog("<h1>About</h1><h2>Team</h2><p>Us</p><h2>Office</h2><p>Here</p>")
    assert page.status == "empty" and page.warnings


def test_new_release_is_the_only_changelog_change():
    base = changelog(("B", "2026-12-02", "b"), ("A", "2026-12-01", "a"))
    # C is new, A left the page, B's text was edited.
    now = changelog(("C", "2026-12-09", "c"), ("B", "2026-12-02", "edited"))
    [change] = compare_releases(snaps(base), snaps(now), now.status)
    assert (change.event_type, change.new_value["title"], change.old_value) == ("release", "C", None)
    # An older entry sliding into view is not a release; a corrected title isn't either.
    older = changelog(("B", "2026-12-02", "b"), ("A", "2026-12-01", "a"), ("Z", "2026-11-01", "z"))
    assert compare_releases(snaps(base), snaps(older), older.status) == []
    typo = changelog(("Better serch filters", "2026-12-02", "b"))
    fixed = changelog(("Better search filters", "2026-12-02", "b"))
    assert compare_releases(snaps(typo), snaps(fixed), fixed.status) == []
    v1, v2 = changelog(("Version 2.3", "2026-12-02", "")), changelog(("Version 2.4", "2026-12-02", ""))
    assert len(compare_releases(snaps(v1), snaps(v2), v2.status)) == 1


def test_non_latin_titles_get_distinct_keys():
    page = changelog(("日本語対応", "2026-12-02", "b"), ("検索の改善", "2026-12-02", "a"))
    assert len({f.field_key for f in page.fields}) == 2


def test_product_sections_ignore_menus_and_noise():
    page = extract_product(
        "<header><h2>Menu</h2></header><nav><h3>Links</h3></nav><main><h1>Acme</h1><p>Plan work.</p>"
        "<section><h2>Boards</h2><p>See work move. More detail follows after this first sentence.</p></section>"
        "<section><h2>Reports</h2><p>Charts.</p></section><div class='cookie-banner'><h2>Cookies</h2></div></main>"
        "<footer><h3>Legal</h3></footer>")
    assert [f.plan_name for f in page.fields] == ["Acme", "Boards", "Reports"] and page.status == "complete"


def test_product_changes_and_redesign():
    base = product(("Boards", "One."), ("Reports", "Two."), ("Alerts", "Three."))
    now = product(("Boards", "One, faster."), ("Reports", "Two."), ("Agents", "New."))
    got = [(c.old_value and c.old_value["title"], c.new_value and c.new_value["title"])
           for c in compare_sections(snaps(base), snaps(now), now.status)]
    assert got == [("Boards", "Boards"), (None, "Agents"), ("Alerts", None)]
    redesign = product(*[(f"Thing {i}", "x") for i in range(12)])
    [event] = compare_sections(snaps(base), snaps(redesign), redesign.status)
    assert event.field_key == "page" and event.new_value["changes"] == 15
    # Sections missing from a partly loaded page are not removals.
    partial = product(("Boards", "One."))
    assert partial.status == "partial" and compare_sections(snaps(base), snaps(partial), partial.status) == []
