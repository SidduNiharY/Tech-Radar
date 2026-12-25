from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy.exc import DBAPIError

from techradar.db.models import Flashcard, UserSettings
from techradar.practice.flashcards import (
    FSRS6_LOWER_BOUNDS,
    FSRS6_PARAM_COUNT,
    FSRS6_UPPER_BOUNDS,
    FSRS_PARAMS_KEY,
    DefaultFSRSScheduler,
    get_scheduler,
    load_fsrs_params,
    new_card_state,
    rate_card,
    review_card,
    set_scheduler,
    validate_fsrs_params,
)
from techradar.practice.fsrs import DEFAULT_WEIGHTS

NOW = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)

# Valid 21-float FSRS-6 vector with distinct initial Good stability (w[2] = 7.0 days).
CUSTOM_PARAMS: list[float] = [
    0.5,
    1.5,
    7.0,
    20.0,
    6.4,
    0.8,
    2.5,
    0.05,
    1.8,
    0.16,
    0.8,
    1.5,
    0.06,
    0.26,
    1.6,
    0.6,
    1.87,
    0.54,
    0.09,
    0.06,
    0.15,
]


def test_fsrs6_bounds_match_locked_fsrs_package() -> None:
    from fsrs.scheduler import LOWER_BOUNDS_PARAMETERS, UPPER_BOUNDS_PARAMETERS

    assert FSRS6_PARAM_COUNT == len(LOWER_BOUNDS_PARAMETERS) == len(UPPER_BOUNDS_PARAMETERS) == 21
    assert FSRS6_LOWER_BOUNDS == tuple(float(v) for v in LOWER_BOUNDS_PARAMETERS)
    assert FSRS6_UPPER_BOUNDS == tuple(float(v) for v in UPPER_BOUNDS_PARAMETERS)


def test_validate_fsrs_params_accepts_valid_vector() -> None:
    validated = validate_fsrs_params(CUSTOM_PARAMS)
    assert validated is not None
    assert len(validated) == 21
    assert validated[2] == pytest.approx(7.0)
    assert validate_fsrs_params(tuple(CUSTOM_PARAMS)) == validated


@pytest.mark.parametrize(
    "bad_params",
    [
        None,
        {},
        "0.5,1.5",
        123,
        [],
        CUSTOM_PARAMS[:19],  # FSRS-5 length instead of 21
        CUSTOM_PARAMS[:20],
        [*CUSTOM_PARAMS, 0.2],  # 22 floats
        [float("nan"), *CUSTOM_PARAMS[1:]],
        [float("inf"), *CUSTOM_PARAMS[1:]],
        [float("-inf"), *CUSTOM_PARAMS[1:]],
        [True, *CUSTOM_PARAMS[1:]],
        ["0.5", *CUSTOM_PARAMS[1:]],
        [0.0, *CUSTOM_PARAMS[1:]],  # below lower bound 0.001
        [100.1, *CUSTOM_PARAMS[1:]],  # above upper bound 100.0
        [*CUSTOM_PARAMS[:20], 0.05],  # decay below 0.1
        [*CUSTOM_PARAMS[:20], 0.9],  # decay above 0.8
    ],
)
def test_validate_fsrs_params_rejects_invalid_values(bad_params: Any) -> None:
    assert validate_fsrs_params(bad_params) is None


def test_review_card_uses_valid_custom_fsrs_params() -> None:
    state, _ = new_card_state(NOW)
    default_state, default_due = review_card(state, 3, NOW)
    custom_state, custom_due = review_card(state, 3, NOW, fsrs_params=CUSTOM_PARAMS)

    assert default_state["stability"] == pytest.approx(DEFAULT_WEIGHTS[2], abs=1e-4)
    assert custom_state["stability"] == pytest.approx(7.0, abs=1e-4)
    assert custom_due == NOW + timedelta(days=7)
    assert custom_due != default_due


