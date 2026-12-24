from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from techradar.night.foundations import fill_foundation, replace_generated_block
from tests.fakes import FakeCompleter
from tests.night.hits import make_deps, make_hit, patch_retrieve

TODAY = date(2026, 11, 22)


def test_replace_generated_block_keeps_my_text() -> None:
    md = "# GDP\nmy notes\n<!-- generated:start -->\nold\n<!-- generated:end -->\nmore notes\n"
    out = replace_generated_block(md, "new")
    assert "my notes" in out
    assert "more notes" in out
    assert "old" not in out
    assert "new" in out


def test_without_markers_the_block_goes_after_the_first_heading() -> None:
    out = replace_generated_block("# GDP\nmy notes\n", "new")
    assert out.splitlines()[:5] == [
        "# GDP",
        "",
        "<!-- generated:start -->",
        "new",
        "<!-- generated:end -->",
    ]
    assert "my notes" in out
    assert replace_generated_block(out, "newer").count("<!-- generated:start -->") == 1


def _page(tmp_path: Path) -> Path:
    page = tmp_path / "foundations" / "economy" / "gdp.md"
    page.parent.mkdir(parents=True)
    page.write_text("# GDP\nMy own notes.\n", encoding="utf-8")
    return page


def _reply(explained: str = "GDP is output [C1].", citations: list[str] | None = None) -> str:
    return json.dumps(
        {
            "explained": explained,
            "key_points": ["Output of a country"],
            "citations": citations or ["C1"],
        }
    )


async def test_not_enough_sources(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _page(tmp_path)
    patch_retrieve(monkeypatch, [make_hit(1), make_hit(2)])
    deps = make_deps(FakeCompleter([]))
    res = await fill_foundation("foundations/economy/gdp.md", deps, tmp_path, today=TODAY)
    assert res == "not_enough_sources"


async def test_flagged_and_unverified_news_do_not_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _page(tmp_path)
    hits = [make_hit(1), make_hit(2, flagged=True), make_hit(3, kind="news", verified=False)]
    patch_retrieve(monkeypatch, hits)
    deps = make_deps(FakeCompleter([]))
    res = await fill_foundation("foundations/economy/gdp.md", deps, tmp_path, today=TODAY)
    assert res == "not_enough_sources" and deps.completer.calls == []


async def test_bad_citation_needs_review(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    page = _page(tmp_path)
    patch_retrieve(monkeypatch, [make_hit(1), make_hit(2), make_hit(3)])
    bad = _reply("GDP is output [C9].", ["C9"])
    deps = make_deps(FakeCompleter([bad]))
    res = await fill_foundation("foundations/economy/gdp.md", deps, tmp_path, today=TODAY)
    assert res == "needs_review"
    assert page.read_text(encoding="utf-8") == "# GDP\nMy own notes.\n"


async def test_filled_page_keeps_my_text_and_records_the_date(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = _page(tmp_path)
    patch_retrieve(monkeypatch, [make_hit(1), make_hit(2), make_hit(3)])
    deps = make_deps(FakeCompleter([_reply()]))
    res = await fill_foundation("foundations/economy/gdp.md", deps, tmp_path, today=TODAY)
    assert res == "updated"
    text = page.read_text(encoding="utf-8")
    assert "My own notes." in text and "GDP is output [C1]." in text
    assert "filled: '2026-11-22'" in text or "filled: 2026-11-22" in text
    assert "- [C1] Source 1" in text


async def test_a_path_outside_the_vault_is_refused(tmp_path: Path) -> None:
    deps = make_deps(FakeCompleter([]))
    assert await fill_foundation("../x.md", deps, tmp_path, today=TODAY) == "not_enough_sources"


def test_foundations_module_does_not_import_httpx() -> None:
    import sys

    assert "techradar.night.foundations" in sys.modules
    source = (Path(__file__).resolve().parents[2] / "src/techradar/night/foundations.py").read_text(
        encoding="utf-8"
    )
    assert "import httpx" not in source


class _FakeResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value

    def scalars(self):
        return self

    def all(self):
        return list(self._value)


class _FakeBgSession:
    def __init__(self, source_id: int | None, existing_hashes: set[str] | None = None) -> None:
        self.source_id = source_id
        self.existing_hashes = existing_hashes or set()
        self.added = []
        self.flushed = 0

    async def execute(self, stmt):
        sql = str(stmt)
        if "FROM techradar.sources" in sql:
            return _FakeResult(self.source_id)
        return _FakeResult(self.existing_hashes)

    def add(self, obj) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        self.flushed += 1


async def test_queue_background_uses_injectable_fetcher_and_deduplicates() -> None:
    from techradar.fetcher.wikipedia import WikipediaSummary
    from techradar.night.foundations import queue_background

    class _FakeFetcher:
        def __init__(self) -> None:
            self.titles: list[str] = []

        async def fetch_summary(self, title: str) -> WikipediaSummary:
            self.titles.append(title)
            return WikipediaSummary(
                title=title,
                extract=f"Summary of {title}",
                url=f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}",
            )

    session = _FakeBgSession(source_id=7)
    fetcher = _FakeFetcher()
    count = await queue_background(session, ["GDP", "gdp", "  ", "Repo Rate"], fetcher=fetcher)
    assert count == 2
    assert fetcher.titles == ["GDP", "Repo Rate"]
    assert len(session.added) == 2
    assert all(item.kind == "page" and item.status == "new" for item in session.added)
    assert session.flushed == 1


async def test_queue_background_returns_zero_without_source() -> None:
    from techradar.night.foundations import queue_background

    session = _FakeBgSession(source_id=None)
    assert await queue_background(session, ["GDP"]) == 0
    assert session.added == []


async def test_queue_background_propagates_url_rejected() -> None:
    from techradar.night.foundations import queue_background
    from techradar.security.urls import UrlRejected

    class _RejectingFetcher:
        async def fetch_summary(self, title: str):
            raise UrlRejected("not_allowlisted", "en.wikipedia.org not allowed")

    session = _FakeBgSession(source_id=7)
    with pytest.raises(UrlRejected):
        await queue_background(session, ["GDP"], fetcher=_RejectingFetcher())
    assert session.added == []
