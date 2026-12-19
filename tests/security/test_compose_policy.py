import re
from pathlib import Path

import pytest
import yaml

COMPOSE_FILE = Path("compose.yaml")
EXC_FILE = Path("infra/policy/compose_exceptions.yaml")


@pytest.fixture(scope="module")
def compose_data():
    if not COMPOSE_FILE.is_file():
        pytest.fail("compose.yaml not found")
    return yaml.safe_load(COMPOSE_FILE.read_text())


@pytest.fixture(scope="module")
def exceptions_data():
    if not EXC_FILE.is_file():
        return {}
    return yaml.safe_load(EXC_FILE.read_text()) or {}


def test_compose_files_exist():
    assert COMPOSE_FILE.is_file(), "compose.yaml must exist"
    assert EXC_FILE.is_file(), "infra/policy/compose_exceptions.yaml must exist"


def test_ports_bound_to_loopback(compose_data):
    for name, svc in compose_data.get("services", {}).items():
        for port in svc.get("ports", []):
            assert str(port).startswith("127.0.0.1:"), f"{name} port {port} not bound to 127.0.0.1"


def test_cap_drop_all_and_no_new_privileges(compose_data):
    for name, svc in compose_data.get("services", {}).items():
        assert svc.get("cap_drop") == ["ALL"], f"{name} must have cap_drop: [ALL]"
        assert "no-new-privileges:true" in svc.get("security_opt", []), (
            f"{name} must have no-new-privileges:true in security_opt"
        )


def test_no_privileged_no_host_network(compose_data, exceptions_data):
    for name, svc in compose_data.get("services", {}).items():
        assert not svc.get("privileged"), f"{name} must not be privileged"
        assert svc.get("network_mode") != "host" or name in exceptions_data.get(
            "host_network", {}
        ), f"{name} must not use host network without exception"


def test_no_dangerous_mounts(compose_data):
    for name, svc in compose_data.get("services", {}).items():
        srcs = [str(v).split(":")[0] for v in svc.get("volumes", [])]
        assert not any(
            s in {"/", "/home", "/var/run/docker.sock"} or s.startswith("~") for s in srcs
        ), f"{name} has dangerous volume mount: {srcs}"


def test_limits_present(compose_data):
    for name, svc in compose_data.get("services", {}).items():
        assert {"mem_limit", "cpus", "pids_limit"} <= svc.keys(), f"{name} missing resource limits"


def test_read_only_or_excepted(compose_data, exceptions_data):
    for name, svc in compose_data.get("services", {}).items():
        assert svc.get("read_only") is True or name in exceptions_data.get("writable_root", {}), (
            f"{name} must be read_only or excepted"
        )


def test_non_root_or_excepted(compose_data, exceptions_data):
    for name, svc in compose_data.get("services", {}).items():
        assert str(svc.get("user", "root")) not in {
            "root",
            "0",
            "0:0",
        } or name in exceptions_data.get("root_start", {}), (
            f"{name} must not run as root without exception"
        )


def test_image_pinned_by_digest(compose_data):
    for name, svc in compose_data.get("services", {}).items():
        img = svc.get("image")
        assert "build" in svc or (
            img and re.fullmatch(r"[^:@\s]+:[^:@\s]+@sha256:[0-9a-f]{64}", img)
        ), f"{name} image {img} must be pinned by sha256 digest"


def test_healthchecks_use_exec_form(compose_data):
    for name, svc in compose_data.get("services", {}).items():
        hc = svc.get("healthcheck")
        assert hc is None or (isinstance(hc.get("test"), list) and hc["test"][0] == "CMD"), (
            f"{name} healthcheck must use exec form ['CMD', ...]"
        )


def test_dockerfile_from_pinned_by_digest():
    dockerfiles = sorted(
        [*Path("infra").rglob("Dockerfile*"), *Path("apps/web").glob("Dockerfile*")]
    )
    for dockerfile in dockerfiles:
        stages = set()
        for line in dockerfile.read_text().splitlines():
            if line.strip().upper().startswith("FROM "):
                parts = line.split()
                ref = parts[1]
                if ref not in stages:
                    assert re.search(r"@sha256:[0-9a-f]{64}$", ref), f"{dockerfile}: {ref}"
                if len(parts) >= 4 and parts[2].upper() == "AS":
                    stages.add(parts[3])


