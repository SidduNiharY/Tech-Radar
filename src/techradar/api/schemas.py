"""Request and response models of the `/v1` API (Phase 4 Task 2).

No FastAPI import here: the worker reads `UserSettings` too. Requests forbid unknown fields;
every string and list a client sends is bounded.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from techradar.feedback.patterns import Mode
from techradar.feedback.rules import StyleField, StyleRule
from techradar.feedback.signals import FeedbackResult, Signal, TargetKind
from techradar.planner.progress import Pattern, WeekProgress
from techradar.planner.sessions import Goal
from techradar.schemas.pipeline import Section
from techradar.tickets import ConfirmResult, Ticket

__all__ = [
    "Answer",
    "AnswerOutcome",
    "AnswerQuizRequest",
    "AnswerStatus",
    "AskRequest",
    "AlertOut",
    "AskResponse",
    "ChapterOut",
    "ChapterReadResponse",
    "CheckinOut",
    "CheckinRequest",
    "CreateTakeRequest",
    "DocOut",
    "FeedbackRequest",
    "FeedbackResponse",
    "HeartbeatOut",
    "ProfileStyleUpdateRequest",
    "ProfileStyleUpdateResponse",
    "QuarantineOut",
    "StartSessionRequest",
    "StopSessionOut",
    "StudySessionOut",
    "StyleRuleIn",
    "TakeQueuedResponse",
    "UploadResponse",
    "CountdownOut",
    "CoverageCell",
    "CutoffOut",
    "DrillOut",
    "MockOut",
    "MocksResponse",
    "ProfileResponse",
    "PyqOut",
    "SourceOut",
    "TypingPassage",
    "WeightOut",
    "CardBackResponse",
    "CardOut",
    "CitationOut",
    "FixOut",
    "FourQuestionsOut",
    "LoadedModel",
    "ModelsStatus",
    "Pattern",
    "QuizQuestion",
    "SeriesOut",
    "RateCardRequest",
    "RateCardResponse",
    "ConfirmRequest",
    "ConfirmResponse",
    "Ticket",
    "TicketResponse",
    "TodayItem",
    "TodayResponse",
    "UserSettings",
    "VoiceMetricsOut",
    "VoiceReport",
    "VoiceSessionOut",
    "WeekProgress",
    "WordScore",
]

MAX_QUESTION_CHARS = 500


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_max_length=4096)


# --- today ------------------------------------------------------------------------------


class FourQuestionsOut(_Out):
    """The four questions of a story; empty when the briefing did not store one."""

    what_happened: str = ""
    why: str = ""
    what_changes: str = ""
    how_it_affects_me: str = ""


class TodayItem(_Out):
    """One story of the day's briefing (stored in `briefings.items`)."""

    cluster_id: str
    title: str
    section: Section
    exam_tags: list[str] = Field(default_factory=list)
    verified_headline: bool = False
    four_questions: FourQuestionsOut = Field(default_factory=FourQuestionsOut)
    note_path: str | None = None


class TodayResponse(_Out):
    """The latest briefing (on or before today) and today's plan lines."""

    date: date
    items: list[TodayItem] = Field(default_factory=list)
    plan_lines: list[str] = Field(default_factory=list)


class CreateTakeRequest(_In):
    """One-line owner take on a briefing (max 500 characters)."""

    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    briefing_id: Annotated[int, Field(ge=1, le=2**63 - 1, strict=True)] | None = None


class TakeQueuedResponse(_Out):
    """Confirmation that the take save job was queued for the worker."""

    briefing_id: int
    queued: bool


# --- planner (Phase 5) ------------------------------------------------------------------


class CheckinRequest(_In):
    """Daily sleep / energy / mood check-in scores (1..5; at least one required)."""

    sleep: Annotated[int, Field(ge=1, le=5, strict=True)] | None = None
    energy: Annotated[int, Field(ge=1, le=5, strict=True)] | None = None
    mood: Annotated[int, Field(ge=1, le=5, strict=True)] | None = None

    @model_validator(mode="after")
    def _at_least_one(self) -> CheckinRequest:
        if self.sleep is None and self.energy is None and self.mood is None:
            raise ValueError("Provide at least one of sleep, energy, or mood")
        return self


class CheckinOut(_Out):
    date: date
    sleep_band: int | None = None
    energy: int | None = None
    mood: int | None = None


class StartSessionRequest(_In):
    goal: Goal
    topic: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class StudySessionOut(_Out):
    id: int
    goal: Goal
    topic: str
    started_at: datetime
    ended_at: datetime | None = None
    minutes: int | None = None


