from __future__ import annotations

import re

import pytest

from techradar.exams.answer_keys import (
    load_capture_pattern,
    matching_links,
    render_answer_key_notice,
)


def test_matching_links_only_pattern_and_absolute():
    html = '<a href="/res/ans_key_cgl.pdf">Key</a><a href="https://evil.example/answer.pdf">x</a>'
    assert matching_links(
        html,
        "https://ssc.gov.in/notices",
        re.compile(r"^https://ssc\.gov\.in/.+ans.+\.pdf$"),
    ) == ["https://ssc.gov.in/res/ans_key_cgl.pdf"]


def test_pattern_must_anchor_official_host():
    # Official hosts accepted
    pat1 = load_capture_pattern(r"^https://ssc\.gov\.in/.+answer.+\.pdf$")
    assert isinstance(pat1, re.Pattern)
    pat2 = load_capture_pattern(r"^https://gate2024\.iisc\.ac\.in/.+\.pdf$")
    assert isinstance(pat2, re.Pattern)
    pat3 = load_capture_pattern(r"^https://ibps\.in/.+\.pdf$")
    assert isinstance(pat3, re.Pattern)

    # Non-official or unanchored rejected with ValueError
    with pytest.raises(ValueError):
        load_capture_pattern(r"^https://free-pdfs\.example/.+\.pdf$")
    with pytest.raises(ValueError):
        load_capture_pattern(r".+answer.+\.pdf")
    with pytest.raises(ValueError):
        load_capture_pattern(r"http://ssc.gov.in/answer.pdf")
    with pytest.raises(ValueError):
        load_capture_pattern(r"^https://.*\.gov\.in/.+\.pdf$")


def test_matching_links_deduplication_and_order():
    html = """
    <div>
        <a href="/doc1.pdf">Doc 1</a>
        <a href="/doc2.pdf">Doc 2</a>
        <a href="/doc1.pdf">Doc 1 Repeat</a>
        <a href="/doc3.pdf">Doc 3</a>
    </div>
    """
    pat = re.compile(r"^https://ssc\.gov\.in/doc\d\.pdf$")
    links = matching_links(html, "https://ssc.gov.in/list", pat)
    assert links == [
        "https://ssc.gov.in/doc1.pdf",
        "https://ssc.gov.in/doc2.pdf",
        "https://ssc.gov.in/doc3.pdf",
    ]


def test_matching_links_capped_at_20():
    html = "".join(f'<a href="/ans_{i}.pdf">Key {i}</a>' for i in range(50))
    pat = re.compile(r"^https://ssc\.gov\.in/ans_\d+\.pdf$")
    links = matching_links(html, "https://ssc.gov.in", pat)
    assert len(links) == 20
    assert links[0] == "https://ssc.gov.in/ans_0.pdf"
    assert links[19] == "https://ssc.gov.in/ans_19.pdf"


def test_render_answer_key_notice():
    msg = render_answer_key_notice("cgl_2025_tier1_key.pdf", "ssc cgl")
    assert msg == "New answer key saved: cgl_2025_tier1_key.pdf (SSC CGL). It's in your library."


# --- attack tests (wire/exam-intake): the offline parts of Task 6b ---------------------


@pytest.mark.parametrize(
    "pattern",
    [
        # alternation after an official host lets any site through
        r"^https://ssc\.gov\.in/x|https://evil\.example/.+\.pdf$",
        r"^https://ssc\.gov\.in/(a|b)\.pdf$",
        # an unescaped dot matches any character: sscXgov.in is someone else's domain
        r"^https://ssc.gov.in/.+\.pdf$",
        # the official name is only a fragment, userinfo or query of another host
        r"^https://evil\.example#ssc\.gov\.in/.+\.pdf$",
        r"^https://evil\.example\@ssc\.gov\.in/.+\.pdf$",
        # a port, no path at all, or an official name as a prefix of another host
        r"^https://ssc\.gov\.in:8443/.+\.pdf$",
        r"^https://ssc\.gov\.in",
        r"^https://ssc\.gov\.in\.evil\.example/.+\.pdf$",
    ],
)
def test_capture_pattern_bypasses_are_refused(pattern: str):
    with pytest.raises(ValueError):
        load_capture_pattern(pattern)


def test_matching_links_keep_only_https_official_hosts_even_if_the_pattern_is_loose():
    html = (
        '<a href="https://evil.example/answer.pdf">1</a>'
        '<a href="http://ssc.gov.in/answer.pdf">2</a>'
        '<a href="https://user@ssc.gov.in/answer.pdf">3</a>'
        '<a href="https://ssc.gov.in:8443/answer.pdf">4</a>'
        '<a href="javascript:alert(1)//answer.pdf">5</a>'
        '<a href="https://ssc.gov.in/answer.pdf">6</a>'
    )
    loose = re.compile(r"answer\.pdf")  # never produced by load_capture_pattern
    assert matching_links(html, "https://ssc.gov.in/n", loose) == ["https://ssc.gov.in/answer.pdf"]