def test_log_size_limited(compose_data):
    for name, svc in compose_data.get("services", {}).items():
        assert svc.get("logging", {}).get("options", {}).get("max-size"), (
            f"{name} must have max-size log limit"
        )


def test_parser_has_no_network(compose_data):
    if "parser" in compose_data.get("services", {}):
        assert compose_data["services"]["parser"].get("network_mode") == "none"


def test_clamav_has_no_network(compose_data):
    if "clamav" in compose_data.get("services", {}):
        assert compose_data["services"]["clamav"].get("network_mode") == "none"


def _is_internet_network(cfg: dict | None) -> bool:
    """True unless the network is internal or explicitly disables outbound NAT masquerade."""
    data = cfg or {}
    if data.get("internal"):
        return False
    driver_opts = data.get("driver_opts") or {}
    return str(driver_opts.get("com.docker.network.bridge.enable_ip_masquerade", "")).lower() != (
        "false"
    )


def test_only_allowed_services_on_internet_networks(compose_data):
    open_nets = {
        n for n, cfg in compose_data.get("networks", {}).items() if _is_internet_network(cfg)
    }
    for name, svc in compose_data.get("services", {}).items():
        if set(svc.get("networks", [])) & open_nets or (
            not svc.get("networks") and svc.get("network_mode") != "none"
        ):
            assert name in {"squid", "ollama-pull", "egress-probe"}, (
                f"{name} cannot be on non-internal network"
            )


def test_edge_network_has_no_masquerade(compose_data):
    edge = compose_data["networks"]["edge"]
    assert edge.get("driver") == "bridge"
    assert not edge.get("internal")
    opts = edge.get("driver_opts") or {}
    assert opts.get("com.docker.network.bridge.enable_ip_masquerade") == "false"


def test_only_web_on_edge(compose_data):
    holders = {
        name
        for name, svc in compose_data["services"].items()
        if "edge" in (svc.get("networks") or [])
    }
    assert holders == {"web"}


def test_web_internal_network_is_internal(compose_data):
    assert compose_data["networks"]["web_internal"].get("internal") is True
    holders = {
        name
        for name, svc in compose_data["services"].items()
        if "web_internal" in (svc.get("networks") or [])
    }
    assert holders == {"api", "web"}


def test_ollama_origins_not_wildcard(compose_data):
    if "ollama" in compose_data.get("services", {}):
        env = compose_data["services"]["ollama"].get("environment", {})
        text = " ".join(env) if isinstance(env, list) else str(env.get("OLLAMA_ORIGINS", ""))
        assert "*" not in text, "Ollama origins must not contain wildcard *"


def test_exceptions_have_reasons(exceptions_data):
    for group_name, group in exceptions_data.items():
        for name, entry in group.items():
            assert len(entry.get("reason", "")) >= 20, (
                f"{group_name}.{name} reason must be >= 20 chars"
            )


def test_always_on_services_come_back_after_a_reboot(compose_data):
    # 2026-11-13: after the TUF rebooted, postgres and squid stayed down
    # (no restart policy), so the integrity check had nothing to check.
    for name in ["postgres", "squid"]:
        assert compose_data["services"][name].get("restart") == "unless-stopped", name


def test_worker_bulk_is_isolated_to_the_database(compose_data):
    # Phase 2c: big library jobs run in their own worker with no model,
    # internet or inbox access; it only reads and writes library job files.
    svc = compose_data["services"]["worker-bulk"]
    assert svc["networks"] == ["db"]
    assert "--queues=bulk" in svc["command"]
    mounts = {v.split(":")[1] for v in svc["volumes"]}
    assert mounts == {"/data/library", "/data/parse-jobs", "/data/clean"}
    assert svc["secrets"] == ["tr_app_password"]
    assert svc["user"] == "1000:1000" and svc["read_only"] is True


def test_falco_knows_the_new_programs():
    import yaml as _yaml

    data = _yaml.safe_load(Path("infra/falco/expected_programs.yaml").read_text())
    assert {"ffprobe", "ffmpeg"} <= set(data["services"]["parser"])
    assert "procrastinate" in data["services"]["worker"]
    assert "procrastinate" in data["services"]["worker-bulk"]
    assert "worker-bulk" in data["internal_only"]
    assert {"python", "uvicorn"} <= set(data["services"]["api"])
    assert {"python", "uvicorn"} <= set(data["services"]["api-voice"])
    assert {"python", "procrastinate"} <= set(data["services"]["jarvis"])
    assert data["services"]["web"] == ["node"]
    assert {"api", "api-voice", "jarvis", "web"} <= set(data["internal_only"])


