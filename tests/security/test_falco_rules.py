"""Tests for Falco rules and generated lists."""

import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.build_falco_lists import build_lists  # noqa: E402

EXPECTED_PATH = REPO_ROOT / "infra/falco/expected_programs.yaml"
GENERATED_PATH = REPO_ROOT / "infra/falco/generated_lists.yaml"
RULES_PATH = REPO_ROOT / "infra/falco/techradar_rules.yaml"
COMPOSE_PATH = REPO_ROOT / "compose.yaml"

REQUIRED_RULES = {
    "TR shell or package manager in container": "CRITICAL",
    "TR network tool in container": "CRITICAL",
    "TR unexpected program": "WARNING",
    "TR connection from no-network service": "CRITICAL",
    "TR connection outside allowed peers": "CRITICAL",
    "TR outbound not via squid": "CRITICAL",
    "TR secret read by unexpected program": "CRITICAL",
    "TR write outside tmpfs or volumes": "WARNING",
    "TR new root process": "CRITICAL",
    "TR docker socket access": "CRITICAL",
}


def test_every_compose_service_has_expected_programs() -> None:
    expected = yaml.safe_load(EXPECTED_PATH.read_text())
    compose_services = set(yaml.safe_load(COMPOSE_PATH.read_text())["services"])
    configured = set(expected.get("services", {})) | set(expected.get("excluded_profiles", []))
    assert compose_services - configured == set()


def test_generated_lists_up_to_date() -> None:
    expected = yaml.safe_load(EXPECTED_PATH.read_text())
    assert build_lists(expected) == GENERATED_PATH.read_text()


def test_rules_file_has_required_rules() -> None:
    rules_data = yaml.safe_load(RULES_PATH.read_text())
    rules_by_name = {
        item["rule"]: item for item in rules_data if isinstance(item, dict) and "rule" in item
    }

    for name, priority in REQUIRED_RULES.items():
        assert name in rules_by_name, f"Missing rule: {name}"
        rule = rules_by_name[name]
        actual_priority = rule.get("priority")
        assert actual_priority == priority, (
            f"Priority mismatch for {name}: {actual_priority} != {priority}"
        )
        assert "condition" in rule, f"Missing condition for rule: {name}"
        assert "output" in rule, f"Missing output for rule: {name}"


def test_web_and_jarvis_services_covered_by_peer_rule() -> None:
    expected = yaml.safe_load(EXPECTED_PATH.read_text())
    internal = set(expected.get("internal_only", []))
    assert {"api", "api-voice", "jarvis", "web"} <= internal

    rules_data = yaml.safe_load(RULES_PATH.read_text())
    peer_rule = next(
        item
        for item in rules_data
        if isinstance(item, dict) and item.get("rule") == "TR connection outside allowed peers"
    )
    cond = peer_rule["condition"]
    for svc in ("api", "api-voice", "jarvis", "web"):
        assert f'container.name startswith "techradar-{svc}"' in cond, svc


def test_stage3_services_covered_by_falco_program_network_and_write_rules() -> None:
    expected = yaml.safe_load(EXPECTED_PATH.read_text())
    services = expected["services"]
    internal = set(expected["internal_only"])

    stage3_all = {
        "voice-worker",
        "languagetool",
        "searxng",
        "changedetection",
        "gpu-stats",
        "voice-live",
        "ollama-guard",
    }
    assert stage3_all <= set(services)
    assert {"voice-worker", "languagetool", "gpu-stats", "voice-live", "ollama-guard"} <= internal
    assert {"python", "procrastinate", "ffmpeg", "ffprobe"} <= set(services["voice-worker"])
    assert services["languagetool"] == ["java"]
    assert {"python", "python3", "granian"} <= set(services["searxng"])
    assert {"python", "python3"} <= set(services["changedetection"])

    rules_text = RULES_PATH.read_text()
    rules_data = yaml.safe_load(rules_text)
    by_name = {
        item["rule"]: item["condition"]
        for item in rules_data
        if isinstance(item, dict) and "rule" in item
    }

    # Prefix collision guard: techradar-ollama must never swallow techradar-ollama-guard.
    for line in rules_text.splitlines():
        if 'startswith "techradar-ollama"' in line:
            assert (
                'not container.name startswith "techradar-ollama-guard"' in line
                or 'not container.name contains "ollama-guard"' in line
            ), line

    peer_cond = by_name["TR connection outside allowed peers"]
    for svc in ("voice-worker", "languagetool", "gpu-stats", "ollama-guard", "voice-live"):
        assert f'container.name startswith "techradar-{svc}"' in peer_cond, svc
    assert "100.64.0.0/10" in peer_cond
    assert "fd7a:115c:a1e0::/48" in peer_cond
    # Falco 0.45+ rejects string operators like `startswith` on IP/network fields.
    assert "fd.rip startswith" not in rules_text
    assert "fd.sip startswith" not in rules_text

    squid_cond = by_name["TR outbound not via squid"]
    for svc in ("searxng", "changedetection"):
        assert f'container.name startswith "techradar-{svc}"' in squid_cond, svc

    write_cond = by_name["TR write outside tmpfs or volumes"]
    for svc, path in (
        ("voice-live", "/run/techradar/"),
        ("searxng", "/var/cache/searxng/"),
        ("changedetection", "/datastore/"),
    ):
        assert f'container.name startswith "techradar-{svc}"' in write_cond
        assert path in write_cond

    # Docker runc healthcheck init (proc=6 init) runs as uid 0 before dropping to 1000;
    # TR new root process must exclude tr_runtime_setup just like the other container rules.
    assert "not tr_runtime_setup" in by_name["TR new root process"]