def test_review_card_falls_back_to_default_on_invalid_params() -> None:
    state, _ = new_card_state(NOW)
    default_state, default_due = review_card(state, 3, NOW)

    for invalid in (CUSTOM_PARAMS[:19], [float("nan"), *CUSTOM_PARAMS[1:]], [999.0] * 21):
        got_state, got_due = review_card(state, 3, NOW, fsrs_params=invalid)
        assert got_state == default_state
        assert got_due == default_due


def test_default_scheduler_accepts_constructor_params_and_falls_back() -> None:
    state, _ = new_card_state(NOW)
    custom_sched = DefaultFSRSScheduler(fsrs_params=CUSTOM_PARAMS)
    custom_state, custom_due = custom_sched.review_card(state, 3, NOW)
    assert custom_state["stability"] == pytest.approx(7.0, abs=1e-4)
    assert custom_due == NOW + timedelta(days=7)

    # Explicit invalid override falls back to defaults instead of raising.
    fallback_state, _ = custom_sched.review_card(state, 3, NOW, fsrs_params=[0.0] * 21)
    assert fallback_state["stability"] == pytest.approx(DEFAULT_WEIGHTS[2], abs=1e-4)


def test_review_card_preserves_custom_three_arg_scheduler() -> None:
    class ThreeArgScheduler:
        def new_card(self, now: datetime) -> tuple[dict[str, Any], datetime]:
            return {"custom": True}, now

        def review_card(
            self,
            state: dict[str, Any],
            rating: Any,
            now: datetime,
        ) -> tuple[dict[str, Any], datetime]:
            return {"rated": int(rating)}, now + timedelta(days=9)

    orig = get_scheduler()
    try:
        set_scheduler(ThreeArgScheduler())
        out_state, out_due = review_card({}, 3, NOW, fsrs_params=CUSTOM_PARAMS)
        assert out_state == {"rated": 3}
        assert out_due == NOW + timedelta(days=9)
    finally:
        set_scheduler(orig)


class _FakeSession:
    def __init__(
        self,
        *,
        card: Flashcard | None = None,
        setting: UserSettings | None = None,
    ) -> None:
        self._card = card
        self._setting = setting
        self.flushed = False

    async def get(self, entity: type, ident: Any) -> Any:
        if entity is UserSettings and ident == FSRS_PARAMS_KEY:
            return self._setting
        if entity is Flashcard and self._card is not None and self._card.id == ident:
            return self._card
        return None

    async def flush(self) -> None:
        self.flushed = True


async def test_load_fsrs_params_handles_missing_valid_and_invalid() -> None:
    assert await load_fsrs_params(_FakeSession()) is None  # type: ignore[arg-type]

    valid = UserSettings(key=FSRS_PARAMS_KEY, value=CUSTOM_PARAMS, updated_at=NOW)
    assert await load_fsrs_params(_FakeSession(setting=valid)) == tuple(CUSTOM_PARAMS)  # type: ignore[arg-type]

    invalid = UserSettings(key=FSRS_PARAMS_KEY, value=CUSTOM_PARAMS[:19], updated_at=NOW)
    assert await load_fsrs_params(_FakeSession(setting=invalid)) is None  # type: ignore[arg-type]