def test_parser_writes_only_media_and_its_own_folders(compose_data):
    # Phase 2c Task 5 review: originals and raw are read-only; the only new rw mount
    # is library/media (audio segments). Never the whole library folder.
    svc = compose_data["services"]["parser"]
    rw, ro = set(), set()
    for v in svc["volumes"]:
        parts = v.split(":")
        (ro if len(parts) > 2 and "ro" in parts[2].split(",") else rw).add(parts[1])
    assert {"/data/raw", "/data/library/originals"} <= ro
    assert rw == {
        "/data/library/media",
        "/data/parse-jobs",
        "/data/clean",
        "/data/quarantine",
        "/run/clamav",
    }
    assert svc["network_mode"] == "none" and svc["read_only"] is True
    assert svc["cap_drop"] == ["ALL"] and svc["tmpfs"] == ["/tmp"]  # noqa: S108


def _mounts(svc: dict) -> tuple[set[str], set[str]]:
    """(rw, ro) container paths of a service's volumes."""
    rw, ro = set(), set()
    for v in svc.get("volumes", []):
        parts = str(v).split(":")
        (ro if len(parts) > 2 and "ro" in parts[2].split(",") else rw).add(parts[1])
    return rw, ro


def test_bot_mounts_only_the_quarantine_folder(compose_data):
    # /quarantine Delete unlinks the held copy (remove_held_file), so the bot needs rw on
    # data/quarantine. The originals of deleted held docs are removed by worker-bulk
    # (purge_deleted_held_docs), never by the bot.
    # Phase 3 Task 3 (2026-11-25): owner PDFs and pasted notes go to the bot's own drop folder
    # data/telegram-in; the worker moves them into raw/. Phase 6: voice notes go to data/voice/in
    # (rw), and outbox_worker reads generated TTS replies from data/voice/out (ro).
    svc = compose_data["services"]["bot"]
    rw, ro = _mounts(svc)
    assert rw == {"/data/quarantine", "/data/telegram-in", "/data/voice/in"}
    assert ro == {"/data/voice/out"}
    assert "./data/quarantine:/data/quarantine" in svc["volumes"]
    assert "./data/telegram-in:/data/telegram-in" in svc["volumes"]
    assert "./data/voice/in:/data/voice/in" in svc["volumes"]
    assert "./data/voice/out:/data/voice/out:ro" in svc["volumes"]
    assert svc["user"] == "1000:1000" and svc["read_only"] is True
    assert svc["cap_drop"] == ["ALL"] and svc["tmpfs"] == ["/tmp"]  # noqa: S108


def test_worker_mounts_backup_status_read_only(compose_data):
    svc = compose_data["services"]["worker"]
    rw, ro = _mounts(svc)
    assert "/data/status" in ro and "/data/status" not in rw
    assert "./data/status:/data/status:ro" in svc["volumes"]


def test_bot_has_no_access_to_library_files(compose_data):
    svc = compose_data["services"]["bot"]
    rw, ro = _mounts(svc)
    sources = {str(v).split(":")[0].rstrip("/") for v in svc.get("volumes", [])}
    for path in rw | ro:
        assert not path.startswith(("/data/library", "/data/clean", "/data/raw")), path
    for src in sources:
        assert not src.startswith(("./data/library", "./data/clean", "./data/raw")), src
        assert src not in {".", "./data"}, src


def test_owner_drop_folder_is_only_where_the_code_uses_it(compose_data):
    # Phase 3 Task 3: the bot writes data/telegram-in, the worker's owner_file job reads it
    # and removes what it took. The parser and every other service never see it, and it is
    # its own folder: never raw/, parse-jobs/ or the whole data folder.
    holders = {
        name
        for name, svc in compose_data["services"].items()
        if any(str(v).split(":")[1] == "/data/telegram-in" for v in svc.get("volumes", []))
    }
    assert holders == {"bot", "worker"}
    for name in holders:
        svc = compose_data["services"][name]
        assert "./data/telegram-in:/data/telegram-in" in svc["volumes"], name