class StopSessionOut(_Out):
    id: int
    goal: Goal
    topic: str
    minutes: int
    ended_at: datetime
    revision_dates: list[date] = Field(default_factory=list)


# --- feedback (Phase 11 Task 2) ---------------------------------------------------------


class FeedbackRequest(_In):
    kind: TargetKind
    target_id: Annotated[int, Field(ge=1, le=2**63 - 1, strict=True)]
    signal: Signal


class FeedbackResponse(_Out):
    result: FeedbackResult


# --- ask --------------------------------------------------------------------------------


class AskRequest(_In):
    """A question for the worker model; blank or over 500 characters is refused."""

    question: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUESTION_CHARS),
    ]
    verified_only: bool = False


class AskResponse(_Out):
    answer_id: int


class CitationOut(_Out):
    """A cited note: shown as a source chip, never as a link."""

    n: int
    doc_path: str
    title: str
    heading: str = ""
    verified: bool | None = None


class Answer(_Out):
    """A finished answer: the checked text and its citations."""

    id: int
    question: str
    text: str
    citations: list[CitationOut] = Field(default_factory=list)
    status: Literal["answered", "not_found", "needs_review"]
    used_unverified: bool = False
    created_at: datetime | None = None


class AnswerStatus(_Out):
    """Polling result for an asked question; `answer` is set once it is no longer pending."""

    status: Literal["pending", "answered", "not_found", "needs_review"]
    answer: Answer | None = None


# --- practice ---------------------------------------------------------------------------


class CardOut(_Out):
    """A due flashcard's front; the back is fetched separately."""

    id: int
    front: str


class CardBackResponse(_Out):
    back: str


class RateCardRequest(_In):
    """1 Again, 2 Hard, 3 Good, 4 Easy."""

    rating: Annotated[int, Field(ge=1, le=4, strict=True)]


class RateCardResponse(_Out):
    next_due: datetime


class QuizQuestion(_Out):
    """A multiple-choice question without its answer key."""

    mcq_id: int
    question: str
    options: list[str] = Field(min_length=2, max_length=4)


class AnswerQuizRequest(_In):
    chosen: Annotated[int, Field(ge=0, le=3, strict=True)]


class AnswerOutcome(_Out):
    """Phase 3's `record_answer` outcome; the key is shown only after an answer."""

    correct: bool
    correct_index: int
    explanation: str
    already_answered: bool


# --- models -----------------------------------------------------------------------------


class LoadedModel(_Out):
    """A model Ollama holds in memory (`/api/ps`)."""

    name: str
    size_bytes: int
    size_vram_bytes: int


class ModelsStatus(_Out):
    """Which model does which job, what is loaded, and the host's memory."""

    roles: dict[str, str]
    loaded: list[LoadedModel] = Field(default_factory=list)
    ram_total_bytes: int
    ram_available_bytes: int


# --- settings ---------------------------------------------------------------------------

ExamName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class UserSettings(_In):
    """The owner's preferences (one `user_settings` row per field)."""

    briefing_time: Annotated[str, Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")]
    sections: list[Section] = Field(min_length=1, max_length=len(Section))
    verified_only_default: bool = False
    # Phase 5 (planner).
    exam_priority: list[Goal] = Field(
        default_factory=lambda: [Goal.GOV, Goal.GATE], max_length=len(Goal)
    )
    exam_dates: dict[ExamName, date] = Field(default_factory=dict, max_length=20)
    weekly_targets_min: dict[Goal, Annotated[int, Field(ge=0, le=7 * 24 * 60)]] = Field(
        default_factory=lambda: {
            Goal.DEV: 600,
            Goal.GATE: 300,
            Goal.GOV: 420,
            Goal.CURRENT: 105,
            Goal.ENGLISH: 140,
        }
    )


# --- tickets (Task 2b; `Ticket` is techradar.tickets.Ticket) --------------------------------


class ConfirmRequest(_In):
    """Only the token: the action and its arguments are the ones stored with the ticket."""

    token: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]


class ConfirmResponse(_Out):
    result: ConfirmResult
    message: str | None = None


class TicketResponse(_Out):
    """What a route that needs a confirmation returns instead of acting (Task 5b)."""

    ticket: Ticket


# --- voice (Phase 6 Task 9) -------------------------------------------------------------


class VoiceSessionOut(_Out):
    """One row of the session list; the numbers are None until the session is analysed."""

    id: int
    source: str
    created_at: datetime
    duration_s: float
    status: str
    kept: bool
    words_per_min: float | None = None
    fillers_per_min: float | None = None
    avg_pronunciation: float | None = None


