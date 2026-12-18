"""The `/v1` routes. main.create_app mounts every router here behind require_caller."""

from __future__ import annotations

from fastapi import APIRouter

from techradar.api.routes import (
    ask,
    exams,
    feedback,
    jarvis,
    library,
    models,
    models_admin,
    planner,
    practice,
    profile,
    progress,
    quarantine,
    quiz,
    security,
    settings,
    tickets,
    today,
    voice,
    world,
)

ROUTERS: tuple[APIRouter, ...] = (
    today.router,
    ask.router,
    practice.router,
    quiz.router,
    progress.router,
    planner.router,
    feedback.router,
    settings.router,
    models.router,
    models_admin.router,
    tickets.router,
    jarvis.router,
    voice.router,
    world.router,
    exams.router,
    profile.router,
    library.router,
    quarantine.router,
    security.router,
)
