"""`GET /v1/world/econ`: the economy charts and their change sentences (Phase 7, read-only).

One entry per series that has data. `kind` says where the numbers come from (a verified
official fact, a value the owner typed, or the World Bank), so the screen never shows a typed
number as an official fact.

Not built yet (they read vault pages): timelines, deep dives, glossary, fact-checks.
"""

from __future__ import annotations

from fastapi import APIRouter

from techradar.api.deps import RoSession
from techradar.api.schemas import SeriesOut
from techradar.world.econ import MAX_POINTS, SERIES, change_sentence, read_series

router = APIRouter(prefix="/world", tags=["world"])


@router.get("/econ", response_model=list[SeriesOut])
async def econ(session: RoSession) -> list[SeriesOut]:
    out: list[SeriesOut] = []
    for key, spec in SERIES.items():
        newest_first = await read_series(session, key, MAX_POINTS)
        if not newest_first:
            continue
        cur = newest_first[0][1]
        prev = newest_first[1][1] if len(newest_first) > 1 else None
        out.append(
            SeriesOut(
                series=key,
                label=spec.label,
                unit=spec.unit,
                kind=spec.kind,
                points=list(reversed(newest_first)),
                change=change_sentence(spec.label, spec.unit, prev, cur),
            )
        )
    return out
