# TechRadar Brain: Progress Tracker

**Updated:** 2026-12-25 · **Integration branch:** `develop` (base `abadbcf`, Stage 3 PRs #15–#21 complete) · **`main`:** protected, awaiting Gate 1→12 sign-off · **Go-Live Playbook:** [`docs/TUF_GO_LIVE.md`](docs/TUF_GO_LIVE.md)

---

## 1. Overall Status Snapshot

| Dimension | Current State |
|---|---|
| **Stage 3 Status** | **100% code & security hardening complete** across PRs #15–#21 (deps, hardened profile containers & Falco rules, allowlisted fetchers/`gpu-stats`/read-only FastMCP, real voice engines/`voice-live`/`ollama-guard`, handwritten notes + safe SymPy/FSRS-6 optimizer/`changedetection` watcher/approval wiring, Playwright + Axe E2E/300 MB streaming uploads/`/voice/live`/offline wake word, validated FSRS-6 `fsrs_params` wiring). |
| **Remaining** | **Stage 4 only:** live TUF hardware (`linux-modules-nvidia-595-open`), local Ollama model pulls & evals, live Stage 3 profile smoke tests & Playwright/ZAP/Axe E2E, Telegram bot & heartbeat (last per owner order), and Gate 1→12 sign-off. See [`docs/TUF_GO_LIVE.md`](docs/TUF_GO_LIVE.md). |
| **Branches** | `develop` (PRs #2–#17 merged; PRs #16 & #18–#21 audited/finishing integration); `main` awaits Gate 1→12 sign-off |
| **Migrations** | `0001` through `0017_add_tr_bot_role` (single linear Alembic head; applied cleanly on `jarvis`) |
| **Import Linter** | **9 / 9** architectural & security isolation contracts KEPT |
| **Unit & Security Suites** | Full Python unit/security/hostsec suites + Next.js Vitest suite passing locally; **503 / 503** DB tests verified on `jarvis` (`adfabeb`, pre-Stage 4 re-run) |
| **Hardened Images** | **9 / 9** core repo images Trivy **0 HIGH / 0 CRITICAL** on `jarvis`; 4 new Stage 3 images (`voice-worker`, `voice-live`, `gpu-stats`, `ollama-guard`) + pinned third-party digests ready for TUF build & Trivy scan |
| **Dependency & Static Security** | `exclude-newer = "2026-12-23T00:00:00Z"`, `infra/squid/allowlist.txt` locked unchanged, `make security` + OSV (Python + npm) green at PR #15 |
| **Security Gates (`docs/security/gates.md`)** | All 14 chained gates (`gate-1`..`gate-12`) wired in `Makefile` and locked in tests; **0 / 14 signed** (every gate remains `NOT PASSED` until Stage 4 live, internet, and owner checks finish) |

---

## 2. Phase-by-Phase Matrix

| Phase | Code / Unit | Wired | Hardened Containers | Live TUF (`jarvis`) Status | Stage 4 Remaining ([`docs/TUF_GO_LIVE.md`](docs/TUF_GO_LIVE.md)) |
|---|---|---|---|---|---|
| **1 Foundation** | Done | Done | `postgres` (pgaudit 18.1), `squid` (no pinger), Falco, `backup.sh` (`0600`) | `test-db` 503/503, `restore_test.sh` 95 tables, `test-egress` 8/8, `simulate-1` 7/7, Mac `nmap` clean | Deploy updated Stage 3 Falco rules, Telegram heartbeat (last), text-mode boot decision, Gate 1 sign-off |
| **2 Ingest** | Done | Done | `fetcher`, `parser` (`--network none`), non-root `clamav` | `simulate-2` **3/3 PASS**, `test-db` PASS, `test-egress` 8/8 | Live `guard-eval` & promptfoo on local Ollama models |
| **2b RAG & Ask** | Done | Done | `worker`, `api`, `bot` | `test-db` PASS | Poisoned-note live check, `make rag-eval` (`mode: live`, recall@5 ≥ 0.80) |
| **2c Library** | Done (11/11) | Done (incl. 300 MB streaming uploads, `tr_bot`) | `parser`, `worker`, `bot`, `api`, `web` | `simulate-2c` 47/47 PASS (`<120s`), `0017` + 3/3 `tr_bot` DB tests PASS | Real book/video check, starter-pack URLs, Telegram Ready/quarantine checks |
| **3 Briefing & Practice** | Done | Done (incl. `changedetection` watcher/setup, validated 21-float FSRS-6 `fsrs_params`) | `worker`, `bot`, `changedetection` (profile `exams`) | `test-db` PASS | Live `changedetection` smoke test, owner 50-MCQ check, live retention run |
| **4 Web App v1** | Done | Done (17 routers, Next.js 16.5.3 BFF, 14 screens, 300 MB stream upload, Playwright + Axe suite) | `api`, `web` (`edge` network, dynamic CSP nonce) | `api` & `web` 0 HIGH/0 CRIT, `test-db` PASS | Live Playwright (`e2e/security.spec.ts`), OWASP ZAP baseline, Axe audit, Tailscale Serve check |
| **5 Planner & Ops** | Done | Done (`plan_for_today`, `after_briefing`, check-ins, `backup.sh` `0600`) | `worker`, `api`, `web` | `test-db` PASS, `restore_test.sh` 95 tables | Live +90 revisions & 30h catch-up soak test |
| **6 Voice & English** | Done | Done (real `FasterWhisper`, `Wav2Vec2`, `Kokoro`, `LanguageToolClient`, safe offline fallbacks) | `voice-worker`, `languagetool` (profile `voice`, internal `tools` net) | Code & unit/security complete | NVIDIA driver fix, `check_model_files.py`, live voice evals, 24h audio purge |
| **7 World** | Done | Done (Wikipedia/World Bank fail-closed fetchers, `SearxngClient`, fact-checker) | `searxng` (profile `world`, Squid egress + `tools`) | Code & unit/security complete | Render `searxng` settings, smoke-test via Squid, owner domain approvals |
| **8 Exams** | Done | Done (past papers, cutoffs, `O_NOFOLLOW` CSV intake, fail-closed answer-key capture, mock jobs) | `worker`, `parser`, `api`, `web` | Contract 8 KEPT, `test-db` PASS | Official exam host approvals, sandbox screenshot/PDF parse runtime test |
| **9 Live Voice & Group** | Done | Done (study groups, `voice-live` server, handwritten notes + safe SymPy verifier, `/voice/live` UI) | `voice-live`, `ollama-guard` (profile `jarvis`, SEC-51 Host guards) | Code & unit/security complete | Live `voice-live`/`ollama-guard` smoke test, foreign-Host probes, `nmap -sU` LAN |
| **10 Models & Extras** | Done | Done (registry, fit, `gpu-stats`, `bench_job`, `make pull-approved`, read-only `FastMCP`, digest/trends) | `gpu-stats` (profile `monitoring`, internal `tools`), `worker`, `api` | Code & unit/security complete | Pull approved local Ollama tags (`make pull-approved`), live `gpu-stats` & MCP write-refusal checks |
| **11 Feedback** | Done | Done (vault snapshots `O_NOFOLLOW`, `fsrs_optimize_job`, validated `fsrs_params`, `foundation_page`/`comparison_card` approvals) | `worker`, `bot`, `api`, `web` | Code & unit/security complete | Live regression-case block & non-owner/injection feedback checks |
| **12 Jarvis** | Done | Done (`SEC-50` `jarvis_turns`, `SEC-56` tickets, Contract 9, offline `onnxruntime-web` wake word, global orb) | `api-voice`, `jarvis`, `voice-live`, `ollama-guard` + Falco rules | Code & unit/security complete | Live voice red-team, 24h transcript purge, 68-control owner sign-off |

---

## 3. PR Ledger (`develop`)

| PR | Commit / Branch | Summary |
|---|---|---|
| **PR #2** | `e8b7310` | Upgraded `filelock` 4.3.3, `lxml-html-clean` 0.4.7, `litellm` 1.112.2 (`0` OSV CVEs). |
| **PR #3** | `77f2c86` | `security/stage1-hardening`: closed `SEC-56` voice ticket TTL/resurrection, `SEC-26` silent callback owner auth, Falco scoping, fail-closed simulations. |
| **PR #4** | `c11ef06` | `security/stage1-tuf-fixes`: `0016_reconcile_wave3_schema` (`SEC-50`), Falco fd scoping, Squid `pinger_enable off`, `0600` `backup.sh`, `pgaudit` 18.1. |
| **PR #5** | `5fe9a24` | `gates/chain-3-to-12`: chained `gate-3`..`gate-12` + `gate-N-mac` targets in `Makefile`, locked all 14 gate definitions in tests. |
| **PR #6** | `57d1509` | `security/bump-orjson-to-meteorjson`: bumped `exclude-newer` to `2026-12-18`, replaced `orjson` with `meteorjson`. |
| **PR #7** | `699c224` | `feat/stage2-backend-api-feedback`: Phase 4–12 write/upload/ticket routes, `library-uploads` scan (`SEC-57`), `O_NOFOLLOW` snapshots, liked style examples. |
| **PR #8** | `8f798fc` | `security/stage2-containers-falco`: hardened `api`, `web`, `api-voice`, `jarvis`, non-root `clamav` (zero `root_start` exceptions), standalone Next.js Dockerfile. |
| **PR #9** | `04f7b67` | `feat/stage2-web-app`: hardened Next.js 16.5.3 BFF web app, Tailscale/CSP nonce proxy, `SEC-28` inert Markdown/KaTeX, 14 real screens. |
| **PR #10** | `10b3dc2` | `security/stage2-5-bot-role-ocr-clamav`: `clamd` socket fix, `tr_bot` role (`0017_add_tr_bot_role`, `SEC-50`), approved parser deps (`onnxruntime`, `python-magic`, `yara-x`). |
| **PR #11** | `68cf44f` | `fix/compose-owner-chat-id-and-images`: passed `TR_TELEGRAM_OWNER_CHAT_ID` and expanded Trivy scan to all 9 core images. |
| **PR #12** | `a63b108` | Fixed `phase2.sh` `queue_job` stdin `-c` bug, `0017` `pg_depend` sequence enumeration, added `PROGRESS.md`. |
| **PR #13** | `adfabeb` | Rolled back `test_roles.py` write test transaction (`make test-db` **503/503 PASS**), recorded live `simulate-2` **3/3 PASS**. |
| **PR #14** | `61dc056` | `docs/stage2-5-verification-ledger`: synced `PROGRESS.md` and `gates.md` ledger with `develop` @ `adfabeb`. |
| **PR #15** | `1920ccd` | `security/stage3-deps-and-dec23-osv`: SEC-52 approved & locked Stage 3 Python/npm deps (`faster-whisper`, `kokoro-onnx`, `pipecat-ai`, `fsrs==6.3.4`, `sympy`, `wordfreq`, `spacy`, `fastmcp`, `nvidia-ml-py`, `playwright`, `@axe-core/playwright`, `onnxruntime-web`), patched Dec-23 OSV (`exclude-newer = "2026-12-23T00:00:00Z"`). |
| **PR #16** | `security/stage3-containers-falco` (approved) | 7 profile-gated hardened services (`voice-worker`, `languagetool`, `searxng`, `changedetection`, `gpu-stats`, `ollama-guard`, `voice-live`), `tools`/`edge_llm` networks, Dockerfiles, Falco rules, `shellcheck`/`TR_*_HOST` follow-up. |
| **PR #17** | `abadbcf` (merged) | `feat(engines,data)`: fail-closed Wikipedia/World Bank/answer-key/digest fetchers, internal `SearxngClient`, `O_NOFOLLOW` CSV scan, `gpu-stats` service + `/v1/models/gpu`, read-only `FastMCP` server. |
| **PR #18** | `feat/stage3-voice-live-and-engines` (approved) | Real `FasterWhisper`/`Wav2Vec2`/`Kokoro` engines (`SEC-23`), internal `LanguageToolClient`, `VoiceLiveServer` (`SEC-51`/`56`/`68`), `ollama-guard` reverse proxy. |
| **PR #19** | `feat/stage3-smart-study-sympy-fsrs` (approved) | Handwritten notes + bounded AST/spawn SymPy verifier, `fsrs==6.3.4` optimizer & `fsrs_optimize_job`, `changedetection` exam watcher/setup, `foundation_page`/`comparison_card` approval wiring. |
| **PR #20** | `feat/stage3-web-e2e-live-wakeword` (approved) | `check_skills.py` `node_modules` exclusion, 300 MB streaming uploads (`SEC-57`), `/voice/live` UI, offline `onnxruntime-web` wake word & orb, Playwright + `@axe-core/playwright` security suite. |
| **PR #21** | `swarm-stage3-polish` (this PR) | Wire validated 21-float FSRS-6 `fsrs_params` in `flashcards.py` with unit tests, add [`docs/TUF_GO_LIVE.md`](docs/TUF_GO_LIVE.md), update `PROGRESS.md` and `TODO.md`. |

---

## 4. Live TUF (`jarvis`) Baseline Verification Ledger (Pre-Stage 4)

- **Core 9 hardened images:** Trivy **0 HIGH / 0 CRITICAL**.
- **Static & supply-chain security:** `make security` + OSV (Python + npm) — **0 CVEs** (`infra/squid/allowlist.txt` unchanged).
- **Network & listener posture:** `0` `0.0.0.0` host/Docker listeners; Mac `nmap` clean (LAN `0/65535` open, tailnet `22/tcp` + `47553/tcp` only); `make test-egress` **8 / 8 PASS**.
- **Simulations:** `make simulate-1` **7 / 7 active PASS**; `make simulate-2` **3 / 3 PASS**; `make simulate-2c` **47 / 47 PASS** (300-page PDF parts 56.7s–66s, `<120s`).
- **Database & restore:** `restore_test.sh` **RESTORE OK (95 tables)**; `0017_add_tr_bot_role` applied; **3 / 3** `tr_bot` DB privilege tests PASS; `make test-db` **503 / 503 PASS** (`adfabeb`).

---

## 5. Remaining — Stage 4 Live TUF Go-Live Only

Follow [`docs/TUF_GO_LIVE.md`](docs/TUF_GO_LIVE.md) step by step:

1. **Hardware fix:** install `linux-modules-nvidia-595-open-$(uname -r)` for kernel `7.0.0-48-generic` and verify `nvidia-smi`.
2. **Sync & host hardening:** pull `develop`, run `uv sync --frozen --all-extras` + `npm ci --ignore-scripts`, deploy Stage 3 Falco/host rules (`install_host.sh` + `check_host.sh`).
3. **Images, profiles & live suites:** build & Trivy-scan all images (`0 CRITICAL / 0 HIGH`), smoke-test all 7 Stage 3 profile services, run `make test-db`, `make test-egress`, `make security`, `make simulate-1/2/2c`, and live Playwright + Axe E2E (plus ZAP baseline & Tailscale Serve check).
4. **100% local Ollama & live evals:** pull approved tags via `make pull-approved`, verify voice weights via `scripts/check_model_files.py`, run `bench_job`, `make guard-eval`, `make rag-eval` (`mode: live`), voice evals, `make redteam-live`, soak & retention checks, and owner real-material/50-MCQ checks.
5. **Final Stage (last per owner order):** wire Telegram secrets (`telegram_token` / `secrets/telegram_bot_token`, `TR_TELEGRAM_OWNER_CHAT_ID`) & `techradar-heartbeat.timer`, sign `docs/security/gates.md` (`gate-1`→`gate-12`, all currently `NOT PASSED`), and promote `develop` → `main` via PR.
