"""A scripted stand-in for `AsyncSession` for the read-only route tests (no database).

`execute` hands back the next prepared list of rows and records the statement, so a test can
check that a GET route only ever ran SELECTs. The SQL itself is checked by the `db` tests.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.sql import Select

from tests.api.conftest import FakeSession


class _Result:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def scalars(self) -> _Result:
        return self

    def all(self) -> list[Any]:
        return list(self._rows)

    def first(self) -> Any:
        return self._rows[0] if self._rows else None

    def one(self) -> Any:
        return self._rows[0]

    def one_or_none(self) -> Any:
        return self._rows[0] if self._rows else None

    def scalar(self) -> Any:
        return self._rows[0] if self._rows else None

    def scalar_one_or_none(self) -> Any:
        return self._rows[0] if self._rows else None


class ScriptedSession(FakeSession):
    """`get` reads `rows`; each `execute` pops the next result list."""

    def __init__(
        self, *results: list[Any], rows: dict[tuple[type, int], object] | None = None
    ) -> None:
        super().__init__(rows)
        self.results = list(results)
        self.statements: list[Any] = []

    async def execute(self, stmt: Any, *_a: Any, **_k: Any) -> _Result:
        self.statements.append(stmt)
        return _Result(self.results.pop(0) if self.results else [])

    def only_selects(self) -> bool:
        return all(isinstance(s, Select) for s in self.statements)

    def wrote_nothing(self) -> bool:
        return not (self.added or self.deleted or self.commits)
