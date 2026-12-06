"""Verify LiteLLM stays strictly offline (no remote GitHub cost-map fetch)."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

from techradar.llm.litellm import LiteLLMCompleter
from techradar.llm.roles import Role, RoleModel

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "infra" / "docker" / "Dockerfile"
COMPOSE_FILE = ROOT / "compose.yaml"


def test_importing_techradar_llm_never_fetches_remote_cost_map() -> None:
    """Fresh Python import of techradar.llm.litellm must not make any HTTP call."""
    env = os.environ.copy()
    env.pop("LITELLM_LOCAL_MODEL_COST_MAP", None)
    env["PYTHONPATH"] = str(ROOT / "src")

    script = (
        "import os\n"
        "import httpx\n"
        "calls = []\n"
        "def _block(*args, **kwargs):\n"
        "    calls.append((args, kwargs))\n"
        "    raise AssertionError(f'Unexpected remote HTTP request: {args!r}')\n"
        "httpx.get = _block\n"
        "httpx.Client.get = _block\n"
        "httpx.Client.send = _block\n"
        "import techradar.llm.litellm as mod\n"
        "assert os.environ.get('LITELLM_LOCAL_MODEL_COST_MAP') == 'True'\n"
        "assert mod.litellm is not None\n"
        "from litellm.litellm_core_utils import get_model_cost_map as gcm\n"
        "info = gcm.get_model_cost_map_source_info()\n"
        "assert info['source'] == 'local', info\n"
        "assert info['is_env_forced'] is True, info\n"
        "assert info['url'] is None, info\n"
        "assert info['fallback_reason'] is None, info\n"
        "assert calls == [], calls\n"
    )

    proc = subprocess.run(
        [sys.executable, "-c", script],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    combined = f"{proc.stdout}\n{proc.stderr}"
    assert "raw.githubusercontent.com" not in combined, combined
    assert "Failed to fetch remote model cost map" not in combined, combined


def test_litellm_completer_initializes_router_offline(monkeypatch) -> None:
    import httpx

    def _forbid(*args: object, **kwargs: object) -> None:
        raise AssertionError(f"Unexpected remote HTTP request: {args!r}")

    monkeypatch.setattr(httpx, "get", _forbid)
    monkeypatch.setattr(httpx.Client, "send", _forbid)

    roles = {
        Role.WORKER: RoleModel(
            ollama_tag="qwen2.5:7b",
            family="qwen",
            num_ctx=8192,
        ),
    }
    completer = LiteLLMCompleter(roles=roles, ollama_base_url="http://127.0.0.1:11434")
    assert os.environ.get("LITELLM_LOCAL_MODEL_COST_MAP") == "True"
    assert completer._router is not None


def test_dockerfile_worker_stage_sets_litellm_local_cost_map() -> None:
    text = DOCKERFILE.read_text(encoding="utf-8")
    parts = re.split(r"^FROM\s+", text, flags=re.MULTILINE)[1:]
    worker_stages = [p for p in parts if p.splitlines()[0].strip().endswith(" AS worker")]
    assert len(worker_stages) == 1
    assert "LITELLM_LOCAL_MODEL_COST_MAP=True" in worker_stages[0]


def test_compose_worker_services_set_litellm_local_cost_map() -> None:
    compose = yaml.safe_load(COMPOSE_FILE.read_text(encoding="utf-8"))
    for service_name in ("worker", "worker-bulk", "evals"):
        env = compose["services"][service_name].get("environment", {})
        assert env.get("LITELLM_LOCAL_MODEL_COST_MAP") == "True", (
            f"{service_name} must set LITELLM_LOCAL_MODEL_COST_MAP: 'True'"
        )
