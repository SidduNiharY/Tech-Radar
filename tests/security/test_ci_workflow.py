"""Security invariants for GitHub Actions CI workflows (SEC-08, SEC-33, SEC-55).

Locks .github/workflows/ci.yml into parity with Makefile and
scripts/install_security_tools.sh so scanners, checksums, import contracts,
and 40-character Action SHAs cannot quietly drift or get weakened.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS_DIR = ROOT / ".github" / "workflows"
CI_WORKFLOW = WORKFLOWS_DIR / "ci.yml"
MAKEFILE = ROOT / "Makefile"
INSTALL_TOOLS_SCRIPT = ROOT / "scripts" / "install_security_tools.sh"

_ACTION_SHA_RE = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")
_FETCH_RE = re.compile(
    r'fetch\s+"(?P<url>[^"]+)"\s+\\\s*\n\s*(?P<sha>[0-9a-f]{64})\s+"[^"]+"',
    re.MULTILINE,
)


def _load_ci() -> dict:
    return yaml.safe_load(CI_WORKFLOW.read_text(encoding="utf-8"))


def _all_steps(workflow: dict) -> list[tuple[str, dict]]:
    steps: list[tuple[str, dict]] = []
    for job_name, job in (workflow.get("jobs") or {}).items():
        for step in job.get("steps") or []:
            steps.append((job_name, step))
    return steps


def _all_run_blocks(workflow: dict) -> list[str]:
    return [str(step["run"]) for _, step in _all_steps(workflow) if "run" in step]


def _pinned_tools_from_installer() -> dict[str, tuple[str, str]]:
    """Parse (url, sha256) pairs from scripts/install_security_tools.sh."""
    text = INSTALL_TOOLS_SCRIPT.read_text(encoding="utf-8")
    gh_match = re.search(r"^GH=(.+)$", text, re.MULTILINE)
    assert gh_match, "GH base URL missing in scripts/install_security_tools.sh"
    gh_base = gh_match.group(1).strip()

    tools: dict[str, tuple[str, str]] = {}
    for m in _FETCH_RE.finditer(text):
        url = m.group("url").replace("$GH", gh_base)
        sha = m.group("sha")
        for name in ("gitleaks", "trivy", "osv-scanner", "hadolint"):
            if f"/{name}/" in url:
                tools[name] = (url, sha)
                break
    return tools


def test_all_github_actions_pinned_to_40_char_sha() -> None:
    workflows = sorted(WORKFLOWS_DIR.glob("*.y*ml"))
    assert workflows, "No workflow files found under .github/workflows/"

    uses_count = 0
    for wf_path in workflows:
        wf = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
        for job_name, step in _all_steps(wf):
            uses = step.get("uses")
            if uses is None:
                continue
            uses_count += 1
            assert _ACTION_SHA_RE.fullmatch(str(uses).strip()), (
                f"{wf_path.name} job {job_name!r} uses unpinned action: {uses!r} (SEC-33)"
            )
    assert uses_count > 0


def test_ci_permissions_are_read_only() -> None:
    ci = _load_ci()
    assert ci.get("permissions") == {"contents": "read"}
    for job_name, job in ci.get("jobs", {}).items():
        job_perms = job.get("permissions")
        assert job_perms is None or job_perms == {"contents": "read"}, (
            f"Job {job_name!r} must not escalate permissions: {job_perms!r}"
        )


def test_ci_runs_lint_imports() -> None:
    runs = "\n".join(_all_run_blocks(_load_ci()))
    assert re.search(r"\buv run\b[^\n]*\blint-imports\b", runs), "CI must run `uv run lint-imports`"


def test_ci_pins_semgrep_version_matching_makefile() -> None:
    makefile_text = MAKEFILE.read_text(encoding="utf-8")
    pin_match = re.search(r"semgrep==([0-9]+\.[0-9]+\.[0-9]+)", makefile_text)
    assert pin_match, "Makefile must pin semgrep==X.Y.Z"
    pinned = f"semgrep=={pin_match.group(1)}"

    ci = _load_ci()
    semgrep_runs = [run for run in _all_run_blocks(ci) if "semgrep" in run]
    assert semgrep_runs, "CI must run semgrep"
    for run in semgrep_runs:
        assert pinned in run, f"Semgrep step must pin {pinned}: {run!r}"
        assert "uvx semgrep " not in run, f"Unpinned `uvx semgrep` forbidden: {run!r}"

    joined = "\n".join(semgrep_runs)
    assert "--test security/semgrep" in joined
    assert "scan --error --config security/semgrep/rules.yaml src" in joined


def test_ci_verifies_sha256_for_all_downloaded_tools() -> None:
    installer_tools = _pinned_tools_from_installer()
    assert set(installer_tools) == {"gitleaks", "trivy", "osv-scanner", "hadolint"}

    ci = _load_ci()
    curl_steps = [
        (job_name, str(step["run"]))
        for job_name, step in _all_steps(ci)
        if "curl" in str(step.get("run", ""))
    ]
    assert len(curl_steps) >= len(installer_tools)

    for job_name, run in curl_steps:
        assert "--proto '=https'" in run, f"{job_name} curl must enforce HTTPS: {run!r}"
        assert "sha256sum --check" in run, (
            f"{job_name} downloaded binary must verify SHA-256 via sha256sum --check"
        )

    all_runs = "\n".join(_all_run_blocks(ci))
    for tool_name, (url, sha) in installer_tools.items():
        assert url in all_runs, f"CI missing pinned URL for {tool_name}: {url}"
        assert sha in all_runs, f"CI missing pinned SHA-256 for {tool_name}: {sha}"


def test_ci_runs_all_makefile_security_scanners_and_policy_checks() -> None:
    ci = _load_ci()
    all_runs = "\n".join(_all_run_blocks(ci))

    required_commands = [
        "gitleaks git --redact --no-banner .",
        "trivy config --exit-code 1 --severity HIGH,CRITICAL --ignorefile .trivyignore.yaml .",
        "hadolint infra/docker/Dockerfile infra/postgres/Dockerfile apps/web/Dockerfile",
        "osv-scanner scan source -L uv.lock",
        "shellcheck",
        "scripts/check_deps.py",
        "scripts/check_mcp.py",
        "scripts/check_skills.py",
    ]
    for cmd in required_commands:
        assert cmd in all_runs, f"CI missing required security/policy command: {cmd!r}"

    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    assert "hadolint infra/docker/Dockerfile infra/postgres/Dockerfile apps/web/Dockerfile" in (
        makefile
    )


def test_ci_never_suppresses_security_failures() -> None:
    ci = _load_ci()
    for job_name, job in ci.get("jobs", {}).items():
        assert not job.get("continue-on-error"), f"Job {job_name!r} sets continue-on-error"
        for step in job.get("steps") or []:
            assert not step.get("continue-on-error"), (
                f"Step {step.get('name')!r} in {job_name!r} sets continue-on-error"
            )