def test_matching_links_bounds_hostile_pages():
    pat = re.compile(r"^https://ssc\.gov\.in/k\d+\.pdf$")
    long_href = "/k1.pdf?" + "a" * 5000
    html = f'<a href="{long_href}">x</a>' + '<a href="/k2.pdf">y</a>'
    assert matching_links(html, "https://ssc.gov.in/", pat) == ["https://ssc.gov.in/k2.pdf"]
    huge = "<a href='/x.pdf'>x</a>" * 300_000 + '<a href="/k3.pdf">z</a>'
    assert matching_links(huge, "https://ssc.gov.in/", pat) == []  # past the page cap


def test_notice_cleans_a_hostile_file_name():
    msg = render_answer_key_notice("key‮\n\x1b[31mfdp.exe" + "x" * 500, "ssc\ncgl")
    assert "\n" not in msg and "\x1b" not in msg and "‮" not in msg
    assert len(msg) < 250 and "(SSC CGL)" in msg


class _FakeAkResp:
    def __init__(self, status_code: int, body: bytes, content_type: str) -> None:
        self.status_code = status_code
        self.content = body
        self.headers = {"content-type": content_type}


class _FakeAkClient:
    def __init__(self, responses: dict[str, _FakeAkResp]) -> None:
        self.responses = responses
        self.calls: list[str] = []

    async def get(self, url: str, **kwargs) -> _FakeAkResp:
        self.calls.append(url)
        return self.responses[url]


async def test_capture_answer_keys_fails_closed_when_not_allowlisted(tmp_path):
    from techradar.exams.answer_keys import capture_answer_keys
    from techradar.security.urls import UrlRejected

    client = _FakeAkClient({})
    with pytest.raises(UrlRejected) as exc_info:
        await capture_answer_keys(
            "https://ssc.gov.in/notices",
            r"^https://ssc\.gov\.in/.+\.pdf$",
            "ssc cgl",
            client,
            frozenset({"rbi.org.in"}),
            tmp_path,
        )
    assert exc_info.value.reason == "not_allowlisted"
    assert client.calls == []


async def test_capture_answer_keys_downloads_official_pdf_and_deduplicates(tmp_path):
    from techradar.exams.answer_keys import capture_answer_keys

    watch = "https://ssc.gov.in/notices"
    pdf_url = "https://ssc.gov.in/res/answer_key_2026.pdf"
    fake_pdf = b"%PDF-1.7\nfake answer key content\n%%EOF"
    html = (
        '<a href="/res/answer_key_2026.pdf">Key</a>'
        '<a href="https://evil.example/answer_key.pdf">Evil</a>'
    )
    client = _FakeAkClient(
        {
            watch: _FakeAkResp(200, html.encode(), "text/html"),
            pdf_url: _FakeAkResp(200, fake_pdf, "application/pdf"),
        }
    )
    seen: set[str] = set()
    saved = await capture_answer_keys(
        watch,
        r"^https://ssc\.gov\.in/.+answer.+\.pdf$",
        "SSC CGL",
        client,
        frozenset({"ssc.gov.in"}),
        tmp_path,
        seen_urls=seen,
        year=2026,
    )
    assert len(saved) == 1
    assert saved[0].read_bytes() == fake_pdf
    assert saved[0].parent == tmp_path / "answer_keys" / "ssc_cgl" / "2026"
    assert seen == {pdf_url}

    saved_again = await capture_answer_keys(
        watch,
        r"^https://ssc\.gov\.in/.+answer.+\.pdf$",
        "SSC CGL",
        client,
        frozenset({"ssc.gov.in"}),
        tmp_path,
        seen_urls=seen,
        year=2026,
    )
    assert saved_again == []


async def test_capture_answer_keys_ignores_non_pdf_magic(tmp_path):
    from techradar.exams.answer_keys import capture_answer_keys

    watch = "https://ssc.gov.in/notices"
    pdf_url = "https://ssc.gov.in/res/answer_key.pdf"
    client = _FakeAkClient(
        {
            watch: _FakeAkResp(200, b'<a href="/res/answer_key.pdf">Key</a>', "text/html"),
            pdf_url: _FakeAkResp(200, b"<html>not a pdf</html>", "application/pdf"),
        }
    )
    saved = await capture_answer_keys(
        watch,
        r"^https://ssc\.gov\.in/.+answer.+\.pdf$",
        "ssc",
        client,
        frozenset({"ssc.gov.in"}),
        tmp_path,
        year=2026,
    )
    assert saved == []


def test_answer_keys_never_imports_parser_packages():
    import ast
    from pathlib import Path

    source = (Path(__file__).resolve().parents[2] / "src/techradar/exams/answer_keys.py").read_text(
        encoding="utf-8"
    )
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    for forbidden in ("docling", "rapidocr", "techradar.parser"):
        assert not any(m == forbidden or m.startswith(f"{forbidden}.") for m in imported)
