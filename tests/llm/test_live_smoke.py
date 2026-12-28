import os
from pathlib import Path

import pytest
from pydantic import BaseModel

from techradar.llm import LiteLLMCompleter, complete_json
from techradar.llm.roles import Role, load_roles


class Out(BaseModel):
    a: int


@pytest.mark.live
async def test_live_smoke() -> None:
    roles = load_roles(Path("infra/models/roles.yaml"))
    ollama_url = os.environ.get("TR_OLLAMA_BASE_URL", "http://127.0.0.1:11435")
    completer = LiteLLMCompleter(roles, ollama_url)
    result = await complete_json(
        completer,
        Role.WORKER,
        "Return JSON only.",
        "Give a=3",
        Out,
    )
    assert result.a == 3