class VoiceMetricsOut(_Out):
    words_per_min: float
    filler_count: int
    fillers_per_min: float
    filler_breakdown: dict[str, int] = Field(default_factory=dict)
    long_pauses: int
    avg_sentence_words: float
    type_token_ratio: float
    overused: list[tuple[str, int]] = Field(default_factory=list)


class FixOut(_Out):
    """One of the (at most three) things to work on, in priority order."""

    kind: Literal["grammar", "pronunciation", "filler", "pace", "vocabulary"]
    detail: str
    example: str


class WordScore(_Out):
    """A word with its pronunciation score; `flagged` words are the ones scored under 0.5."""

    word: str
    start_s: float
    end_s: float
    score: float
    flagged: bool


class VoiceReport(_Out):
    """One session's report: metrics, fixes, word scores and the waveform peaks.

    No transcript and no file path. `has_audio` is true only for a kept recording.
    """

    id: int
    status: str
    metrics: VoiceMetricsOut | None = None
    fixes: list[FixOut] = Field(default_factory=list)
    words: list[WordScore] = Field(default_factory=list)
    peaks: list[float] = Field(default_factory=list)
    duration_s: float
    kept: bool
    has_audio: bool


# --- world (Phase 7) ----------------------------------------------------------------------


class SeriesOut(_Out):
    """One economy series: points oldest first, and one plain sentence about the latest change."""

    series: str
    label: str
    unit: str
    kind: Literal["official_fact", "manual", "worldbank"]
    points: list[tuple[date, float]] = Field(default_factory=list)
    change: str


# --- exams (Phase 8 Task 8) -----------------------------------------------------------------


class CoverageCell(_Out):
    """One syllabus topic: the screen labels it from `covered` and `has_source`."""

    subject: str
    topic: str
    studied_minutes: int
    revisions_done: int
    covered: bool
    n_sources: int = 0
    has_source: bool = False


class PyqOut(_Out):
    """A past-paper question without its key. `tag_status` "suggested" is not yet confirmed."""

    id: int
    exam: str
    year: int
    paper: str
    number: int
    text: str
    options: list[str] | None = None
    qtype: str
    marks: float
    topic: str | None = None
    tag_status: Literal["none", "suggested", "confirmed"]


class DrillOut(_Out):
    """Question `n` of today's set, without the answer; `answered` once a choice is stored."""

    n: int
    kind: str
    question: str
    options: list[str]
    answered: bool = False


class TypingPassage(_Out):
    passage: str
    keys: int


class SectionOut(_Out):
    name: str
    score: float
    max_score: float | None = None


class MockOut(_Out):
    id: int
    exam: str
    taken_on: date
    total: float
    max_total: float | None = None
    sections: list[SectionOut] = Field(default_factory=list)
    source: str


class CutoffOut(_Out):
    exam: str
    year: int
    tier: str
    category: str
    score: float


class MocksResponse(_Out):
    mocks: list[MockOut] = Field(default_factory=list)
    cutoffs: list[CutoffOut] = Field(default_factory=list)


class WeightOut(_Out):
    """Topic weight from imported analysis: always shown as `analysis (unverified)`."""

    subject: str
    topic: str
    weight: float
    share: float
    source: str
    unverified: bool = True


class CountdownOut(_Out):
    exam: str
    date: date
    days_left: int
    final_30: bool


class SourceOut(_Out):
    """A source tied to a syllabus topic; a `suggested` one waits for the owner's decision."""

    id: int
    topic: str
    subject: str
    kind: str
    label: str
    status: Literal["suggested", "confirmed", "dismissed"]


# --- profile (Phase 11 Task 10) ---------------------------------------------------------------


class RuleOut(_Out):
    """A style rule; `origin` says where it came from: the setup, a weekly report or automatic."""

    id: int
    mode: str | None = None
    field: str
    value: str
    status: Literal["proposed", "active"]
    origin: Literal["setup", "report", "automatic"]
    proposed_at: datetime
    approved_at: datetime | None = None


class MasteryOut(_Out):
    topic: str
    level: str
    quiz_accuracy: float | None = None
    stability_days: float | None = None
    reviews: int


class WeightOut2(_Out):
    kind: str
    key: str
    value: float
    floor: float | None = None


class LikedExampleOut(_Out):
    """An answer I liked; shown as plain text and shortened."""

    id: int
    mode: str
    question: str
    answer: str


class ChangeOut(_Out):
    """One automatic or approved change, with what it was before and after."""

    id: int
    kind: str
    key: str
    before: dict[str, object] | None = None
    after: dict[str, object] | None = None
    automatic: bool
    at: datetime
    undone: bool


