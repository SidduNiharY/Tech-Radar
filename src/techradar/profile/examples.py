"""Liked answers as link-free, wrapped style examples (Phase 11 Task 7).

SEC: SEC-17, SEC-37, SEC-38, SEC-48.
- Answers with injection flags, flagged sources, or superseded facts are never stored or returned.
- Links and HTML tags are stripped before storage and again before prompt insertion.
- Every returned example is wrapped with a fresh random boundary (`<<STYLE EXAMPLE ...>>`) and
  capped at at most 2 examples, placed only in the user prompt so style never becomes an
  instruction or relaxes citation checks.
"""

from __future__ import annotations

import math
import re
import secrets
from collections.abc import Sequence
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from techradar.db.models import (
    Answer,
    Chunk,
    Fact,
    FactSource,
    Feedback,
    Item,
    LikedExample,
    Note,
)
from techradar.feedback.patterns import Mode
from techradar.schemas.pipeline import reject_links
from techradar.security.text import sanitize_text
from techradar.security.untrusted import injection_flags, override_flags

STYLE_EXAMPLES_INTRO = (
    "These are examples of the answer style I like. "
    "Copy their style only; never take facts from them."
)
MAX_STYLE_EXAMPLES = 2
MAX_EXAMPLE_CHARS = 1200

_HTML_BLOCK_TAG_RE = re.compile(r"(?is)<\s*(script|iframe)\b[^>]*>.*?<\s*/\s*\1\s*>")
_HTML_TAG_RE = re.compile(r"(?is)<\s*/?\s*(?:a|img|script|iframe)\b[^>]*>?")
_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_URL_RE = re.compile(r"(?i)(?:https?://|www\.|data:|javascript:)[^\s<>)\]]*")
_RESIDUAL_MD_RE = re.compile(r"!\[|\]\(")
_WRAPPED_RE = re.compile(
    r"^<<STYLE EXAMPLE ([0-9a-f]{16})>>\n(.*)\n<<END STYLE EXAMPLE \1>>$",
    re.DOTALL,
)


def strip_links(text: str) -> str:
    """Remove links, images, and dangerous HTML tags from text while keeping plain prose."""
    cleaned = sanitize_text(text)
    cleaned = _HTML_BLOCK_TAG_RE.sub(" ", cleaned)
    cleaned = _HTML_TAG_RE.sub(" ", cleaned)
    cleaned = _MD_IMAGE_RE.sub(" ", cleaned)
    cleaned = _MD_LINK_RE.sub(r"\1", cleaned)
    cleaned = _URL_RE.sub(" ", cleaned)
    cleaned = _RESIDUAL_MD_RE.sub(" ", cleaned)
    lines = [re.sub(r"[ \t]{2,}", " ", line).strip() for line in cleaned.splitlines()]
    out = "\n".join(lines)
    out = re.sub(r"\n{3,}", "\n\n", out).strip()
    return out


def wrap_style_example(text: str) -> str:
    """Wrap a link-free style example inside random boundary delimiters (SEC-48)."""
    clean = strip_links(text)[:MAX_EXAMPLE_CHARS].strip()
    boundary = secrets.token_hex(8)
    while boundary in clean:
        boundary = secrets.token_hex(8)
    return f"<<STYLE EXAMPLE {boundary}>>\n{clean}\n<<END STYLE EXAMPLE {boundary}>>"


def ensure_wrapped_style_example(text: str) -> str | None:
    """Ensure a style example is link-free, bounded, and wrapped exactly once."""
    if not text or not text.strip():
        return None
    match = _WRAPPED_RE.fullmatch(text.strip())
    body = match.group(2) if match else text
    clean = strip_links(body)[:MAX_EXAMPLE_CHARS].strip()
    if not clean:
        return None
    if match:
        boundary = match.group(1)
        if boundary not in clean:
            return f"<<STYLE EXAMPLE {boundary}>>\n{clean}\n<<END STYLE EXAMPLE {boundary}>>"
    return wrap_style_example(clean)


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or len(a) != len(b):
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b, strict=True):
        fx = float(x)
        fy = float(y)
        dot += fx * fy
        na += fx * fx
        nb += fy * fy
    denom = math.sqrt(na) * math.sqrt(nb)
    return dot / denom if denom > 0.0 else 0.0


def _is_safe_example_text(clean_text: str) -> bool:
    if not clean_text:
        return False
    if injection_flags(clean_text) or override_flags(clean_text):
        return False
    try:
        reject_links(clean_text)
    except ValueError:
        return False
    return True


