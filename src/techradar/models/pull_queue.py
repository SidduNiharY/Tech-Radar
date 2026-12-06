"""`python -m techradar.models.pull_queue list | mark <id> pulled|rejected [note]`.

Run by `make pull-approved` inside the worker image (it has the database secret). It only
reads and closes `model_requests` rows: no Ollama, no subprocess, no internet. `list` prints
one JSON line `[[id, tag], ...]`.
"""

from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import Sequence

from techradar.db.engine import make_session_factory
from techradar.models.requests import mark_request, pending_requests
from techradar.settings import get_settings


async def _list() -> list[tuple[int, str]]:
    async with make_session_factory("app", get_settings())() as session:
        return await pending_requests(session)


async def _mark(request_id: int, status: str, note: str) -> bool:
    async with make_session_factory("app", get_settings())() as session:
        ok = await mark_request(session, request_id, status, note)  # type: ignore[arg-type]
        await session.commit()
        return ok


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ["list"]:
        print(json.dumps(asyncio.run(_list())))
        return 0
    if len(args) in (3, 4) and args[0] == "mark" and args[1].isdigit():
        if args[2] not in ("pulled", "rejected"):
            print("status must be pulled or rejected", file=sys.stderr)
            return 2
        note = args[3] if len(args) == 4 else ""
        return 0 if asyncio.run(_mark(int(args[1]), args[2], note)) else 1
    print("usage: pull_queue list | mark <id> pulled|rejected [note]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
