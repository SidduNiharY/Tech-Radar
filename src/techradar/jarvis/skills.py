"""The fixed skill list, their argument models, and what a skill hands back (Phase 12 Task 2).

SEC-45, SEC-46. Nothing outside this list can be called: the router may only name a `Skill`,
and its arguments must pass that skill's model (`extra="forbid"`). A skill never writes; it may
propose a `PendingWrite`, and only a confirmed ticket runs it (techradar.jarvis.tools).

This module imports no content code (no rag, pipeline, library, briefing, parser or intake):
the router imports it, and the router's import contract forbids those.
"""

from __future__ import annotations

from datetime import date, time
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializeAsAny,
    field_validator,
    model_validator,
)

from techradar.planner.sessions import Goal
from techradar.schemas.pipeline import NoLinks, Section
from techradar.voice_live.briefs import Mode as PracticeMode
from techradar.voice_live.briefs import SessionBrief

CANT = "Sorry, I can't do that."
MAX_SAY = 1200
MAX_LIST = 15


class Skill(StrEnum):
    NEWS = "news"
    ASK = "ask"
    TEACH = "teach"
    QUIZ = "quiz"
    PLAN = "plan"
    LIBRARY = "library"
    EXAMS = "exams"
    PROGRESS = "progress"
    COACH = "coach"
    STATUS = "status"


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class NewsArgs(_Args):
    section: Section | None = None
    item: Annotated[int, Field(ge=1, le=MAX_LIST)] | None = None


class AskArgs(_Args):
    question: Annotated[NoLinks, Field(min_length=1, max_length=500)]
    book: Annotated[NoLinks, Field(min_length=1, max_length=120)] | None = None


class TeachArgs(_Args):
    topic: Annotated[NoLinks, Field(min_length=1, max_length=120)]
    minutes: Annotated[int, Field(ge=30, le=180)] = 90


class QuizArgs(_Args):
    kind: Literal["mcq", "cards"]
    count: Annotated[int, Field(ge=1, le=20)] = 10


class PlanArgs(_Args):
    """`items` are the line numbers of the plan as Jarvis last read it (1-15)."""

    op: Literal["read", "add", "move", "remove"]
    goal: Goal | None = None
    topic: Annotated[NoLinks, Field(min_length=1, max_length=120)] | None = None
    minutes: Annotated[int, Field(ge=15, le=240)] | None = None
    items: Annotated[list[Annotated[int, Field(ge=1, le=MAX_LIST)]], Field(max_length=MAX_LIST)] = (
        Field(default_factory=list)
    )
    day: Literal["today", "tomorrow"] | date | None = None
    at: time | None = None

    @model_validator(mode="after")
    def _fits_op(self) -> PlanArgs:
        if self.op == "add" and (self.goal is None or self.topic is None or self.minutes is None):
            raise ValueError("add needs a goal, a topic and minutes")
        if self.op in ("move", "remove") and not self.items:
            raise ValueError("move and remove need line numbers")
        if len(set(self.items)) != len(self.items):
            raise ValueError("line numbers repeat")
        return self


class LibraryArgs(_Args):
    op: Literal["status", "mark_read"]
    book: Annotated[NoLinks, Field(min_length=1, max_length=120)] | None = None
    chapter: Annotated[int, Field(ge=1, le=200)] | None = None

    @model_validator(mode="after")
    def _fits_op(self) -> LibraryArgs:
        if self.op == "mark_read" and (self.book is None or self.chapter is None):
            raise ValueError("mark_read needs a book and a chapter")
        return self


class ExamsArgs(_Args):
    op: Literal["dates", "progress"]
    exam: Literal["gate", "ssc_cgl", "bank"] | None = None


class ProgressArgs(_Args):
    goal: Goal | None = None


class CoachArgs(_Args):
    mode: PracticeMode


class StatusArgs(_Args):
    pass


ARG_MODELS: dict[Skill, type[BaseModel]] = {
    Skill.NEWS: NewsArgs,
    Skill.ASK: AskArgs,
    Skill.TEACH: TeachArgs,
    Skill.QUIZ: QuizArgs,
    Skill.PLAN: PlanArgs,
    Skill.LIBRARY: LibraryArgs,
    Skill.EXAMS: ExamsArgs,
    Skill.PROGRESS: ProgressArgs,
    Skill.COACH: CoachArgs,
    Skill.STATUS: StatusArgs,
}


