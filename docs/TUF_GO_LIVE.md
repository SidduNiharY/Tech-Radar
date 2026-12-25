# TUF Server (`jarvis`) Go-Live Playbook

Concise, ordered runbook to bring **TechRadar Brain** live on the Ubuntu TUF server (`jarvis`, RTX 3060) from Stage 3-complete `develop` through Gate 1→12 sign-off and promotion to `main`.

> **Security invariants:** Keep `infra/squid/allowlist.txt` locked until the owner approves each domain. Never bind host ports to `0.0.0.0`. Never commit or print files under `secrets/` (mode `0600`, owned `1000:1000`). Do **not** sign any row in [`docs/security/gates.md`](security/gates.md) until every automated, live, and owner check for that gate passes.

---

## Step 1 — Fix NVIDIA Kernel Module (`7.0.0-48-generic`)

Install the matching open NVIDIA kernel module for the running kernel and confirm GPU access before starting GPU-backed profiles (`voice-worker`, `gpu-stats`, `voice-live`, `ollama`):

```bash
uname -r
# Expected: 7.0.0-48-generic
sudo apt update
sudo apt install -y "linux-modules-nvidia-595-open-$(uname -r)"
sudo modprobe nvidia || sudo reboot
nvidia-smi
```

Confirm `nvidia-smi` reports the RTX 3060 with driver `595.x` and healthy memory/temperature readings, and verify the kernel module is loaded:

```bash
lsmod | grep nvidia
```

Verify Docker GPU passthrough in Step 3b using our own pinned `gpu-stats` image/endpoint (`GET http://gpu-stats:9400/stats`) rather than pulling an unpinned external CUDA image (`SEC-55`).

---

## Step 2 — Pull `develop`, Sync Dependencies & Deploy Stage 3 Host/Falco Rules

Pull the latest `develop` branch on `jarvis`, sync locked Python and web dependencies offline-safe (`--ignore-scripts` for npm per supply-chain policy), and install updated Stage 3 Falco/host rules:

```bash
git checkout develop
git pull --ff-only origin develop

uv sync --frozen --all-extras
(cd apps/web && npm ci --ignore-scripts)

# Create optional Stage 3 secret files with `umask 077` (mode 0600, SEC-10) only when enabling
# those profiles:
#   secrets/searxng_secret, secrets/changedetection_api_key, secrets/voice_live_token,
#   secrets/group_salt (see secrets.example/README.md)
sudo OWNER="$USER" SKIP_ALERTER=1 bash infra/host/install_host.sh
sudo OWNER="$USER" bash infra/host/check_host.sh
```

If enabling the `world` profile, render the locked SearXNG settings atomically before startup:

```bash
bash infra/searxng/render_settings.sh
```

---

## Step 3 — Build, Trivy-Scan, Smoke-Test Stage 3 Profiles & Run Full Verification

### 3a. Build & Trivy-scan all images (`0 CRITICAL / 0 HIGH`)

```bash
docker compose --profile web --profile voice --profile world --profile exams --profile monitoring --profile jarvis build
make security-images
```

Also scan the newly built Stage 3 repo images (`techradar-voice-worker`, `techradar-voice-live`, `techradar-gpu-stats`, `techradar-ollama-guard`) with Trivy (`--exit-code 1 --severity HIGH,CRITICAL --ignore-unfixed`).

### 3b. Smoke-test Stage 3 profile services

Bring up core + profile-gated services and confirm every healthcheck turns healthy with zero unexpected `0.0.0.0` listeners:

```bash
docker compose --profile web --profile voice --profile world --profile exams --profile monitoring --profile jarvis up -d
docker compose --profile web --profile voice --profile world --profile exams --profile monitoring --profile jarvis ps
ss -ltnH | grep -E '(0\.0\.0\.0|\[::\]|\*):' || echo "OK: no wildcard TCP host listeners"
```

Verify each Stage 3 profile service is reachable only on its intended internal network or loopback binding:
- `languagetool` (profile `voice`, internal `tools` network only, no wildcard CORS, no host port)
- `searxng` (profile `world`, `egress_internal` via Squid + `tools`, no host port)
- `changedetection` (profile `exams`, `egress_internal` via Squid + `tools`, no host port)
- `gpu-stats` (profile `monitoring`, internal `tools` network only, `GET http://gpu-stats:9400/stats`)
- `ollama-guard` (profile `jarvis`, bound strictly to `127.0.0.1:11435`; verify foreign `Host` returns `400`)
- `voice-worker` (profile `voice`, `HF_HUB_OFFLINE=1`, GPU reservation, internal networks only)
- `voice-live` (profile `jarvis`, sole `network_mode: host` exception, loopback `127.0.0.1:7860` + Tailscale; verify foreign `Host` returns `400`)

