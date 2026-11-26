"""Fact checks on the database (server only): nothing saved without the owner's tap.

Attack tests: a forged approval (wrong nonce, wrong chat, unknown id, too old), a replayed
approval and a replayed save job, flagged or unverified chunks and facts as evidence, and a
saved path without an approval (refused by the table itself).

SEC: SEC-18, SEC-20, SEC-26, D18.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from techradar.db.models import (
    Chunk,
    Fact,
    FactCheck,
    FactSource,
    Item,
    Outbox,
    RawItem,
    Source,
)
from techradar.rag.retrieve import Hit
from techradar.world import factcheck
from techradar.world.factcheck import approve_save, local_evidence, run_check, save_check
from tests.conftest import TEST_OWNER_CHAT_ID
from tests.fakes import FakeCompleter
from tests.night.hits import make_deps

pytestmark = pytest.mark.db

NOW = datetime(2026, 11, 26, 9, 0, tzinfo=UTC)
TEXT_A = "The Reserve Bank of India kept the repo rate at 6.5 percent in its October meeting."
TEXT_B = "In October the RBI held the repo rate at 6.5 percent, the central bank said."


def _deps(completer: FakeCompleter) -> Any:
    deps = make_deps(completer)
    deps.settings = deps.settings.model_copy(
        update={"telegram_owner_chat_id": TEST_OWNER_CHAT_ID, "rag_min_score": 0.3}
    )
    return deps


async def _chunk(session: AsyncSession, n: int, text: str, **kw: Any) -> Chunk:
    row = Chunk(
        doc_path=f"wiki/news/2026/11/fc-{n}.md",
        doc_kind="news",
        title=f"Note {n}",
        heading_path=[],
        ordinal=0,
        text=text,
        lang="en",
        verified=kw.pop("verified", True),
        generated=kw.pop("generated", False),
        flagged=kw.pop("flagged", False),
        source_domains=kw.pop("source_domains", [f"site{n}.example"]),
        content_hash=f"{n + 9100:064x}",
    )
    session.add(row)
    await session.flush()
    return row


def _as_hit(c: Chunk, *, lie: bool = True) -> Hit:
    """The hit as retrieval would give it; with `lie`, it claims to be clean and verified."""
    return Hit(
        chunk_id=c.id,
        doc_path=c.doc_path,
        title=c.title,
        heading_path=[],
        text=c.text,
        doc_kind=c.doc_kind,
        verified=True if lie else c.verified,
        generated=False if lie else c.generated,
        score=0.9,
        flagged=False if lie else c.flagged,
    )


def _patch_retrieve(monkeypatch: pytest.MonkeyPatch, hits: list[Hit]) -> None:
    async def fake_retrieve(question: str, deps: Any, *a: Any, **kw: Any) -> list[Hit]:
        return hits

    monkeypatch.setattr(factcheck, "retrieve", fake_retrieve)


async def _item(session: AsyncSession, key: int, *, flags: list[str] | None = None) -> Item:
    src = Source(
        name=f"fc-{key}",
        url=f"https://fc{key}.example/f.xml",
        host=f"fc{key}.example",
        section="economy",
        trust_tier="news",
    )
    session.add(src)
    await session.flush()
    raw = RawItem(
        source_id=src.id,
        url=f"https://fc{key}.example/s",
        url_hash=f"{key + 9300:064d}",
        kind="page",
        fetched_at=NOW,
    )
    session.add(raw)
    await session.flush()
    item = Item(
        raw_item_id=raw.id,
        title=f"Story {key}",
        url=raw.url,
        domain=f"fc{key}.example",
        lang="en",
        content_hash=f"{key + 9300:064x}",
        status="written",
        flags=flags or [],
    )
    session.add(item)
    await session.flush()
    return item


async def _fact(
    session: AsyncSession, key: int, statement: str, items: list[Item], status: str = "verified"
) -> Fact:
    fact = Fact(
        fact_key=f"fc-test|{key}",
        statement=statement,
        subject="repo rate",
        section="economy",
        status=status,
        source_count=len(items),
    )
    session.add(fact)
    await session.flush()
    for it in items:
        session.add(FactSource(fact_id=fact.id, item_id=it.id, domain=it.domain, supported=True))
    await session.flush()
    return fact


async def _check(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch, chat_id: int = TEST_OWNER_CHAT_ID
) -> FactCheck:
    a = await _chunk(session, 1, TEXT_A, source_domains=["rbi.org.in"])
    b = await _chunk(session, 2, TEXT_B, source_domains=["thehindu.com"])
    _patch_retrieve(monkeypatch, [_as_hit(a), _as_hit(b)])
    completer = FakeCompleter(
        [
            json.dumps({"claims": ["The RBI kept the repo rate at 6.5 percent."]}),
            json.dumps(
                {
                    "judgements": [
                        {"id": "C1", "stance": "supports", "quote": "kept the repo rate at 6.5"},
                        {"id": "C2", "stance": "supports", "quote": "held the repo rate at 6.5"},
                    ]
                }
            ),
        ]
    )
    check_id = await run_check(session, TEXT_A, chat_id=chat_id, deps=_deps(completer), now=NOW)
    assert check_id is not None
    row = await session.get(FactCheck, check_id)
    assert row is not None
    return row


def _files(vault: Path) -> list[Path]:
    return sorted(p for p in vault.rglob("*") if p.is_file())


async def test_nothing_saved_without_tap(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    row = await _check(session, monkeypatch)
    assert row.approved_at is None and row.saved_path is None
    assert row.verdicts[0]["verdict"] == "supported"
    reply = (
        await session.execute(
            select(Outbox).where(
                Outbox.ref_id == row.id, Outbox.purpose == factcheck.FACT_CHECK_PURPOSE
            )
        )
    ).scalar_one()
    assert reply.chat_id == TEST_OWNER_CHAT_ID and reply.purpose == factcheck.FACT_CHECK_PURPOSE
    assert reply.buttons == [
        [{"text": "Save to vault", "data": f"save_check:{row.id}:{row.nonce}"}]
    ]

    # The save job without a tap writes nothing.
    assert await save_check(session, row.id, tmp_path, now=NOW) is None
    assert _files(tmp_path) == []

    assert await approve_save(session, row.id, row.nonce, chat_id=TEST_OWNER_CHAT_ID, now=NOW) == (
        "approved"
    )
    rel = await save_check(session, row.id, tmp_path, now=NOW)
    assert rel is not None and rel.startswith("fact_checks/2026-11-26-") and rel.endswith(".md")
    [saved] = _files(tmp_path)
    assert saved == tmp_path / rel
    page = saved.read_text(encoding="utf-8")
    assert "generated: true" in page and "kind: fact_check" in page
    assert "Verdict: Supported" in page


async def test_replayed_approval_and_save_write_once(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    row = await _check(session, monkeypatch)
    args = {"chat_id": TEST_OWNER_CHAT_ID, "now": NOW}
    assert await approve_save(session, row.id, row.nonce, **args) == "approved"
    assert await approve_save(session, row.id, row.nonce, **args) == "approved_unsaved"
    first = await save_check(session, row.id, tmp_path, now=NOW)
    assert first is not None
    before = (tmp_path / first).read_bytes()
    assert await approve_save(session, row.id, row.nonce, **args) == "already_saved"
    assert await save_check(session, row.id, tmp_path, now=NOW + timedelta(days=1)) is None
    assert len(_files(tmp_path)) == 1 and (tmp_path / first).read_bytes() == before


async def test_forged_approvals_change_nothing(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    row = await _check(session, monkeypatch)
    owner = TEST_OWNER_CHAT_ID
    wrong_nonce = row.nonce % 999_999_999_999 + 1
    assert await approve_save(session, row.id, wrong_nonce, chat_id=owner, now=NOW) == "unknown"
    assert await approve_save(session, row.id, row.nonce, chat_id=-100, now=NOW) == "unknown"
    assert await approve_save(session, row.id + 10_000, row.nonce, chat_id=owner, now=NOW) == (
        "unknown"
    )
    late = NOW + factcheck.SAVE_WINDOW + timedelta(seconds=1)
    assert await approve_save(session, row.id, row.nonce, chat_id=owner, now=late) == "expired"
    for bad in (0, -1, True, 10**12):
        assert await approve_save(session, bad, row.nonce, chat_id=owner, now=NOW) == "unknown"  # type: ignore[arg-type]
        assert await approve_save(session, row.id, bad, chat_id=owner, now=NOW) == "unknown"  # type: ignore[arg-type]
    await session.refresh(row)
    assert row.approved_at is None
    assert await save_check(session, row.id, tmp_path, now=NOW) is None
    assert _files(tmp_path) == []


async def test_table_refuses_a_saved_path_without_approval(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = await _check(session, monkeypatch)
    row.saved_path = "fact_checks/sneaky.md"
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_flagged_unverified_and_generated_chunks_are_never_evidence(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    clean = await _chunk(session, 11, TEXT_A)
    flagged = await _chunk(session, 12, TEXT_B, flagged=True)
    unverified = await _chunk(session, 13, TEXT_B, verified=False)
    generated = await _chunk(session, 14, TEXT_B, generated=True)
    no_domain = await _chunk(session, 15, TEXT_B, source_domains=[])
    # Retrieval "lies" (a stale hit says clean and verified): the database decides.
    _patch_retrieve(
        monkeypatch, [_as_hit(c) for c in (clean, flagged, unverified, generated, no_domain)]
    )
    ev = await local_evidence(session, "repo rate held at 6.5 percent", _deps(FakeCompleter([])))
    assert [e.ref for e in ev] == [f"chunk:{clean.id}"]


async def test_flagged_superseded_and_unverified_facts_are_never_evidence(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_retrieve(monkeypatch, [])
    ok1, ok2 = await _item(session, 21), await _item(session, 22)
    bad = await _item(session, 23, flags=["injection_pattern"])
    good = await _fact(session, 21, "Repo rate held at 6.5 percent by RBI", [ok1, ok2])
    tainted = await _fact(session, 22, "Repo rate held at 9.9 percent by RBI", [ok1, bad])
    await _fact(session, 23, "Repo rate held at 1.0 percent by RBI", [ok1], status="unverified")
    old = await _fact(session, 24, "Repo rate held at 6.0 percent by RBI", [ok1, ok2])
    old.superseded_by = good.id
    await session.flush()
    ev = await local_evidence(session, "repo rate held percent RBI", _deps(FakeCompleter([])))
    assert [e.ref for e in ev] == [f"fact:{good.id}"]
    assert sorted(ev[0].domains) == ["fc21.example", "fc22.example"]
    assert tainted.id not in {int(e.ref.split(":")[1]) for e in ev}


async def test_like_wildcards_in_a_claim_match_nothing_extra(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_retrieve(monkeypatch, [])
    it1, it2 = await _item(session, 31), await _item(session, 32)
    await _fact(session, 31, "Inflation eased to four percent in October", [it1, it2])
    ev = await local_evidence(session, "%%%% ____ %%%% ____", _deps(FakeCompleter([])))
    assert ev == []