class SkillCall(BaseModel):
    """One skill and its validated arguments. A dict `args` is parsed by `ARG_MODELS[skill]`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    skill: Skill
    args: SerializeAsAny[BaseModel]

    @model_validator(mode="before")
    @classmethod
    def _parse_args(cls, data: Any) -> Any:
        if isinstance(data, dict) and not isinstance(data.get("args"), BaseModel):
            skill = Skill(data.get("skill"))
            raw = data.get("args")
            data = {**data, "args": ARG_MODELS[skill].model_validate(raw if raw else {})}
        return data

    @model_validator(mode="after")
    def _args_match(self) -> SkillCall:
        if type(self.args) is not ARG_MODELS[self.skill]:
            raise ValueError("arguments do not belong to this skill")
        return self


class TurnContext(BaseModel):
    """What the router may know about the conversation: two plain values, never content."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    last_skill: Skill | None
    last_list_len: Annotated[int, Field(ge=0, le=MAX_LIST)] | None


# --- what a skill hands back -------------------------------------------------------------

# The writes a skill may propose. Each one is registered in techradar.tickets.ACTIONS (through
# techradar.jarvis.actions) and runs only after my "yes" to its ticket. `jarvis.apply_awaiting`
# and `jarvis.undo` are registered too, but only a tap on the web screen can ask for them, so no
# skill may propose them. `jarvis.save_teach` waits for Task 8 (practice-ended route and job).
PROPOSABLE_ACTIONS: frozenset[str] = frozenset(
    {
        "jarvis.plan_add",
        "jarvis.plan_remove",
        "jarvis.plan_move",
        "jarvis.mark_read",
        "jarvis.remember",
        "jarvis.keep_source",
    }
)


class PendingWrite(BaseModel):
    """A change Jarvis proposes. Nothing changes until I say yes to its ticket."""

    model_config = ConfigDict(extra="forbid")

    action: str
    args: dict[str, Any]
    summary: Annotated[NoLinks, Field(min_length=1, max_length=200)]
    inverse_action: str | None = None
    inverse_args: dict[str, Any] | None = None
    big: bool = False

    @field_validator("action")
    @classmethod
    def _proposable(cls, v: str) -> str:
        if v not in PROPOSABLE_ACTIONS:
            raise ValueError("not an action Jarvis may propose")
        return v

    @field_validator("inverse_action")
    @classmethod
    def _inverse_proposable(cls, v: str | None) -> str | None:
        if v is not None and v not in PROPOSABLE_ACTIONS:
            raise ValueError("not an action Jarvis may propose")
        return v


class SkillResult(BaseModel):
    """`say` is spoken. `quiz` and `doc_id` are hints for the turn code, never spoken."""

    model_config = ConfigDict(extra="forbid")

    say: Annotated[NoLinks, Field(max_length=MAX_SAY)]
    pending: PendingWrite | None = None
    list_len: Annotated[int, Field(ge=0, le=MAX_LIST)] | None = None
    slow: bool = False
    practice: PracticeMode | None = None
    brief: SessionBrief | None = None
    quiz: dict[str, Any] | None = None
    doc_id: int | None = None

    @field_validator("say", mode="before")
    @classmethod
    def _cap(cls, v: Any) -> Any:
        if isinstance(v, str) and len(v) > MAX_SAY:
            return v[: MAX_SAY - 1].rstrip() + "…"
        return v


__all__ = [
    "ARG_MODELS",
    "CANT",
    "PROPOSABLE_ACTIONS",
    "AskArgs",
    "CoachArgs",
    "ExamsArgs",
    "LibraryArgs",
    "NewsArgs",
    "PendingWrite",
    "PlanArgs",
    "PracticeMode",
    "ProgressArgs",
    "QuizArgs",
    "Skill",
    "SkillCall",
    "SkillResult",
    "StatusArgs",
    "TeachArgs",
    "TurnContext",
]