def test_voice_audio_is_only_where_the_code_uses_it(compose_data):
    # Phase 6: the bot writes voice/in only; the worker's cleanup_voice_job deletes recordings
    # and spoken replies after 24 hours; the API streams kept recordings and word drills :ro.
    # The parser and every other service never see them.
    holders = {
        name
        for name, svc in compose_data["services"].items()
        if any(str(v).split(":")[1].startswith("/data/voice") for v in svc.get("volumes", []))
    }
    assert holders == {"api", "bot", "worker"}
    bot_rw, _ = _mounts(compose_data["services"]["bot"])
    assert {p for p in bot_rw if p.startswith("/data/voice")} == {"/data/voice/in"}
    api_rw, api_ro = _mounts(compose_data["services"]["api"])
    assert not {p for p in api_rw if p.startswith("/data/voice")}
    assert {p for p in api_ro if p.startswith("/data/voice")} == {
        "/data/voice/in",
        "/data/voice/words",
    }
    assert "./data/voice:/data/voice" in compose_data["services"]["worker"]["volumes"]


def test_library_uploads_are_only_in_api_and_worker(compose_data):
    # Phase 4 Task 6c (SEC-57, D48): web uploads land in data/library-uploads (written by api),
    # and worker's intake_library picks them up into the sandboxed intake pipeline.
    holders = {
        name
        for name, svc in compose_data["services"].items()
        if any(str(v).split(":")[1] == "/data/library-uploads" for v in svc.get("volumes", []))
    }
    assert holders == {"api", "worker"}
    for name in holders:
        assert (
            "./data/library-uploads:/data/library-uploads"
            in compose_data["services"][name]["volumes"]
        ), name


def test_worker_can_read_and_sweep_the_quarantine_folder(compose_data):
    # pipeline/process.py lists quarantine/<job_id>/ (held_file); retention unlinks expired
    # held files there, so rw. Exactly one mount: the folder, not /data.
    svc = compose_data["services"]["worker"]
    rw, _ro = _mounts(svc)
    assert "/data/quarantine" in rw
    assert "./data/quarantine:/data/quarantine" in svc["volumes"]
    assert "/data" not in rw


def test_quarantine_mounts_are_only_where_the_code_uses_them(compose_data):
    # Writers: parser (gateway.quarantine_file), worker (retention), bot (/quarantine Delete),
    # and api (POST /v1/tickets/confirm running quarantine.delete -> remove_held_file).
    # worker-bulk only records paths (hold_library_doc), no mount.
    holders = {
        name
        for name, svc in compose_data["services"].items()
        if any(str(v).split(":")[1] == "/data/quarantine" for v in svc.get("volumes", []))
    }
    assert holders == {"parser", "worker", "bot", "api"}


def test_parser_runs_under_an_init_process(compose_data):
    # The parser starts ffmpeg, ffprobe and OCR children for each job; an init process
    # (tini) reaps any that outlive their job, so zombies never pile up (SEC-06).
    svc = compose_data["services"]["parser"]
    assert svc.get("init") is True
    assert svc["network_mode"] == "none" and svc["read_only"] is True


def test_clamav_and_updater_run_non_root_without_init_shell(compose_data, exceptions_data):
    # Direct clamd/freshclam entrypoints avoid the upstream /init shell (blocked by Falco)
    # and drop UID 0 completely; parser joins gid 101 to reach the mode-0660 clamd socket.
    clamav = compose_data["services"]["clamav"]
    assert clamav["user"] == "100:101"
    assert clamav["entrypoint"] == ["clamd", "--foreground"]
    assert clamav["network_mode"] == "none"
    assert clamav["read_only"] is True
    assert clamav["cap_drop"] == ["ALL"]
    assert "clamav-db:/var/lib/clamav:ro" in clamav["volumes"]
    assert "clamav-run:/run/clamav" in clamav["volumes"]

    parser = compose_data["services"]["parser"]
    assert "101" in [str(g) for g in parser.get("group_add", [])]
    assert "clamav-run:/run/clamav" in parser["volumes"]

    updater = compose_data["services"]["clamav-update"]
    assert updater["user"] == "100:101"
    assert updater["entrypoint"] == ["freshclam"]
    assert updater["read_only"] is True
    assert updater["cap_drop"] == ["ALL"]
    assert "/var/log/clamav:uid=100,gid=101,mode=0755" in updater.get("tmpfs", [])

    run_vol = compose_data["volumes"]["clamav-run"]
    opts = run_vol["driver_opts"]
    assert opts["type"] == "tmpfs" and opts["device"] == "tmpfs"
    assert {"uid=100", "gid=101", "mode=0750"} <= set(opts["o"].split(","))
    assert "clamav-sock" not in compose_data["volumes"]

    root_exc = exceptions_data.get("root_start", {})
    assert "clamav" not in root_exc and "clamav-update" not in root_exc


