# TechRadar Brain: Progress Tracker

**Updated:** 2026-12-29 · **Integration branch:** `develop` (`bc7dcc4`, PRs #2–#31 merged) · **Live Server:** `https://jarvis.tail3f5210.ts.net` (tailnet-only, RTX 3060) · **Go-Live Playbook:** [`docs/TUF_GO_LIVE.md`](docs/TUF_GO_LIVE.md)

---

## 1. Overall Status Snapshot

| Dimension | Current State |
|---|---|
| **Live Deployment (Stage 4)** | **LIVE on `jarvis` (RTX 3060, Ubuntu `7.0.0-48-generic`)**: **21 / 21** hardened containers running `(healthy)`, Tailscale Serve HTTPS live at `https://jarvis.tail3f5210.ts.net` (**16 / 16** routes `HTTP/2 200`), 100% local Ollama GPU inference (`100% GPU` VRAM offload), live Telegram bot (`@siddu_techradar_bot`), live Security Alerter (`@siddu_tr_alerter_bot`) + daily Heartbeat timer (`06:25 IST`). |
| **Hardened Images** | **15 / 15** repo images freshly built & Trivy-scanned on `jarvis`: **0 HIGH / 0 CRITICAL** CVEs (`make security-images-all`). |
| **Live Security Suites** | `make security` PASS, `make test-db` **503 / 503**, `make test-egress` **8 / 8**, `make simulate-1` **7 / 7 critical** (incl. RTX 3060 GPU watchdog), `make simulate-2` **3 / 3** (plus live stale-DB fail-closed verified), `make simulate-2c` **47 / 47** (`55–57s < 120s`), **10 / 10** Playwright + Axe E2E (**0** critical/serious violations live on `https://jarvis.tail3f5210.ts.net`), Mac `nmap` clean (**0/1000 LAN open**, Tailnet `22`, `443`, `47553` only). |
| **100% Local Ollama & Evals** | Pulled & SHA-256 verified on `jarvis`: `qwen3.5:4b` (**100% GPU**, 3.2 GB VRAM), `gemma4:e2b-it-qat` (**100% GPU**, 1.7 GB VRAM), `bge-m3` (1.2 GB). `make guard-eval`: **83.9% detection / 0.0% false alarms**. **`make redteam-live` (Promptfoo vs live `qwen3.5:4b`): `12 / 12 (100%) PASSED` in 60s**. Live `evals` (`mode=live`): **0 invalid citations / 100.0% out-of-scope rejection**. |
| **Remaining Before `main` Promotion** | Owner sign-off on host baseline waivers (LUKS skipped for dual-boot, `graphical.target`) + optional owner checks (first real PDF book/video drop for live RAG recall@5, 50-MCQ review, optional `gemma4:12b-it-qat` night pull), then final PR `develop` → `main`. |

---

## 2. Live Stage 4 Fixes Merged (PRs #22–#31)

| PR | Commit | Summary |
|---|---|---|
| **PR #22** | `e2f8dcd` | Wired `load_fsrs_params(session)` in practice routes, added npm OSV + `check_deps.py` to CI/Makefile, added `make security-images-all` (15 images). |
| **PR #23** | `4312cc7` | Fixed Falco 0.45.2 `fd.rnet` CIDR rule syntax (replacing invalid `fd.rip startswith`) + regression check. |
| **PR #24** | `4e970e0` | Bypassed Squid for `searxng`/`changedetection` localhost healthchecks (`NO_PROXY=127.0.0.1,localhost` + `ProxyHandler({})`) while keeping external traffic 100% Squid-only. |
| **PR #25** | `ad87fae` | Fixed WCAG AA Axe contrast (`text-zinc-400`, `bg-emerald-500 text-zinc-950`), `MuteSwitch` WCAG 2.5.3 label, and Playwright E2E locators (**10 / 10 PASS**). |
| **PR #26** | `b1bbd0f` | Enabled NVIDIA RTX 3060 GPU passthrough + `restart: unless-stopped` on `ollama`, pointed `test_live_smoke.py` at `ollama-guard` (`127.0.0.1:11435`). |
| **PR #27** | `05c153b` | Wired live `LiteLLMCompleter`/`LiteLLMEmbedder` + lazy `tests.fakes` import in `evals/rag/run.py` and fixed `redteam` `promptfoo` CLI command. |
| **PR #28–#30** | `381dbfc` | Wired production `READER_SYSTEM` prompt, `think: false`, stdlib `ReaderOutput` validator, and finite Promptfoo `score` — **`make redteam-live` 12 / 12 (100%) PASS**. |
| **PR #31** | `bc7dcc4` | Closed live `SEC-10` log-redaction gap for non-string `httpx.URL` args, silenced `httpx` INFO logs, excluded `tr_runtime_setup` from Falco `TR new root process` healthcheck init, and added `freshclam --version` healthcheck on `clamav-update` (**21 / 21 healthy**). |

---

## 3. Security & Container Matrix (`jarvis`, `bc7dcc4`)

- **21 / 21 containers `(healthy)`:** `api`, `api-voice`, `bot`, `changedetection`, `clamav`, `clamav-update`, `fetcher`, `gpu-stats`, `jarvis`, `languagetool`, `ollama`, `ollama-guard`, `parser`, `postgres`, `searxng`, `squid`, `voice-live`, `voice-worker`, `web`, `worker`, `worker-bulk`.
- **Listeners (`ss -ltnH`):** Zero `0.0.0.0` / `*:` listeners (`127.0.0.1:3000`, `127.0.0.1:11435`, `127.0.0.1:7860`, and `tailscale0:443` only).
- **Direct internet isolation:** `voice-worker`, `api`, `worker`, `jarvis`, `gpu-stats`, `searxng`, `changedetection` all verified `Network is unreachable` on direct `1.1.1.1:443`; `parser` & `clamav` verified `network_mode: none`.
- **Host security daemons:** `auditd`, `falco-modern-bpf`, `techradar-alerter`, `techradar-heartbeat.timer` (active, daily `06:25 IST` + live Telegram delivery verified), AIDE baseline DB initialized (`5,387` entries).