class ReportOut(_Out):
    id: int
    week_start: date
    text: str
    sent_at: datetime | None = None


class ProfileResponse(_Out):
    rules: list[RuleOut] = Field(default_factory=list)
    mastery: list[MasteryOut] = Field(default_factory=list)
    weights: list[WeightOut2] = Field(default_factory=list)
    liked_examples: list[LikedExampleOut] = Field(default_factory=list)
    changes: list[ChangeOut] = Field(default_factory=list)
    reports: list[ReportOut] = Field(default_factory=list)


class StyleRuleIn(_In):
    """One structured style rule, strictly validated against SEC-48 `StyleRule`."""

    mode: Mode | None = None
    field: StyleField
    value: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]

    @model_validator(mode="after")
    def _validate_style_rule(self) -> StyleRuleIn:
        try:
            StyleRule(mode=self.mode, field=self.field, value=self.value)
        except ValidationError:
            raise ValueError("Invalid style rule value") from None
        return self


class ProfileStyleUpdateRequest(_In):
    """Batch update of active style rules from the web profile screen (SEC-48)."""

    rules: Annotated[list[StyleRuleIn], Field(min_length=1, max_length=20)]


class ProfileStyleUpdateResponse(_Out):
    rules: list[RuleOut] = Field(default_factory=list)


# --- library, quarantine, security (Phase 4 Task 5b) -----------------------------------------


class DocOut(_Out):
    """A library document. `flagged` is a doc released from quarantine: searchable, not trusted."""

    id: int
    title: str
    kind: str
    status: str
    n_chapters: int
    trust: str
    flagged: bool = False
    ready_at: datetime | None = None


class ChapterOut(_Out):
    id: int
    ordinal: int
    title: str
    pages: str | None = None
    read: bool
    has_summary: bool


class ChapterReadResponse(_Out):
    """Result of queueing chapter card/revision generation on mark-read."""

    chapter_id: int
    queued: bool
    already_read: bool


class UploadResponse(_Out):
    """Result of saving a library upload to `data/library-uploads` (D48, SEC-57)."""

    name: str
    size_bytes: int
    queued: bool


class QuarantineOut(_Out):
    """A held item: a file name (never a path), where it came from, and why it was held."""

    id: int
    name: str
    origin: str
    reasons: list[str] = Field(default_factory=list)
    expires_at: datetime


class AlertOut(_Out):
    """A host security alert. The summary is plain text: show it as text, never as HTML."""

    level: Literal["critical", "warning", "info"]
    source: str
    rule: str
    service: str | None = None
    summary: str
    at: datetime


class HeartbeatOut(_Out):
    last_sent: datetime | None = None
    critical_24h: int
    warnings_24h: int


# --- models admin (Phase 10 Task 5) ---------------------------------------------------------

ModelTag = Annotated[
    str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9._-]*(:[a-z0-9._-]+)?$", max_length=100)
]


class RoleAssignment(_Out):
    role: str
    tag: str
    family: str


class ApprovedModel(_Out):
    tag: str
    family: str
    roles: list[str]
    note: str
    installed: bool


class ModelRegistryOut(_Out):
    """Which model serves each role, what is installed (None: Ollama is away), the list."""

    roles: list[RoleAssignment]
    installed: list[str] | None
    approved: list[ApprovedModel]


class ModelChangeOut(_Out):
    id: int
    role: str
    old_tag: str
    new_tag: str
    actor: str
    reason: str
    at: datetime
    rolled_back: bool


class ChangeRequest(_In):
    """`POST /v1/models/changes`: the family comes from the approved list, never from here."""

    role: Literal["worker", "checker", "night", "embed", "vision"]
    tag: ModelTag
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class TestRef(_Out):
    __test__ = False  # not a pytest class

    id: int
    passed: bool


class PendingChange(_Out):
    """A checked request waiting for the typed confirmation; nothing is applied yet."""

    pending_id: int
    token: str
    expires_at: datetime
    summary: str
    confirm_text: str
    test: TestRef | None = None


class TypedConfirm(_In):
    """`<role>:<tag>` exactly as shown, and the ticket token."""

    confirm: Annotated[str, Field(max_length=200)]
    token: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]


class ChangeOutcome(_Out):
    ok: bool
    message: str
    change_id: int | None = None


class PullRequest(_In):
    """`POST /v1/models/requests`: queue an owner-run pull of an approved tag."""

    tag: ModelTag
    role: Literal["worker", "checker", "night", "embed", "vision"]


class PullRequestOut(_Out):
    request_id: int
    message: str