def test_api_service_is_hardened_and_internal_only(compose_data):
    # Phase 4 Task 6 (SEC-02, SEC-07, SEC-27, D20): api sits strictly on internal networks with
    # zero published ports, read-only vault/alerts/models/voice mounts, and rw only for uploads
    # and quarantine delete tickets.
    svc = compose_data["services"]["api"]
    assert "ports" not in svc
    assert svc["profiles"] == ["web"]
    assert svc["networks"] == ["db", "llm", "web_internal"]
    assert svc["build"]["target"] == "api"
    assert svc["user"] == "1000:1000" and svc["read_only"] is True
    assert svc["cap_drop"] == ["ALL"]
    rw, ro = _mounts(svc)
    assert rw == {"/data/library-uploads", "/data/quarantine"}
    assert ro == {
        "/data/vault",
        "/alerts",
        "/data/voice/in",
        "/data/voice/words",
        "/infra/models/roles.yaml",
        "/infra/models/approved.yaml",
    }
    assert set(svc["secrets"]) == {"tr_app_password", "tr_ro_password", "api_service_token"}
    env = svc["environment"]
    assert env["TR_ENV"] == "${TR_ENV:-prod}"
    assert env["TR_ALERT_LOG"] == "/alerts/alerts.jsonl"
    assert env["TR_SECRETS_DIR"] == "/run/secrets"


def test_web_service_is_hardened_and_loopback_only(compose_data):
    # Phase 4 Task 6 (SEC-02, SEC-07, SEC-27, SEC-54): Next.js BFF publishes loopback-only port
    # 127.0.0.1:3000:3000, mounts zero host volumes, and fails closed when owner/origin are unset.
    svc = compose_data["services"]["web"]
    assert svc["profiles"] == ["web"]
    assert svc["networks"] == ["web_internal", "edge"]
    assert svc["ports"] == ["127.0.0.1:3000:3000"]
    assert svc["build"] == {"context": "./apps/web", "dockerfile": "Dockerfile"}
    assert svc["user"] == "1000:1000" and svc["read_only"] is True
    assert svc["cap_drop"] == ["ALL"]
    assert not svc.get("volumes")
    assert {"/tmp", "/app/.next/cache:uid=1000,gid=1000"} <= set(svc.get("tmpfs", []))  # noqa: S108
    assert svc["secrets"] == ["api_service_token"]
    env = svc["environment"]
    assert env["NODE_ENV"] == "production"
    assert env["NEXT_TELEMETRY_DISABLED"] == "1"
    assert env["TR_API_URL"] == "http://api:8000"
    assert env["TR_API_SERVICE_TOKEN_FILE"] == "/run/secrets/api_service_token"  # noqa: S105
    assert env["TR_OWNER_LOGIN"] == "${TR_OWNER_LOGIN:-}"
    assert env["TR_PUBLIC_ORIGIN"] == "${TR_PUBLIC_ORIGIN:-}"


def test_api_voice_has_no_tcp_port_and_uses_unix_socket(compose_data):
    # Phase 12 Task 4 (SEC-27, D44): api-voice exposes zero TCP ports and binds exclusively to
    # the shared Unix domain socket volume for the host-side voice-live client.
    svc = compose_data["services"]["api-voice"]
    assert "ports" not in svc
    assert svc["profiles"] == ["jarvis"]
    assert svc["networks"] == ["db"]
    assert svc["build"]["target"] == "api"
    assert svc["user"] == "1000:1000" and svc["read_only"] is True
    assert svc["cap_drop"] == ["ALL"]
    cmd = svc["command"]
    assert "--uds" in cmd and "/run/techradar/api.sock" in cmd
    assert "--no-proxy-headers" in cmd
    assert svc["volumes"] == ["api-sock:/run/techradar"]
    assert set(svc["secrets"]) == {"tr_app_password", "tr_ro_password", "api_service_token"}
    assert svc["environment"]["TR_ENV"] == "${TR_ENV:-prod}"

    sock_vol = compose_data["volumes"]["api-sock"]
    opts = sock_vol["driver_opts"]
    assert opts["type"] == "tmpfs" and opts["device"] == "tmpfs"
    assert {"uid=1000", "gid=1000", "mode=0750"} <= set(opts["o"].split(","))