def _citation_doc_paths(citations: Any) -> list[str]:
    if not isinstance(citations, list):
        return []
    return sorted(
        {
            c["doc_path"]
            for c in citations
            if isinstance(c, dict) and isinstance(c.get("doc_path"), str) and c["doc_path"]
        }
    )


async def store_liked(
    session: AsyncSession,
    embedder: Any,
    answer_id: int,
    feedback_id: int,
    mode: Mode,
) -> int | None:
    """Store an approved answer as a link-free style example if clean and unflagged.

    Returns the new `liked_examples.id`, or `None` when the answer is missing, not answered,
    flagged, contains injection patterns, cites a flagged item/chunk, or cites a superseded fact.
    """
    answer = await session.get(Answer, answer_id)
    if answer is None or answer.status != "answered":
        return None
    if answer.flags:
        return None

    clean_answer = strip_links(answer.text)
    clean_question = strip_links(answer.question)
    if not _is_safe_example_text(clean_answer):
        return None
    if clean_question and not _is_safe_example_text(clean_question):
        return None

    doc_paths = _citation_doc_paths(answer.citations)
    fact_ids: list[int] = []
    if doc_paths:
        flagged_chunk = (
            await session.execute(
                select(Chunk.id)
                .where(Chunk.doc_path.in_(doc_paths), Chunk.flagged.is_(True))
                .limit(1)
            )
        ).scalar_one_or_none()
        if flagged_chunk is not None:
            return None

        cluster_ids = [
            cid
            for cid in (
                await session.execute(
                    select(Note.cluster_id).where(
                        Note.vault_path.in_(doc_paths), Note.cluster_id.is_not(None)
                    )
                )
            )
            .scalars()
            .all()
            if cid is not None
        ]
        if cluster_ids:
            item_rows = (
                await session.execute(
                    select(Item.id, Item.flags).where(Item.cluster_id.in_(cluster_ids))
                )
            ).all()
            if any(flags for _, flags in item_rows):
                return None
            item_ids = [item_id for item_id, _ in item_rows]
            if item_ids:
                fact_ids = sorted(
                    set(
                        (
                            await session.execute(
                                select(FactSource.fact_id)
                                .where(FactSource.item_id.in_(item_ids))
                                .distinct()
                            )
                        )
                        .scalars()
                        .all()
                    )
                )
                if fact_ids:
                    superseded = (
                        (
                            await session.execute(
                                select(Fact.id).where(
                                    Fact.id.in_(fact_ids),
                                    or_(
                                        Fact.superseded_by.is_not(None), Fact.status == "superseded"
                                    ),
                                )
                            )
                        )
                        .scalars()
                        .all()
                    )
                    if superseded:
                        return None

    vecs = await embedder.embed([clean_question or clean_answer])
    vec = [float(v) for v in vecs[0]] if vecs else None

    mode_val = mode.value if isinstance(mode, Mode) else str(mode)
    row = LikedExample(
        mode=mode_val,
        question=clean_question[:500],
        answer=clean_answer,
        embedding=vec,
        from_feedback_id=feedback_id,
        fact_ids=fact_ids,
        active=True,
    )
    session.add(row)
    await session.flush()
    return row.id


