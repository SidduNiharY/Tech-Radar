"""Runtime images must not carry the uv binaries.

uv is only needed to build the .venv. Shipping /bin/uv and /bin/uvx added
12 HIGH/CRITICAL Trivy findings (zip, quinn-proto, rustls-webpki) to every
image, so the Dockerfile builds in a `build` stage and copies only /app.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "infra" / "docker" / "Dockerfile"
WEB_DOCKERFILE = ROOT / "apps" / "web" / "Dockerfile"
SERVICES = [
    "migrate",
    "bot",
    "fetcher",
    "parser",
    "worker",
    "api",
    "voice-worker",
    "voice-live",
    "gpu-stats",
    "ollama-guard",
]


def stages(dockerfile: Path = DOCKERFILE) -> dict[str, str]:
    text = dockerfile.read_text(encoding="utf-8")
    parts = re.split(r"^FROM\s+", text, flags=re.MULTILINE)[1:]
    out = {}
    for part in parts:
        header, _, body = part.partition("\n")
        name = header.split(" AS ")[-1].strip() if " AS " in header else header.strip()
        out[name] = header + "\n" + body
    return out


def lineage(name: str, all_stages: dict[str, str]) -> list[str]:
    chain = []
    while name in all_stages:
        chain.append(name)
        parent = all_stages[name].split("\n", 1)[0].split(" AS ")[0].strip()
        name = parent
    return chain


def test_service_stages_never_copy_uv():
    all_stages = stages()
    for service in SERVICES:
        for stage in lineage(service, all_stages):
            assert "astral-sh/uv" not in all_stages[stage], f"{service} inherits uv via {stage}"


def test_compose_never_calls_uv():
    for f in ROOT.glob("compose*.yaml"):
        assert '"uv"' not in f.read_text(encoding="utf-8"), f


def test_runtime_stage_drops_pip():
    # The base image's pip vendors old urllib3, msgpack and setuptools (5 HIGH
    # findings). The app never uses pip: uv builds the .venv.
    assert "pip uninstall" in stages()["runtime"]


def test_runtime_stage_pins_debian_security_fixes():
    runtime = stages()["runtime"]
    for pin in (
        "apt=3.0.4",
        "libapt-pkg7.0=3.0.4",
        "zlib1g=1:1.3.dfsg+really1.3.1-1+deb13u1",
        "openssl=3.5.10-1~deb13u1",
        "libssl3t64=3.5.10-1~deb13u1",
        "openssl-provider-legacy=3.5.10-1~deb13u1",
        "libzstd1=1.5.7+dfsg-1+deb13u1",
        "libc-bin=2.41-12+deb13u6",
        "libc6=2.41-12+deb13u6",
        "login.defs=1:4.17.5-0+deb13u1",
        "passwd=1:4.17.5-0+deb13u1",
    ):
        assert pin in runtime, pin
    # krb5 and dbus libs belong in parser (pulled in by ffmpeg), never runtime.
    assert "libkrb5-3" not in runtime
    assert "libdbus-1-3" not in runtime


def test_parser_stage_pins_ffmpeg_and_krb5_security_fixes():
    parser = stages()["parser"]
    runtime = stages()["runtime"]
    for pin in (
        "ffmpeg=7:7.1.6-0+deb13u1",
        "libdbus-1-3=1.16.6-0+deb13u1",
        "libgssapi-krb5-2=1.21.3-5+deb13u2",
        "libk5crypto3=1.21.3-5+deb13u2",
        "libkrb5-3=1.21.3-5+deb13u2",
        "libkrb5support0=1.21.3-5+deb13u2",
        "libmagic-mgc=1:5.46-5",
        "libmagic1t64=1:5.46-5",
    ):
        assert pin in parser, pin
    assert "libmagic1t64" not in runtime
    assert "libmagic-mgc" not in runtime


def test_uv_downloads_are_cached_between_builds():
    # torch and its CUDA libraries are several GB; without a cache mount every
    # rebuild downloads them again. The cache never ends up in an image.
    text = DOCKERFILE.read_text(encoding="utf-8")
    syncs = [ln for ln in text.splitlines() if "uv sync" in ln]
    assert syncs
    for ln in syncs:
        assert "--mount=type=cache,target=/tmp/uv-cache,uid=1000,gid=1000" in ln, ln


PG_DOCKERFILE = ROOT / "infra" / "postgres" / "Dockerfile"


def test_postgres_image_replaces_gosu_and_pins_apt_fixes():
    # gosu is a Go binary whose bundled stdlib carried 26 HIGH/CRITICAL
    # findings; the entrypoint only uses it to switch to the postgres user,
    # which util-linux's setpriv does.
    text = PG_DOCKERFILE.read_text(encoding="utf-8")
    assert "infra/postgres/gosu /usr/local/bin/gosu" in text
    shim = (ROOT / "infra" / "postgres" / "gosu").read_text(encoding="utf-8")
    assert "exec setpriv" in shim and "--init-groups" in shim
    for pin in (
        "postgresql-18-pgaudit=18.1-1.pgdg12+1",
        "apt=2.6.2",
        "libapt-pkg6.0=2.6.2",
        "libpam-modules=1.5.2-6+deb12u3",
        "libpam-modules-bin=1.5.2-6+deb12u3",
        "libpam-runtime=1.5.2-6+deb12u3",
        "libpam0g=1.5.2-6+deb12u3",
        "libzstd1=1.5.4+dfsg2-5+deb12u1",
        "zstd=1.5.4+dfsg2-5+deb12u1",
        "zlib1g=1:1.2.13.dfsg-1+deb12u1",
        "bsdutils=1:2.38.1-5+deb12u4",
        "libblkid1=2.38.1-5+deb12u4",
        "libc-bin=2.36-9+deb12u15",
        "libc-l10n=2.36-9+deb12u15",
        "libc6=2.36-9+deb12u15",
        "libmount1=2.38.1-5+deb12u4",
        "libsmartcols1=2.38.1-5+deb12u4",
        "libuuid1=2.38.1-5+deb12u4",
        "locales=2.36-9+deb12u15",
        "login=1:4.13.1+dfsg1-0+deb12u1",
        "mount=2.38.1-5+deb12u4",
        "passwd=1:4.13.1+dfsg1-0+deb12u1",
        "util-linux=2.38.1-5+deb12u4",
        "util-linux-extra=2.38.1-5+deb12u4",
    ):
        assert pin in text, pin


def test_api_stage_builds_without_heavy_extras_and_runs_non_root():
    all_stages = stages()
    assert "api-build" in all_stages and "api" in all_stages
    api_build = all_stages["api-build"]
    assert "uv sync --frozen --no-dev --extra api" in api_build
    for heavy in ("--extra rag", "--extra parser", "--extra worker"):
        assert heavy not in api_build
    api_stage = all_stages["api"]
    assert "COPY --from=api-build /app /app" in api_stage
    assert "USER 1000:1000" in api_stage
    assert '"uvicorn", "techradar.api.main:app"' in api_stage
    assert '"--host", "0.0.0.0", "--port", "8000"' in api_stage


def test_python_never_writes_bytecode_in_read_only_containers():
    # Python tried to write stdlib .pyc files into the read-only image; the
    # writes fail but Falco flags every attempt (seen on the TUF 2026-11-13).
    assert "PYTHONDONTWRITEBYTECODE=1" in stages()["runtime"]


def test_stage3_python_stages_use_minimal_extras_and_non_root():
    all_stages = stages()
    for name in ("voice-worker", "voice-live", "gpu-stats", "ollama-guard"):
        assert name in all_stages, name
        assert all_stages[name].startswith(f"runtime AS {name}\n")

    assert (
        "uv sync --frozen --no-dev --extra worker --extra rag --extra voice"
        in (all_stages["voice-worker-build"])
    )
    assert "ffmpeg=7:7.1.6-0+deb13u1" in all_stages["voice-worker"]
    assert "USER 1000:1000" in all_stages["voice-worker"]
    assert "HF_HUB_OFFLINE=1" in all_stages["voice-worker"]

    assert "uv sync --frozen --no-dev --extra voice-live" in all_stages["voice-live-build"]
    assert "USER 1000:1000" in all_stages["voice-live"]
    assert "HF_HUB_OFFLINE=1" in all_stages["voice-live"]

    gpu_build = all_stages["gpu-stats-build"]
    assert "uv sync --frozen --no-dev --extra gpu-stats" in gpu_build
    for heavy in ("--extra rag", "--extra parser", "--extra worker", "--extra voice"):
        assert heavy not in gpu_build
    assert "USER 1000:1000" in all_stages["gpu-stats"]
    assert '"techradar.models.gpu_stats"' in all_stages["gpu-stats"]

    guard_stage = all_stages["ollama-guard"]
    assert "COPY --from=migrate-build /app /app" in guard_stage
    assert "USER 1000:1000" in guard_stage


def test_web_dockerfile_is_hardened_standalone_non_root():
    assert WEB_DOCKERFILE.is_file(), "apps/web/Dockerfile must exist"
    web_stages = stages(WEB_DOCKERFILE)
    assert {"base", "deps", "builder", "runner"} <= set(web_stages)

    base = web_stages["base"]
    assert (
        "node:22-bookworm-slim@sha256:bb1bfa8eeb0ecbb463fc52f1b689d147b73f53cc57ab6cf0d22eb27504e27070"
        in base
    )

    deps = web_stages["deps"]
    assert "npm ci --ignore-scripts" in deps
    assert "NEXT_TELEMETRY_DISABLED=1" in deps

    builder = web_stages["builder"]
    assert "npm run build" in builder

    runner = web_stages["runner"]
    for pin in (
        "bsdutils=1:2.38.1-5+deb12u4",
        "libblkid1=2.38.1-5+deb12u4",
        "libc-bin=2.36-9+deb12u15",
        "libc6=2.36-9+deb12u15",
        "libmount1=2.38.1-5+deb12u4",
        "libpam-modules=1.5.2-6+deb12u3",
        "libpam-modules-bin=1.5.2-6+deb12u3",
        "libpam-runtime=1.5.2-6+deb12u3",
        "libpam0g=1.5.2-6+deb12u3",
        "libsmartcols1=2.38.1-5+deb12u4",
        "libuuid1=2.38.1-5+deb12u4",
        "libzstd1=1.5.4+dfsg2-5+deb12u1",
        "login=1:4.13.1+dfsg1-0+deb12u1",
        "mount=2.38.1-5+deb12u4",
        "passwd=1:4.13.1+dfsg1-0+deb12u1",
        "util-linux=2.38.1-5+deb12u4",
        "util-linux-extra=2.38.1-5+deb12u4",
        "zlib1g=1:1.2.13.dfsg-1+deb12u1",
    ):
        assert pin in runner, pin

    for removed in (
        "/var/lib/apt/lists/*",
        "/usr/local/lib/node_modules/npm",
        "/usr/local/lib/node_modules/corepack",
        "/opt/yarn-v1.22.22",
        "/usr/local/bin/npm",
        "/usr/local/bin/npx",
        "/usr/local/bin/corepack",
        "/usr/local/bin/yarn",
        "/usr/local/bin/yarnpkg",
    ):
        assert removed in runner, removed

    assert "mkdir -p /app/.next/cache" in runner
    assert "COPY --from=builder --chown=1000:1000 /app/.next/standalone ./" in runner
    assert "COPY --from=builder --chown=1000:1000 /app/.next/static ./.next/static" in runner
    assert "COPY --from=builder --chown=1000:1000 /app/public ./public" in runner
    assert "NODE_ENV=production" in runner
    assert "NEXT_TELEMETRY_DISABLED=1" in runner
    assert "USER 1000:1000" in runner
    assert "HEALTHCHECK" in runner and 'CMD ["node", "-e",' in runner
    assert 'CMD ["node", "server.js"]' in runner
