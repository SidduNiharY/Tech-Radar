"""Live voice session briefs and interview question packs."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from techradar.db.models import Briefing, Fact, Flashcard, Story
from techradar.schemas.pipeline import NoLinks, reject_links
from techradar.security.text import sanitize_text
from techradar.vault.safe_read import read_folder

Mode = Literal[
    "conversation",
    "interview_tech",
    "interview_hr",
    "interview_bank",
    "gd",
    "debate",
    "roleplay",
    "explain",
    "read_aloud",
    "shadowing",
]

HR_QUESTIONS: tuple[str, ...] = (
    "Tell me about yourself.",
    "What are your greatest strengths and areas for improvement?",
    "Why are you interested in this position and organization?",
    "Describe a challenging situation in a project and how you resolved it.",
    "Where do you see yourself in five years?",
    "How do you handle tight deadlines and high pressure?",
    "Tell me about a time you had a conflict with a colleague and how you handled it.",
    "Describe a time you failed or made a mistake, and what you learned.",
    "How do you prioritize multiple competing tasks or goals?",
    "Give an example of how you took initiative on a project without being asked.",
    "What motivates you to do your best work?",
    "Do you have any questions for us?",
)

BANK_PANEL_QUESTIONS: tuple[str, ...] = (
    "Why banking?",
    "What do you understand by monetary policy and the role of the RBI?",
    "Explain the difference between Repo Rate, Reverse Repo Rate, and MSF.",
    "What is a Non-Performing Asset (NPA) and how do banks manage asset quality?",
    "Can you explain the significance of Priority Sector Lending (PSL) norms in India?",
    "What are payment banks and small finance banks, and how do they differ from commercial banks?",
    "What is financial inclusion and what government schemes promote it?",
    "Tell us about your home district and its major economic or agricultural activities.",
    "How do current geopolitical developments impact inflation and interest rates in India?",
    "How would you handle an irate customer complaining about an unauthorized debit?",
    "What is the difference between NEFT, RTGS, IMPS, and UPI?",
    "Why should this panel select you today over other candidates?",
)


class SessionBrief(BaseModel):
    """Structured brief passed to the live voice agent."""

    model_config = ConfigDict(frozen=True)

    mode: Mode
    questions: list[NoLinks] = Field(default_factory=list, max_length=15)
    facts: list[NoLinks] = Field(default_factory=list, max_length=20)
    stories: list[NoLinks] = Field(default_factory=list, max_length=5)
    passage: Annotated[NoLinks, Field(max_length=1500)] | None = None


def build_live_brief(
    user_profile: dict[str, Any],
    goal: str,
    context_notes: Sequence[str],
) -> str:
    """Build a comprehensive textual brief for the live voice coach model."""
    parts: list[str] = [f"# Live Voice Session Brief: {goal.upper()}"]

    name = user_profile.get("name", "Student")
    degree = user_profile.get("degree")
    district = user_profile.get("district")
    state = user_profile.get("state")
    weak_areas = user_profile.get("weak_areas")

    profile_lines = [f"- Name: {name}"]
    if degree:
        profile_lines.append(f"- Degree: {degree}")
    if district or state:
        loc = ", ".join(filter(None, [district, state]))
        profile_lines.append(f"- Location: {loc}")
    if weak_areas:
        if isinstance(weak_areas, (list, tuple)):
            profile_lines.append(f"- Priority Areas: {', '.join(str(w) for w in weak_areas)}")
        else:
            profile_lines.append(f"- Priority Areas: {weak_areas}")
    parts.append("## Candidate Profile\n" + "\n".join(profile_lines))

    parts.append(f"## Focus Goal\nTarget: {goal}")

    goal_lower = goal.lower()
    if any(k in goal_lower for k in ("tech", "fullstack", "ai")):
        qs = (
            "Tell me about an end-to-end system you architected and deployed.",
            "How do you handle latency and context budget limits in agentic workflows?",
            "Explain how you debug memory leaks or connection pool exhaustion in async services.",
            "How do you verify deterministic behavior in pipelines with LLMs?",
            "What security considerations apply when parsing untrusted user inputs?",
        )
        parts.append("## Technical Discussion Prompts\n" + "\n".join(f"- {q}" for q in qs))
    elif "bank" in goal_lower:
        qs = BANK_PANEL_QUESTIONS[:5]
        parts.append("## Interview Questions\n" + "\n".join(f"- {q}" for q in qs))
    elif "hr" in goal_lower or "interview" in goal_lower:
        qs = HR_QUESTIONS[:5]
        parts.append("## Interview Questions\n" + "\n".join(f"- {q}" for q in qs))

    if context_notes:
        note_lines = [f"- {note}" for note in context_notes[:10]]
        parts.append("## Context Notes\n" + "\n".join(note_lines))

    parts.append(
        "## Interaction Guidelines\n"
        "- Do not correct the user while they speak; corrections come after the session.\n"
        "- Speak naturally, ask concise follow-ups, and keep answers to 1-3 sentences."
    )

    return "\n\n".join(parts)


# --- Phase 9 Task 6: the brief from my own data ----------------------------------------------
# Everything here is plain code reading the database and the vault; no model is called. The
# brief goes to the live coach model only through `voice-live` (owner-only, Tailscale), and
# each item is one cleaned line with no links, within the SessionBrief limits.

MAX_QUESTIONS, MAX_FACTS, MAX_STORIES, MAX_PASSAGE = 15, 20, 5, 1500
ITEM_CHARS = 300
STORY_CHARS = 600
BANK_FACTS = 10
FACT_DAYS = 30
TECH_FALLBACK: tuple[str, ...] = (
    "Explain your asynchronous architecture and error recovery.",
    "How do you ensure zero data leaks across sandboxed containers?",
    "Describe your database indexing strategy for high-concurrency ingestion.",
)
_HEADING2 = re.compile(r"^##[ \t]+(.+?)[ \t#]*$", re.MULTILINE)
_CITE = re.compile(r"\[C[0-9]{1,2}\]")


def clean_item(text: str | None, limit: int = ITEM_CHARS) -> str | None:
    """One plain line for the brief, or None when empty or it carries a link."""
    line = " ".join(sanitize_text(text or "").split())[:limit].strip()
    if not line:
        return None
    try:
        reject_links(line)
    except ValueError:
        return None
    return line


def _cleaned(items: Iterable[str | None], limit: int, chars: int = ITEM_CHARS) -> list[str]:
    out: list[str] = []
    for item in items:
        line = clean_item(item, chars)
        if line is not None and line not in out:
            out.append(line)
        if len(out) >= limit:
            break
    return out


def project_questions(vault_root: Path | None) -> list[str]:
    """`Tell me about <heading>.` for each level-2 heading of my `projects/*.md` pages."""
    if vault_root is None:
        return []
    found: list[str] = []
    for _name, text in read_folder(vault_root, "projects"):
        found.extend(f"Tell me about {h.strip()}." for h in _HEADING2.findall(text))
    return _cleaned(found, MAX_QUESTIONS)


def know_yourself_points(vault_root: Path | None, limit: int) -> list[str]:
    """Bullet points of my `context/know-yourself/*.md` pages, citation markers removed."""
    if vault_root is None or limit <= 0:
        return []
    lines: list[str] = []
    for _name, text in read_folder(vault_root, "context/know-yourself"):
        for raw in text.splitlines():
            if raw.startswith("- ") and not raw.startswith("- [C"):
                lines.append(_CITE.sub("", raw[2:]))
    return _cleaned(lines, limit)


async def verified_facts(session: AsyncSession, today: date, limit: int = BANK_FACTS) -> list[str]:
    """Statements of verified, current facts updated in the last 30 days, newest first."""
    since = datetime.combine(today - timedelta(days=FACT_DAYS), time.min, UTC)
    rows = await session.scalars(
        select(Fact.statement)
        .where(
            Fact.status == "verified",
            Fact.superseded_by.is_(None),
            Fact.updated_at >= since,
        )
        .order_by(Fact.updated_at.desc(), Fact.id.desc())
        .limit(limit * 2)
    )
    return _cleaned(rows, limit)


async def star_stories(session: AsyncSession) -> list[str]:
    rows = (
        await session.execute(
            select(Story.title, Story.body).order_by(Story.created_at.desc()).limit(MAX_STORIES * 2)
        )
    ).all()
    return _cleaned((f"{t}: {b}" for t, b in rows), MAX_STORIES, STORY_CHARS)


async def briefing_passage(session: AsyncSession, today: date) -> str | None:
    """Today's briefing as a read-aloud passage: each story's title and why it matters."""
    items = await session.scalar(select(Briefing.items).where(Briefing.date == today))
    parts: list[str] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        line = clean_item(f"{item.get('title') or ''}. {item.get('why') or ''}".strip(" ."))
        if line:
            parts.append(line if line.endswith(".") else f"{line}.")
    passage = " ".join(parts)[:MAX_PASSAGE].strip()
    return passage or None


async def due_topics(session: AsyncSession, today: date) -> list[str]:
    """`Explain: <card front>` for my flashcards due by the end of today."""
    end = datetime.combine(today + timedelta(days=1), time.min, UTC)
    rows = await session.scalars(
        select(Flashcard.front)
        .where(Flashcard.due < end, Flashcard.retired.is_(False))
        .order_by(Flashcard.due)
        .limit(MAX_QUESTIONS * 2)
    )
    return _cleaned((f"Explain: {f}" for f in rows), 5)


async def build_brief(
    mode: Mode,
    session: AsyncSession | None,
    vault_root: Path | None = None,
    today: date | None = None,
) -> SessionBrief:
    """The SessionBrief for a live mode, from my database and vault (Phase 9 Task 6).

    - interview_tech: questions from my `projects/*.md` level-2 headings
    - interview_hr: HR_QUESTIONS plus my STAR stories
    - interview_bank: BANK_PANEL_QUESTIONS, 10 verified facts of the last 30 days and my
      know-yourself pages
    - read_aloud: a passage from today's briefing; explain: topics from my due revisions
    """
    today = today or datetime.now(UTC).date()
    questions: list[str] = []
    facts: list[str] = []
    stories: list[str] = []
    passage: str | None = None

    if mode == "interview_hr":
        questions = list(HR_QUESTIONS)
        if session is not None:
            stories = await star_stories(session)
    elif mode == "interview_bank":
        questions = list(BANK_PANEL_QUESTIONS)
        if session is not None:
            facts = await verified_facts(session, today)
        facts += know_yourself_points(vault_root, MAX_FACTS - len(facts))
    elif mode == "interview_tech":
        questions = project_questions(vault_root) or list(TECH_FALLBACK)
    elif mode == "read_aloud" and session is not None:
        passage = await briefing_passage(session, today)
    elif mode == "explain" and session is not None:
        questions = await due_topics(session, today)

    return SessionBrief(
        mode=mode,
        questions=questions[:MAX_QUESTIONS],
        facts=facts[:MAX_FACTS],
        stories=stories[:MAX_STORIES],
        passage=passage,
    )