### 3c. Run verification suites & live Playwright + Axe E2E

```bash
make test-db
make test-egress
make security
make simulate-1
make simulate-2
make simulate-2c
```

Run live Playwright security + `@axe-core/playwright` accessibility checks against the running `api` and `web` containers (including checking `apps/web/e2e/security.spec.ts` `/api/ask` SSE framing against live `parseAskStream`):

```bash
cd apps/web
npx playwright test e2e/security.spec.ts e2e/voice-live.spec.ts
```

Confirm Tailscale Serve (`SEC-27`), foreign `Host` (`400`, `SEC-51`), CSRF (`403`, `SEC-29`), CSP nonces (`SEC-28`), OWASP ZAP baseline (0 high/medium), and zero critical/serious Axe violations.

---

## Step 4 — Pull Local Ollama Models (100% Local) & Run Live Evals

TechRadar Brain runs **100% locally on Ollama with zero cloud LLM fallback**. Pull only owner-approved tags listed in [`infra/models/approved.yaml`](../infra/models/approved.yaml) using the interactive owner gate:

```bash
# Preview approved tags first:
make pull-approved DRY=1

# Pull interactively (qwen3.5:4b, gemma4:e2b-it-qat, gemma4:12b-it-qat, bge-m3, etc.):
make pull-approved
```

Before running voice workloads, verify downloaded voice model directories contain no unsafe pickle weights (`.pt`, `.pth`, `.pkl`, `.ckpt`) or stray `.bin` files (`SEC-23`):

```bash
uv run --no-sync python scripts/check_model_files.py data/models/voice
```

Run live benchmarks and safety evaluations against the running local models:

```bash
# Model fit check (queries internal gpu-stats via GET /v1/models/gpu on api):
#   Trigger fit/bench tests via the /models screen or worker `bench_job` task (night queue).

# Prompt-injection guard evaluation:
make guard-eval

# Live RAG + book evaluation (confirm report mode is "live" and recall@5 >= 0.80):
make rag-eval

# Live LLM smoke check:
uv run --no-sync pytest -m live tests/llm/test_live_smoke.py

# Voice Coach unit/contract checks & red-team (live Whisper/wav2vec2/Kokoro evals run against
# downloaded models on TUF per gate-6):
uv run --no-sync pytest tests/voice/ tests/voice_live/
make redteam-live
```

Also run remaining live checks before signing gates:
- +90 revisions & 30-hour catch-up soak test (Phase 5)
- 24h audio/transcript retention purge check (Phases 6 & 12)
- Disallowed model pull refusal via `make pull-approved` & read-only MCP write refusal (Phase 10)
- Real book + lecture video drop check and owner 50-MCQ answer-key review (Phases 2c & 3)
- Mac-side `nmap -sU` LAN scan confirming no unexpected UDP ports (`voice-live` UDP only on `tailscale0`, Phase 9)

---

## Step 5 — Final Stage (Last per Owner Order): Telegram, Heartbeat, Gates & `main` Promotion

Wire Telegram strictly **last**, after local hardware, containers, evals, and security suites pass:

1. **Create Telegram & alerter secrets** using `umask 077` (mode `0600`, owned `1000:1000`, `SEC-10`):
   - `secrets/telegram_bot_token` (referenced as `telegram_token` in owner checklist — see [`secrets.example/README.md`](../secrets.example/README.md))
   - `secrets/alerter_bot_token` (standalone security alerter bot)
   - Set `TR_TELEGRAM_OWNER_CHAT_ID` in `.env` (strictly owner-only, `SEC-26`)
2. **Start `bot` and enable the security alerter + heartbeat timer:**
   ```bash
   docker compose up -d bot
   sudo OWNER="$USER" bash infra/host/install_host.sh
   sudo systemctl enable --now techradar-heartbeat.timer
   sudo systemctl status techradar-heartbeat.timer
   ```
   Confirm the next heartbeat arrives in Telegram, test Ready/quarantine notices and two-step release, and confirm non-owner messages receive zero response.
3. **Run final chained gate verification & sign [`docs/security/gates.md`](security/gates.md):**
   ```bash
   make gate-12
   ```
   Record date, commit SHA, `nmap` results, heartbeat receipt, and live eval evidence in **each** gate row (`gate-1` through `gate-12`), plus the owner's residual-risk review of all 68 security controls.
4. **Promote `develop` → `main` via PR:**
   Open a gate-verified pull request from `develop` to `main` only after all 14 gate rows in `docs/security/gates.md` are signed. Never push directly to `main`.
