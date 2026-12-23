# TechRadar Brain: Progress Tracker

**Updated:** 2026-12-23 · **Integration branch:** `develop` @ `adfabeb` · **`main`:** protected, awaiting Gate 1 sign-off

---

## 1. Overall Status Snapshot

| Dimension | Current State |
|---|---|
| **Branches** | `develop` @ `adfabeb` (PRs #2–#13 merged); `main` awaits Gate 1 sign-off |
| **Migrations** | `0001` through `0017_add_tr_bot_role` (single linear Alembic head; applied cleanly on `jarvis`) |
| **Import Linter** | **9 / 9** architectural & security isolation contracts KEPT |
| **Unit & Security Suites** | **3,197+** unit tests + full `tests/security/` suite passing locally; **503 / 503** DB tests passing on `jarvis` including all 3 live `tr_bot` tests (PR #13 merged @ `adfabeb`) |
| **Hardened Images** | **9 / 9** repo-built images (`postgres`, `bot`, `migrate`, `fetcher`, `worker`, `worker-bulk`, `parser`, `api`, `web`) scanned with Trivy — **0 HIGH / 0 CRITICAL** |
| **Dependency & Static Security** | `make security` (Semgrep, Gitleaks, Hadolint, Compose policy, dep/MCP/skill gates) + OSV Scanner (Python + npm) — **0 CVEs** |
| **Security Gates (`docs/security/gates.md`)** | All 14 chained gates (`gate-1`..`gate-12`) wired in `Makefile` and locked in tests; **0 / 14 signed** (every gate remains `NOT PASSED` until live, internet, and owner checks finish) |

---

## 2. Phase-by-Phase Matrix

| Phase | Code / Unit | Wired | Hardened Containers | Live TUF (`jarvis`) Checks | What Remains |
|---|---|---|---|---|---|
| **1 Foundation** | Done | Done | `postgres` (pgaudit 18.1), `squid` (no pinger), Falco, `backup.sh` (`0600`) | `test-db` 500/500, `restore_test.sh` 95 tables OK, `test-egress` 8/8, `simulate-1` 7/7 active PASS, `0` `0.0.0.0` listeners | Mac `nmap` (LAN + tailnet), Telegram heartbeat, text-mode boot decision, Gate 1 sign-off |
| **2 Ingest** | Done | Done | `fetcher`, `parser` (`--network none`, `onnxruntime`, `python-magic`, `yara-x`), non-root `clamav` + `ClamdScanner` | `simulate-2` **3/3 PASS** (`pdf_with_js` quarantined, `renamed_exe` rejected, `clamav` down fail-closed), `test-db` PASS, `test-egress` 8/8 PASS, `clamav` + `parser` 0 HIGH/0 CRIT | Internet stage (`guard-eval`, real feeds/models, promptfoo) |
| **2b RAG & Ask** | Done | Done | `worker`, `api`, `bot` | `test-db` PASS | Poisoned-note live check on TUF, `make rag-eval` in `live` mode with real models |
| **2c Library** | Done (11/11) | Done (incl. web upload `library-uploads`, `tr_bot` role) | `parser`, `worker`, `bot` (`tr_bot`), `api` | `simulate-2c` 47/47 PASS (300-page PDF parts 56.7s–66s `<120s`), `0017_add_tr_bot_role` applied & 3/3 `tr_bot` live DB tests PASS | Real book/video check, starter-pack URLs, internet stage Ready/quarantine Telegram checks |
| **3 Briefing & Practice** | Done | Done (`briefing_job` -> planner, Telegram intake) | `worker`, `bot` (`tr_bot`) | `test-db` PASS | Owner 50-MCQ check, `changedetection` image & exam host approvals, live retention run |
| **4 Web App v1** | Done | Done (17 API routers, write/upload/ticket routes, Next.js 16.5.3 BFF, 14 real screens, inert Markdown/KaTeX, dynamic CSP nonce) | `api` (`127.0.0.1`), `web` (standalone non-root Next.js), `edge` network | `test-db` PASS, `api` & `web` 0 HIGH/0 CRIT, OSV npm 0 CVEs | Live Playwright security suite, OWASP ZAP baseline, axe accessibility on live containers, Tailscale Serve check |
| **5 Planner & Ops** | Done | Done (`plan_for_today`, `after_briefing`, check-ins, sessions, `backup.sh` `0600`) | `worker`, `api`, `web` | `test-db` PASS, `restore_test.sh` 95 tables OK | Live +90 revisions & 30h catch-up soak test, Mac `nmap` LAN check |
| **6 Voice & English** | Done | Done (voice intake, English practice, analysis jobs behind Protocols) | `worker`, `bot`, `api`, `web` | `test-db` PASS | Owner SEC-52 approvals for `faster-whisper`, Kokoro, `wav2vec2`, LanguageTool, `voice-worker` image; live voice evals & 24h retention check |
| **7 World** | Done | Done (incl. Task 8 fact-checker with approval) | `worker`, `api`, `web` | `test-db` PASS | Owner approvals for Wikipedia/World Bank domains & SearXNG image; live SearXNG egress via Squid |
| **8 Exams** | Done | Done (past papers, cutoffs, mock drop-folder + `mock_jobs`, answer-key matching) | `worker`, `parser`, `api`, `web` | `test-db` PASS, Contract 8 KEPT | Owner approval of official exam hosts; sandbox runtime test for exam screenshot/PDF parsing |
| **9 Live Voice & Group** | Done (study groups, analysis, briefs, Know yourself) | Wired (except `voice-live` runtime & handwritten notes) | `worker`, `bot`, `api`, `web` | `test-db` PASS | Owner approvals for Pipecat & `sympy`, `nmap -sU` LAN, `voice-live` runtime & handwritten notes, foreign-Host 403 probes |
| **10 Models & Extras** | Done | Done (registry, fit, bench, ticketed switch/rollback, regression gates, `make pull-approved`, live router reload, digest, trends) | `worker`, `api`, `web` | `test-db` PASS | Owner approvals for `fastmcp`, `gpu-stats` image, registry domains; live disallowed-pull & MCP write-refusal checks |
| **11 Feedback** | Done | Done (vault edit snapshots `O_NOFOLLOW` + scan job, liked style examples, weights, patterns, regression gates) | `worker`, `bot`, `api`, `web` | `test-db` PASS | Owner approval for `fsrs` optimizer; live regression-case block & non-owner/injection feedback checks |
| **12 Jarvis** | Done | Done (`SEC-50` `jarvis_turns` revoke, `SEC-56` ticket TTL fix, router Contract 9, `jarvis` queue/routes, 24h memory) | `api-voice`, `jarvis` hardened containers + Falco rules | `test-db` PASS, Contract 9 KEPT | Owner approvals for `onnxruntime-web` (Mac wake word) & Pipecat (`voice-live` GPU lease/barge-in), live voice red-team, 68-control sign-off |

---

## 3. Merged PR Ledger (`develop`)

| PR | Merge Commit | Summary |
|---|---|---|
| **PR #2** | `e8b7310` | Upgraded `filelock` 4.3.3, `lxml-html-clean` 0.4.7, `litellm` 1.112.2 (`0` OSV CVEs). |
| **PR #3** | `77f2c86` | `security/stage1-hardening`: closed `SEC-56` voice ticket TTL/resurrection, `SEC-26` silent callback owner auth & fail-closed outbox, Falco IP-socket scoping & `clamdscan`/`root_start` alignment, fail-closed `phase1.sh`/`phase2.sh`, lazy `telegram` import. |
| **PR #4** | `c11ef06` | `security/stage1-tuf-fixes`: idempotent `0016_reconcile_wave3_schema` (`SEC-50` `jarvis_turns` revoke), Falco file/dir fd scoping, Squid `pinger_enable off`, `0600` atomic `backup.sh` + `backup.json`, Debian 12/13 apt security pins & `pgaudit` 18.1. |
| **PR #5** | `5fe9a24` | `gates/chain-3-to-12`: chained `gate-3`..`gate-12` + `gate-N-mac` targets in `Makefile`, locked all 14 gate definitions in `tests/security/`, refreshed `gates.md` & `TODO.md`. |
| **PR #6** | `57d1509` | `security/bump-orjson-to-meteorjson`: bumped `exclude-newer` to `2026-12-18` to replace vulnerable `orjson` with `meteorjson` (`0` OSV CVEs). |
| **PR #7** | `699c224` | `feat/stage2-backend-api-feedback`: Phase 4–12 write/upload/ticket API routes, `library-uploads` worker scan (`SEC-57`), `O_NOFOLLOW` vault edit snapshots + scan job, link-free liked style examples, `/skill` deferred to worker `io` job, standalone `--extra api` imports. |
| **PR #8** | `8f798fc` | `security/stage2-containers-falco`: hardened `api`, `web`, `api-voice`, and `jarvis` services with Falco rules, non-root `clamav` / `clamav-update` (zero `root_start` exceptions), standalone multi-stage Next.js Dockerfile, Dec-19 Debian 12/13 apt pins. |
| **PR #9** | `04f7b67` | `feat/stage2-web-app`: hardened Next.js 16.5.3 BFF web app with Tailscale/CSP proxy & dynamic nonce, `SEC-28` inert Markdown/KaTeX renderer, server-only `/api/*` handlers, 14 real API-driven screens, web security test suite. |
| **PR #10** | `10b3dc2` | `security/stage2-5-bot-role-ocr-clamav`: separate Unix socket connections for `clamd` `zVERSION`/`zINSTREAM`, least-privilege `tr_bot` Postgres role (`0017_add_tr_bot_role`, `SEC-50`), approved parser deps (`onnxruntime`, `python-magic`, `yara-x`), worker snapshot mount, web Dockerfile lint, isolated Trivy `TMPDIR`. |
| **PR #11** | `68cf44f` | `fix/compose-owner-chat-id-and-images`: passed `TR_TELEGRAM_OWNER_CHAT_ID` to non-Telegram services and expanded Trivy image scan script to cover all 9 repo images. |
| **PR #12** | `a63b108` | Fixed `phase2.sh` `queue_job` stdin heredoc shadowing bug (`python3 -c` + fail-closed empty-payload guard), fixed `0017_add_tr_bot_role` sequence enumeration via `pg_depend` for natural-PK tables, added `PROGRESS.md` & refreshed `TODO.md` / `gates.md` notes. |
| **PR #13** | `adfabeb` | Roll back `test_bot_can_write_allowed_tables_and_defer_procrastinate_job` transaction in `tests/db/test_roles.py` so `make test-db` hits 503/503 cleanly; update `PROGRESS.md` with live `simulate-2` & `0017` PASS. |

---

## 4. Live TUF (`jarvis`) Security Verification Ledger

- **All 9 hardened repo-built container images (`postgres`, `bot`, `migrate`, `fetcher`, `worker`, `worker-bulk`, `parser`, `api`, `web`):** Trivy scan **0 HIGH / 0 CRITICAL**.
- **Static & supply-chain security (`make security`):** Semgrep, Gitleaks, Hadolint, Compose policy, approved deps/MCP/skills, plus OSV Scanner (Python + npm) — **0 CVEs**.
- **Network & listener posture:** `0` `0.0.0.0` host/Docker listeners; `make test-egress` **8 / 8 PASS**.
- **Phase 1 attack simulation (`make simulate-1`):** **7 / 7 active PASS**.
- **Phase 2 intake simulation (`make simulate-2`):** **3 / 3 PASS** (`pdf_with_js.pdf` quarantined, `renamed_exe.pdf` rejected, `clamav` down fail-closed held).
- **Phase 2c sandboxed library simulation (`make simulate-2c`):** **47 / 47 PASS** (300-page PDF parts parsed in 56.7s–66s, `<120s`, `--network none`, read-only root, zero escape).
- **Antivirus & intake:** Non-root `clamav` + `clamav-update` running without `root_start` exceptions; `ClamdScanner` `zVERSION`/`zINSTREAM` protocol fix verified (clean + EICAR).
- **Database & backup restore:** `restore_test.sh` **RESTORE OK (95 tables match)**; `0017_add_tr_bot_role` applied cleanly; all 3 live `tr_bot` DB privilege tests PASS; `make test-db` **503 / 503 PASS** (`adfabeb`).

---

## 5. Remaining to 100% Complete

### A. Immediate (Next TUF + Mac Pass)
- [x] Merge **PR #12** (`a63b108`) into `develop` and pull on `jarvis`.
- [x] Owner on `jarvis` granted `CONNECT ON DATABASE techradar`, `USAGE ON SCHEMA techradar`, and `search_path = techradar` to `tr_bot`.
- [x] Applied `0017_add_tr_bot_role` on `jarvis` and verified all 3 live `tr_bot` privilege tests PASS.
- [x] Verified `make simulate-2` **3 / 3 PASS** on `jarvis`.
- [x] Merge **PR #13** (`adfabeb`, `test_roles.py` rollback), pull on `jarvis`, and confirm `make test-db` **503 / 503 PASS**.
- [x] Run Mac-side `nmap` scans (LAN + tailnet) against `jarvis` and record results in `docs/security/gates.md` (2026-12-19: LAN `0/65535` open, tailnet `22/tcp` ssh + `47553/tcp` tailscaled peerapi only).

### B. Stage 3 — External Engines & Services (SEC-52 Owner Approvals Required)

**Stage 3 Locked Decisions (2026-12-23):**
- Strict zero new domains in `infra/squid/allowlist.txt` until Internet Stage (all fetchers built offline-ready & fail-closed).
- All 6 optional services profile-gated (`voice-worker`, `languagetool`, `searxng`, `changedetection`, `gpu-stats`, `voice-live` + `ollama-guard`); strictly 100% local Ollama (no cloud fallback, no Langfuse).
- `exclude-newer = "2026-12-18T00:00:00Z"` unchanged, zero C compilers in runtime images (clean Python 3.14 wheels or Protocol fallback).
- Topic-flexible / exam-agnostic (not locked to a single GATE paper); Telegram integration intentionally last.
- [ ] **Phase 3:** `changedetection` container image & official exam host allowlist entries.
- [ ] **Phase 6:** `faster-whisper`, Kokoro TTS, `wav2vec2`, LanguageTool, and `voice-worker` image.
- [ ] **Phase 7:** SearXNG container image; Wikipedia and World Bank allowlist domains.
- [ ] **Phase 8:** Official exam host allowlist domains for answer-key fetching.
- [ ] **Phase 9:** Pipecat (`voice-live` runtime), `sympy`, handwritten notes OCR/pipeline.
- [ ] **Phase 10:** `fastmcp` (read-only vault MCP), `gpu-stats` image, model registry domains.
- [ ] **Phase 11:** `fsrs` optimizer dependency.
- [ ] **Phase 12:** `onnxruntime-web` (Mac wake word) & `voice-live` GPU lease/barge-in wiring.

### C. Stage 4 — Internet Stage, Live Evals & Gate 1→12 Sign-Off → `main`
- [ ] Enable Telegram stage: owner heartbeat, Ready/quarantine notices, two-step release, real book & lecture video drop check.
- [ ] Run live model evaluations: `make guard-eval`, `make rag-eval` (`mode: live`, recall@5 ≥ 0.80), promptfoo red-team, voice evals, voice red-team.
- [ ] Run live web security suite: Playwright security tests, OWASP ZAP baseline, axe accessibility, Tailscale Serve & foreign-Host 403 probes.
- [ ] Run reliability soak tests: +90 revisions & 30-hour catch-up, 24h audio/transcript purge, starter-pack downloads through Squid, owner 50-MCQ check.
- [ ] Sign gates `gate-1` through `gate-12` in `docs/security/gates.md` (with commit SHA, date, and evidence) and open gate-verified PRs from `develop` → `main`.