async def test_rate_card_reads_fsrs_params_from_user_settings() -> None:
    card_custom = Flashcard(
        id=1,
        front="Q",
        back="A",
        source_kind="manual",
        due=NOW,
        first_shown_at=NOW,
        fsrs_card=new_card_state(NOW)[0],
        retired=False,
    )
    setting = UserSettings(key=FSRS_PARAMS_KEY, value=CUSTOM_PARAMS, updated_at=NOW)
    session_custom = _FakeSession(card=card_custom, setting=setting)
    assert await rate_card(session_custom, 1, 3, NOW) == "rated"  # type: ignore[arg-type]
    assert card_custom.fsrs_card["stability"] == pytest.approx(7.0, abs=1e-4)
    assert card_custom.due == NOW + timedelta(days=7)

    card_fallback = Flashcard(
        id=2,
        front="Q",
        back="A",
        source_kind="manual",
        due=NOW,
        first_shown_at=NOW,
        fsrs_card=new_card_state(NOW)[0],
        retired=False,
    )
    bad_setting = UserSettings(key=FSRS_PARAMS_KEY, value=[float("inf")] * 21, updated_at=NOW)
    session_bad = _FakeSession(card=card_fallback, setting=bad_setting)
    assert await rate_card(session_bad, 2, 3, NOW) == "rated"  # type: ignore[arg-type]
    assert card_fallback.fsrs_card["stability"] == pytest.approx(DEFAULT_WEIGHTS[2], abs=1e-4)


class _SavepointSession:
    """Fake AsyncSession modeling PostgreSQL savepoint behavior for least-privilege roles."""

    def __init__(
        self,
        *,
        card: Flashcard | None = None,
        setting: UserSettings | None = None,
        deny_settings: bool = False,
    ) -> None:
        self._card = card
        self._setting = setting
        self._deny_settings = deny_settings
        self.savepoint_entered = False
        self.savepoint_rolled_back = False
        self.savepoint_committed = False
        self.flushed = False
        self.outer_healthy = True

    def begin_nested(self) -> Any:
        session = self

        class _Savepoint:
            async def __aenter__(self) -> _Savepoint:
                session.savepoint_entered = True
                return self

            async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
                if exc_type is not None:
                    session.savepoint_rolled_back = True
                else:
                    session.savepoint_committed = True
                return False

        return _Savepoint()

    async def get(self, entity: type, ident: Any) -> Any:
        if entity is UserSettings and ident == FSRS_PARAMS_KEY:
            if self._deny_settings:
                raise DBAPIError(
                    "SELECT value FROM techradar.user_settings WHERE key = $1",
                    {"key": FSRS_PARAMS_KEY},
                    PermissionError("permission denied for table user_settings"),
                )
            return self._setting
        if entity is Flashcard and self._card is not None and self._card.id == ident:
            if not self.outer_healthy:
                raise RuntimeError("outer transaction aborted")
            return self._card
        return None

    async def flush(self) -> None:
        self.flushed = True


async def test_load_fsrs_params_savepoint_handles_tr_bot_permission_denied() -> None:
    card = Flashcard(
        id=3,
        front="Q",
        back="A",
        source_kind="manual",
        due=NOW,
        first_shown_at=NOW,
        fsrs_card=new_card_state(NOW)[0],
        retired=False,
    )
    session = _SavepointSession(card=card, deny_settings=True)

    assert await rate_card(session, 3, 3, NOW) == "rated"  # type: ignore[arg-type]
    assert session.savepoint_entered is True
    assert session.savepoint_rolled_back is True
    assert session.savepoint_committed is False
    assert session.outer_healthy is True
    assert session.flushed is True
    assert card.fsrs_card["stability"] == pytest.approx(DEFAULT_WEIGHTS[2], abs=1e-4)


async def test_load_fsrs_params_savepoint_commits_when_settings_readable() -> None:
    card = Flashcard(
        id=4,
        front="Q",
        back="A",
        source_kind="manual",
        due=NOW,
        first_shown_at=NOW,
        fsrs_card=new_card_state(NOW)[0],
        retired=False,
    )
    setting = UserSettings(key=FSRS_PARAMS_KEY, value=CUSTOM_PARAMS, updated_at=NOW)
    session = _SavepointSession(card=card, setting=setting)

    assert await rate_card(session, 4, 3, NOW) == "rated"  # type: ignore[arg-type]
    assert session.savepoint_entered is True
    assert session.savepoint_rolled_back is False
    assert session.savepoint_committed is True
    assert card.fsrs_card["stability"] == pytest.approx(7.0, abs=1e-4)