def test_jarvis_worker_is_isolated_to_jarvis_queue_and_subdir(compose_data):
    # Phase 12 Task 4: dedicated Jarvis worker consumes only the jarvis queue with concurrency=1,
    # mounts the vault read-only with rw overlay restricted to /data/vault/jarvis.
    svc = compose_data["services"]["jarvis"]
    assert "ports" not in svc
    assert svc["profiles"] == ["jarvis"]
    assert svc["networks"] == ["db", "llm"]
    assert svc["build"]["target"] == "worker"
    assert "--queues=jarvis" in svc["command"]
    assert "--concurrency=1" in svc["command"]
    assert svc["user"] == "1000:1000" and svc["read_only"] is True
    assert svc["cap_drop"] == ["ALL"]
    rw, ro = _mounts(svc)
    assert rw == {"/data/vault/jarvis"}
    assert ro == {"/data/vault", "/infra/models/roles.yaml"}
    assert svc["secrets"] == ["tr_app_password"]
    assert svc["environment"]["LITELLM_LOCAL_MODEL_COST_MAP"] == "True"


def test_secrets_example_documents_and_stubs_web_and_voice_tokens():
    readme = Path("secrets.example/README.md").read_text(encoding="utf-8")
    for name in ("api_service_token", "voice_live_token", "tr_bot_password"):
        stub = Path("secrets.example") / name
        assert stub.is_file(), stub
        content = stub.read_text(encoding="utf-8").strip()
        assert content.startswith("dev-only-not-a-secret-"), (name, content)
        assert name in readme, name


def test_bot_uses_least_privilege_tr_bot_secret_without_blocking_postgres(compose_data):
    # SEC-50: bot authenticates as least-privilege tr_bot (never tr_app, never broadening tr_ro),
    # and postgres does not require tr_bot_password so `up -d postgres squid` works before setup.
    bot = compose_data["services"]["bot"]
    assert set(bot["secrets"]) == {"tr_bot_password", "telegram_bot_token"}
    assert "tr_app_password" not in bot["secrets"]
    assert "tr_ro_password" not in bot["secrets"]

    pg = compose_data["services"]["postgres"]
    assert "tr_bot_password" not in pg["secrets"]

    top_secrets = compose_data["secrets"]
    assert top_secrets["tr_bot_password"] == {"file": "./secrets/tr_bot_password"}


def test_worker_mounts_generated_snapshots_rw_exclusively(compose_data):
    # vault_edits_job persists generated-note baselines under /data/generated-snapshots
    # on a read-only root filesystem; only worker needs this mount, never /data wholesale.
    holders = {
        name
        for name, svc in compose_data["services"].items()
        if any(str(v).split(":")[1] == "/data/generated-snapshots" for v in svc.get("volumes", []))
    }
    assert holders == {"worker"}

    worker = compose_data["services"]["worker"]
    rw, ro = _mounts(worker)
    assert "/data/generated-snapshots" in rw
    assert "/data/generated-snapshots" not in ro
    assert "/data" not in rw
    assert "./data/generated-snapshots:/data/generated-snapshots" in worker["volumes"]


def test_python_services_define_telegram_owner_chat_id(compose_data):
    # Settings() requires TR_TELEGRAM_OWNER_CHAT_ID on startup; omitting it on any
    # Python service causes get_settings() crash-loops (caught by live simulate-2).
    python_services = (
        "migrate",
        "bot",
        "fetcher",
        "parser",
        "worker",
        "worker-bulk",
        "api",
        "api-voice",
        "jarvis",
    )
    for name in python_services:
        env = compose_data["services"][name].get("environment") or {}
        if isinstance(env, list):
            has_value = any(
                isinstance(entry, str)
                and entry.startswith("TR_TELEGRAM_OWNER_CHAT_ID=")
                and bool(entry.split("=", 1)[1].strip())
                for entry in env
            )
        else:
            has_value = bool(str(env.get("TR_TELEGRAM_OWNER_CHAT_ID") or "").strip())
        assert has_value, (
            f"{name} must define a non-empty TR_TELEGRAM_OWNER_CHAT_ID to avoid "
            "get_settings() crash-loop"
        )
