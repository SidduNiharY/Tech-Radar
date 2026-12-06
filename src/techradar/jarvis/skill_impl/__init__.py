"""The ten read-only Jarvis skills and a plain registry from skill name to function.

Every function is `async def run(session, now, **args) -> SkillResult` and only SELECTs.
Everything that changes data (plan add/move/remove, mark a chapter read, saving a teach
session, recording quiz answers, keeping a source) is a write: it needs a ticket and is not here.

The router (techradar.jarvis.router) validates the arguments with the models in
techradar.jarvis.skills; techradar.jarvis.tools adapts these functions to `SKILLS` and adds the
write proposals, which run only through tickets (Task 3). `now` is the owner's local time.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from techradar.jarvis.skill_impl import (
    ask,
    coach,
    exams,
    library,
    news,
    plan,
    progress,
    quiz,
    status,
    teach,
)
from techradar.jarvis.skills import SkillResult

ReadSkill = Callable[..., Awaitable[SkillResult]]

READ_SKILLS: dict[str, ReadSkill] = {
    "news": news.run,
    "ask": ask.run,
    "teach": teach.run,
    "quiz": quiz.run,
    "plan": plan.run,
    "library": library.run,
    "exams": exams.run,
    "progress": progress.run,
    "coach": coach.run,
    "status": status.run,
}

__all__ = ["READ_SKILLS", "ReadSkill", "SkillResult"]
