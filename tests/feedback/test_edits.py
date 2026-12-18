"""Unit tests for tracking and analyzing user edits to generated notes."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from techradar.db.models import Edit
from techradar.feedback.edits import (
    SnapshotSecurityError,
    compare_edit,
    diff_ratio,
    generate_critique_signals,
    load_snapshot,
    record_edit,
    record_vault_edits,
    save_snapshot,
    snapshot_path,
)


def test_compare_edit_finds_removed_section_and_shortening():
    """Verify section removal and character length change detection."""
    gen = "# T\n## Background\nlong text here\n## Why\nreason"
    edited = "# T\n## Why\nreason"
    m = compare_edit(gen, edited)
    assert m.sections_removed == ["Background"]
    assert m.length_change < 0


def test_compare_edit_detects_words_replaced():
    """Verify replaced words count computation."""
    gen = "The rapid brown fox leaps over lazy dogs"
    edited = "The quick brown fox jumps over sleepy dogs"
    m = compare_edit(gen, edited)
    assert m.words_replaced >= 2


def test_snapshot_written_only_for_generated(tmp_path):
    """Snapshot is only saved when is_generated is True."""
    doc_path = "vault/notes/2026-11-15-ai-trends.md"
    content = "---\ngenerated: true\n---\n# AI Trends\nContent here"

    # Not generated
    p1 = save_snapshot(doc_path, content, is_generated=False, base_dir=tmp_path)
    assert p1 is None
    assert load_snapshot(doc_path, base_dir=tmp_path) is None

    # Generated
    p2 = save_snapshot(doc_path, content, is_generated=True, base_dir=tmp_path)
    assert p2 is not None
    assert p2.exists()
    assert load_snapshot(doc_path, base_dir=tmp_path) == content


def test_diff_ratio_and_critique_signals():
    """Verify similarity ratio and critique signal generation."""
    gen = "# Title\n## Intro\nSome intro text.\n## Details\nLots of detailed explanation."
    edited = "# Title\n## Intro\nBrief intro."

    ratio = diff_ratio(gen, edited)
    assert 0.0 < ratio < 1.0

    m = compare_edit(gen, edited)
    signals = generate_critique_signals(m, original_length=len(gen))
    assert "remove_section:Details" in signals
    assert "shorten" in signals


class _FakeScalarResult:
    def __init__(self, value: Any) -> None:
        self._value = value

    def scalar_one_or_none(self) -> Any:
        return self._value


class FakeEditSession:
    def __init__(self) -> None:
        self.added: list[Any] = []

    def add(self, obj: Any) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        for idx, row in enumerate(self.added, 1):
            if getattr(row, "id", None) is None:
                row.id = idx

    async def execute(self, stmt: Any) -> _FakeScalarResult:
        # Look up the most recently recorded Edit.after_hash for the queried doc_path.
        params = stmt.compile().params
        target_path = next(iter(params.values()), None)
        matching = [
            row for row in self.added if isinstance(row, Edit) and row.doc_path == target_path
        ]
        if not matching:
            return _FakeScalarResult(None)
        return _FakeScalarResult(matching[-1].after_hash)


async def test_record_edit():
    """Verify record_edit saves edit record with diff hashes."""
    session = FakeEditSession()
    gen = "## Section 1\nContent A"
    edited = "## Section 1\nContent B edited"
    edit_row = await record_edit(session, doc_path="test.md", before=gen, after=edited)

    assert isinstance(edit_row, Edit)
    assert edit_row.doc_path == "test.md"
    assert len(session.added) == 1
    assert session.added[0].words_replaced >= 1


def test_save_snapshot_mode_0600_and_atomic_replace(tmp_path: Path) -> None:
    snap_dir = tmp_path / "snaps"
    p1 = save_snapshot("notes/a.md", "v1", is_generated=True, base_dir=snap_dir)
    assert p1 is not None
    assert (p1.stat().st_mode & 0o777) == 0o600
    assert list(snap_dir.iterdir()) == [p1]

    p2 = save_snapshot("notes/a.md", "v2 updated", is_generated=True, base_dir=snap_dir)
    assert p2 == p1
    assert (p2.stat().st_mode & 0o777) == 0o600
    assert load_snapshot("notes/a.md", base_dir=snap_dir) == "v2 updated"
    assert list(snap_dir.iterdir()) == [p2]


def test_save_snapshot_rejects_symlink_dir_and_target(tmp_path: Path) -> None:
    outside_dir = tmp_path / "outside_dir"
    outside_dir.mkdir()
    symlink_dir = tmp_path / "snaps_link"
    symlink_dir.symlink_to(outside_dir)

    with pytest.raises(SnapshotSecurityError):
        save_snapshot("notes/a.md", "secret", is_generated=True, base_dir=symlink_dir)
    assert list(outside_dir.iterdir()) == []

    snap_dir = tmp_path / "snaps"
    snap_dir.mkdir()
    outside_file = tmp_path / "victim.md"
    outside_file.write_text("do not overwrite", encoding="utf-8")
    target = snapshot_path("notes/a.md", base_dir=snap_dir)
    target.symlink_to(outside_file)

    with pytest.raises(SnapshotSecurityError):
        save_snapshot("notes/a.md", "pwned", is_generated=True, base_dir=snap_dir)
    assert outside_file.read_text(encoding="utf-8") == "do not overwrite"


def test_load_snapshot_refuses_symlinks(tmp_path: Path) -> None:
    outside_file = tmp_path / "secret.md"
    outside_file.write_text("TOP SECRET", encoding="utf-8")

    snap_dir = tmp_path / "snaps"
    snap_dir.mkdir()
    target = snapshot_path("notes/a.md", base_dir=snap_dir)
    target.symlink_to(outside_file)
    assert load_snapshot("notes/a.md", base_dir=snap_dir) is None

    outside_dir = tmp_path / "outside_dir"
    outside_dir.mkdir()
    save_snapshot("notes/b.md", "real", is_generated=True, base_dir=outside_dir)
    symlink_dir = tmp_path / "snaps_link"
    symlink_dir.symlink_to(outside_dir)
    assert load_snapshot("notes/b.md", base_dir=symlink_dir) is None


async def test_record_vault_edits_baselines_records_and_deduplicates(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    snaps = tmp_path / "snapshots"
    (vault / "notes").mkdir(parents=True)

    gen_v1 = (
        "---\ngenerated: true\ntitle: RBI Policy\n---\n"
        "# RBI Policy\n## Background\nLong background text here.\n## Why\nRate steady.\n"
    )
    gen_file = vault / "notes" / "rbi.md"
    gen_file.write_text(gen_v1, encoding="utf-8")

    user_file = vault / "notes" / "mine.md"
    user_file.write_text("# My Notes\nPersonal thoughts.\n", encoding="utf-8")

    not_gen = vault / "notes" / "false.md"
    not_gen.write_text("---\ngenerated: false\n---\n# Manual\nBody\n", encoding="utf-8")

    session = FakeEditSession()
    now = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)

    # 1. First scan baselines only generated: true notes; 0 edits recorded.
    assert await record_vault_edits(session, vault, snaps, now) == 0
    assert load_snapshot("notes/rbi.md", base_dir=snaps) == gen_v1
    assert load_snapshot("notes/mine.md", base_dir=snaps) is None
    assert load_snapshot("notes/false.md", base_dir=snaps) is None
    assert session.added == []

    # 2. Unchanged second scan records nothing.
    assert await record_vault_edits(session, vault, snaps, now) == 0
    assert session.added == []

    # 3. Owner edits generated note and user note -> only generated note recorded.
    gen_v2 = "---\ngenerated: true\ntitle: RBI Policy\n---\n# RBI Policy\n## Why\nRate steady.\n"
    gen_file.write_text(gen_v2, encoding="utf-8")
    user_file.write_text("# My Notes\nUpdated personal thoughts.\n", encoding="utf-8")

    assert await record_vault_edits(session, vault, snaps, now) == 1
    assert len(session.added) == 1
    e1 = session.added[0]
    assert e1.doc_path == "notes/rbi.md"
    assert e1.sections_removed == ["Background"]
    assert e1.length_change < 0
    assert e1.before_hash != e1.after_hash
    assert e1.at == now

    # 4. Re-scanning same edited content does not duplicate the edit row.
    assert await record_vault_edits(session, vault, snaps, now) == 0
    assert len(session.added) == 1

    # 5. Further edit is measured against the original generated snapshot, not gen_v2.
    gen_v3 = "---\ngenerated: true\ntitle: RBI Policy\n---\n# RBI Policy\n## Why\nCut 25 bps.\n"
    gen_file.write_text(gen_v3, encoding="utf-8")
    assert await record_vault_edits(session, vault, snaps, now) == 1
    assert len(session.added) == 2
    e2 = session.added[1]
    assert e2.before_hash == e1.before_hash  # still original generated snapshot
    assert e2.after_hash != e1.after_hash
    assert e2.sections_removed == ["Background"]


async def test_record_vault_edits_never_follows_symlinks_or_reads_skipped(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    snaps = tmp_path / "snapshots"
    (vault / "notes").mkdir(parents=True)

    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    outside_note = outside_dir / "secret.md"
    outside_note.write_text("---\ngenerated: true\n---\n# Secret\nDo not read\n", encoding="utf-8")

    # Symlinked file inside vault
    (vault / "notes" / "symlink_note.md").symlink_to(outside_note)
    # Symlinked subdir inside vault
    (vault / "linked_sub").symlink_to(outside_dir)
    # Skipped honeytoken note
    honey = vault / "notes" / "honey.md"
    honey.write_text("---\ngenerated: true\n---\n# Honey\nTrap\n", encoding="utf-8")

    session = FakeEditSession()
    now = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
    assert await record_vault_edits(session, vault, snaps, now, skip=("notes/honey.md",)) == 0
    assert not snaps.exists() or list(snaps.iterdir()) == []
    assert session.added == []

    # Symlinked vault root itself is refused
    vault_link = tmp_path / "vault_link"
    vault_link.symlink_to(outside_dir)
    assert await record_vault_edits(session, vault_link, snaps, now) == 0
    assert not snaps.exists() or list(snaps.iterdir()) == []
