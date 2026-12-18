"""Standalone `--extra api` import tests (SEC-08, SEC-52).

The API image installs only core dependencies plus `[api]` (`fastapi`, `uvicorn`).
Optional dependencies from other extras (`httpx`, `numpy`, `telegram`, `litellm`,
`sentence_transformers`, `langgraph`) must never be imported eagerly when loading
`techradar.api.main` or exporting the OpenAPI schema.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

API_OMITTED_MODULES = (
    "httpx",
    "numpy",
    "telegram",
    "telegram.ext",
    "litellm",
    "langgraph",
    "sentence_transformers",
)


@pytest.mark.parametrize(
    "module",
    [
        "techradar.api.main",
        "techradar.llm.litellm",
        "techradar.voice.pronounce",
        "techradar.english.grammar_check",
        "techradar.ops.status",
    ],
)
def test_standalone_api_imports_without_optional_extras(module: str) -> None:
    """Importing the API and its transitive helpers must succeed without httpx/numpy/etc."""
    blocks = "; ".join(f"sys.modules[{m!r}] = None" for m in API_OMITTED_MODULES)
    code = f"import importlib, sys; {blocks}; importlib.import_module({module!r})"
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_create_app_and_openapi_without_optional_extras() -> None:
    """Building the FastAPI app and OpenAPI schema works in an `--extra api`-only environment."""
    blocks = "; ".join(f"sys.modules[{m!r}] = None" for m in API_OMITTED_MODULES)
    code = (
        f"import sys; {blocks}; "
        "from techradar.api.main import create_app; "
        "from techradar.settings import Settings; "
        "app = create_app(Settings(env='dev', telegram_owner_chat_id=1)); "
        "schema = app.openapi(); "
        "assert '/v1/library/uploads' in schema['paths']"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