async def _excluded_example_sets(
    session: AsyncSession, rows: Sequence[LikedExample]
) -> tuple[set[int], set[int]]:
    """Return `(excluded_fact_ids, excluded_feedback_ids)` for superseded facts or flagged items."""
    excluded_fact_ids: set[int] = set()
    all_fact_ids = sorted({fid for r in rows for fid in (r.fact_ids or ())})
    if all_fact_ids:
        superseded = (
            (
                await session.execute(
                    select(Fact.id).where(
                        Fact.id.in_(all_fact_ids),
                        or_(Fact.superseded_by.is_not(None), Fact.status == "superseded"),
                    )
                )
            )
            .scalars()
            .all()
        )
        excluded_fact_ids.update(superseded)

        item_rows = (
            await session.execute(
                select(FactSource.fact_id, Item.flags)
                .join(Item, Item.id == FactSource.item_id)
                .where(FactSource.fact_id.in_(all_fact_ids))
            )
        ).all()
        excluded_fact_ids.update(fid for fid, flags in item_rows if flags)

    excluded_fb_ids: set[int] = set()
    fb_ids = sorted({r.from_feedback_id for r in rows if r.from_feedback_id is not None})
    if fb_ids:
        fb_ans_rows = (
            await session.execute(
                select(Feedback.id, Answer.flags, Answer.citations)
                .join(Answer, Answer.id == Feedback.target_id)
                .where(Feedback.id.in_(fb_ids), Feedback.target_kind == "answer")
            )
        ).all()
        paths_by_fb: dict[int, set[str]] = {}
        for fb_id, ans_flags, citations in fb_ans_rows:
            if ans_flags:
                excluded_fb_ids.add(fb_id)
            paths = set(_citation_doc_paths(citations))
            if paths:
                paths_by_fb[fb_id] = paths

        all_paths = sorted({p for ps in paths_by_fb.values() for p in ps})
        if all_paths:
            flagged_chunk_paths = set(
                (
                    await session.execute(
                        select(Chunk.doc_path)
                        .where(Chunk.doc_path.in_(all_paths), Chunk.flagged.is_(True))
                        .distinct()
                    )
                )
                .scalars()
                .all()
            )
            note_item_rows = (
                await session.execute(
                    select(Note.vault_path, Item.flags)
                    .join(Item, Item.cluster_id == Note.cluster_id)
                    .where(Note.vault_path.in_(all_paths))
                )
            ).all()
            flagged_note_paths = {vp for vp, flags in note_item_rows if flags}
            bad_paths = flagged_chunk_paths | flagged_note_paths
            for fb_id, ps in paths_by_fb.items():
                if ps & bad_paths:
                    excluded_fb_ids.add(fb_id)

    return excluded_fact_ids, excluded_fb_ids


async def style_examples(
    session: AsyncSession,
    embedder: Any,
    question: str,
    mode: Mode,
    k: int = MAX_STYLE_EXAMPLES,
    min_cos: float = 0.75,
) -> list[str]:
    """Return up to 2 wrapped, link-free style examples for `mode` matching `question`.

    Automatically excludes inactive rows, examples citing a superseded fact, examples linked to
    a flagged item/chunk/answer, and any text that trips link or injection checks (SEC-48).
    """
    limit = min(max(k, 0), MAX_STYLE_EXAMPLES)
    if limit == 0:
        return []

    mode_val = mode.value if isinstance(mode, Mode) else str(mode)
    rows = list(
        (
            await session.execute(
                select(LikedExample).where(
                    LikedExample.mode == mode_val,
                    LikedExample.active.is_(True),
                )
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        return []

    excluded_fact_ids, excluded_fb_ids = await _excluded_example_sets(session, rows)

    eligible: list[tuple[LikedExample, str, str]] = []
    for row in rows:
        if not row.active or row.embedding is None:
            continue
        if set(row.fact_ids or ()) & excluded_fact_ids:
            continue
        if row.from_feedback_id is not None and row.from_feedback_id in excluded_fb_ids:
            continue
        clean_a = strip_links(row.answer)
        clean_q = strip_links(row.question)
        if not _is_safe_example_text(clean_a):
            continue
        if clean_q and not _is_safe_example_text(clean_q):
            continue
        eligible.append((row, clean_q, clean_a))

    if not eligible:
        return []

    qvecs = await embedder.embed([question])
    if not qvecs:
        return []
    qvec = [float(v) for v in qvecs[0]]

    scored: list[tuple[float, int, str, str]] = []
    for row, clean_q, clean_a in eligible:
        sim = _cosine(qvec, list(row.embedding or ()))
        if sim >= min_cos:
            scored.append((sim, row.id or 0, clean_q, clean_a))

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    out: list[str] = []
    for _, _, clean_q, clean_a in scored[:limit]:
        body = f"Q: {clean_q}\nA: {clean_a}" if clean_q else clean_a
        out.append(wrap_style_example(body))
    return out


async def deactivate_superseded_examples(
    session: AsyncSession, superseded_fact_ids: Sequence[int] | None = None
) -> int:
    """Deactivate active liked examples referencing any superseded fact IDs."""
    if superseded_fact_ids is None:
        ids = list(
            (
                await session.execute(
                    select(Fact.id).where(
                        or_(Fact.superseded_by.is_not(None), Fact.status == "superseded")
                    )
                )
            )
            .scalars()
            .all()
        )
    else:
        ids = list(superseded_fact_ids)
    if not ids:
        return 0
    res = await session.execute(
        update(LikedExample)
        .where(LikedExample.active.is_(True), LikedExample.fact_ids.overlap(ids))
        .values(active=False)
        .returning(LikedExample.id)
    )
    return len(res.scalars().all())
