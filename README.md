# 🧠 TechRadar Brain

**A local-first personal AI second brain and learning OS — built to think with you, protect your data, and run 100% on your own hardware.**

> **Zero cloud LLM fallback** · **68 security controls (`SEC-01`–`SEC-68`)** · **9 Import Linter isolation contracts** · **100% local Ollama inference** · **Single-owner privacy by design**

TechRadar Brain brings together automated reading, sandboxed document parsing, citation-grounded RAG search, spaced-repetition active recall, live voice coaching, exam analytics, and a calm voice companion (**Jarvis**) under one hardened, self-hosted roof. Every untrusted byte enters through a single sandboxed door; every outbound request passes a strict allowlist; every model weight stays local; and every high-impact action requires your explicit confirmation.

📍 **Current Status:** Stage 3 code & security hardening are complete on `develop` (see [`PROGRESS.md`](PROGRESS.md) and [`TODO.md`](TODO.md)). All **14 security gates (`gate-1`–`gate-12`)** in [`docs/security/gates.md`](docs/security/gates.md) remain **`NOT PASSED` / unsigned** until Stage 4 live checks finish on the Ubuntu/RTX 3060 server (`jarvis`) — follow [`docs/TUF_GO_LIVE.md`](docs/TUF_GO_LIVE.md) for the exact Go-Live sequence.

---

## 🎯 The 5 Learning Tracks

TechRadar Brain is **topic-flexible and personalized** — never hardcoded to a single exam paper or curriculum — supporting five concurrent goals in one interconnected knowledge graph:

1. **Full-Stack AI Developer** — Systems design, Python/TypeScript engineering, LLM tooling, release digests, and trend tracking.
2. **GATE & Core CS/Math** — Past-paper banks, syllabus coverage, cutoffs/weightage, code-generated drills, and handwritten math checks.
3. **Govt & Bank Exams** — Daily verified MCQs, mock-test analysis, official exam notice monitoring (`changedetection`), and retention-tracked revision.
4. **World Understanding** — Night-window foundation pages, timelines, cause-and-effect chains, politics fact/opinion separation, predictions log, and World Bank indicators.
5. **English & Soft Skills** — Voice Coach filler/pronunciation/grammar reports, story bank, writing practice, interview briefs, and live conversation modes.

---

## ✨ Key Capabilities

- **🌅 Daily 4-Questions Briefing & Planner** — Synthesizes what matters today into a structured briefing, tracks daily energy check-ins, plans 1–7–30 day revisions, and handles "My take" replies.
- **📚 Grounded RAG "Ask Your Vault"** — PostgreSQL + `pgvector` hybrid retrieval with strict `doc_id` scoping, inline citations, poisoned-note resistance, and local-only inference via Ollama.
- **🛡️ Sandboxed Multi-Format Library (300 MB Streaming)** — Streams PDFs, EPUBs, DOCX, PPTX, audio, and video uploads straight to disk (`SEC-57`, zero in-memory buffering in `web`), enforces `O_NOFOLLOW` symlink checks, pixel-rebuilds flagged PDFs, and chunks 300-page books into `<120s` parts inside a networkless parser.
- **🃏 FSRS-6 Spaced Repetition + Adaptive Optimizer** — Pure-Python default scheduler usable in lean containers (`api`, `bot`), validated 21-float FSRS-6 `fsrs_params` loaded safely from `user_settings` via a savepoint (`SEC-50`), and a monthly bounded `fsrs.Optimizer` job that adopts new weights only when holdout log loss strictly improves.
- **🎙️ Live WebRTC Voice Coach (10 Modes)** — Local `faster-whisper` transcription, `wav2vec2` safetensors phoneme scoring, `kokoro-onnx` speech synthesis, internal `LanguageTool` grammar checking (with offline rule fallback), GPU lease coordination, echo filtering, and barge-in handling.
- **🗣️ Offline "Hey Jarvis" Wake Word & Global Orb** — Same-origin `onnxruntime-web` WASM wake-word detection (`/models/wakeword/...` only, zero external CDNs) feeding a router isolated strictly to owner-spoken transcripts (Import Linter Contract 9), backed by Read / Write-with-ticket / Never permission levels and 24-hour conversation memory.
- **🧮 Handwritten Notes & Zero-`eval` SymPy Math Verifier** — Routes note images through the networkless parser sandbox and validates algebraic/calculus steps with strict token/AST allowlists, bounded constant-exponent checks, `evaluate=False` parsing, and hard-timeout `spawn` worker processes.
- **🔎 Read-Only `FastMCP` Vault Server** — Exposes strictly `search_notes` and `read_note` (`SEC-24`); zero write, delete, or exec tools.
- **🖥️ Hardened Next.js 16 BFF Web UI** — 14+ real API-driven screens (including `/voice/live` and `/jarvis`), inert Markdown + KaTeX (`trust: false`) rendering, fresh per-request CSP nonces, and an end-to-end Playwright + `@axe-core/playwright` security and accessibility suite.
- **📊 Local Model Governance & Extras** — Owner-approved tag allowlist (`infra/models/approved.yaml`), interactive `make pull-approved` gate, internal `gpu-stats` VRAM/fit service, night-window `bench_job` with regression gates, and ticketed model switch/rollback.

---

## 🛡️ Security-First Architecture

Security is not a bolted-on checklist here — it is enforced structurally by Docker networks, Linux capabilities, Postgres roles, Squid egress rules, Falco syscall rules, Import Linter contracts, and CI/local gates.

```mermaid
flowchart LR
    Owner["Owner Mac / Browser (Tailscale)"]
    Telegram["Owner Telegram (TR_TELEGRAM_OWNER_CHAT_ID)"]

    subgraph Edge["Loopback and Tailscale Boundary (127.0.0.1 only)"]
        Web["web (Next.js 16 BFF: CSP nonce, Host/CSRF/Tailscale)"]
        API["api / api-voice (FastAPI, X-Service-Token)"]
        VoiceLive["voice-live (WebRTC, Host guard, GPU lease)"]
        OllamaGuard["ollama-guard (127.0.0.1:11435, SEC-51)"]
    end

    subgraph Core["Internal Networks (db, llm, tools — no internet)"]
        Bot["bot (tr_bot least-privilege role)"]
        Worker["worker / worker-bulk (Procrastinate, tr_app)"]
        Jarvis["jarvis (owner-transcript router, Contract 9)"]
        DB["postgres (pgvector + pgaudit, tr_app / tr_ro / tr_bot)"]
        Ollama["ollama (100% local GGUF / safetensors)"]
        Tools["languagetool / gpu-stats / voice-worker"]
    end

    subgraph Sandbox["Untrusted Intake Isolation (network_mode: none)"]
        Parser["parser (read_only, 120s timeout, Docling/YARA-X/libmagic)"]
        ClamAV["clamav (non-root 100:101, zINSTREAM)"]
    end

    subgraph Egress["Controlled Egress (egress_internal only)"]
        Fetcher["fetcher / searxng / changedetection"]
        Squid["squid (allowlist.txt, no ICMP pinger)"]
    end

    Owner -->|"Tailscale Serve"| Web
    Owner -->|"Tailscale WebRTC"| VoiceLive
    Web --> API
    VoiceLive --> API
    VoiceLive --> OllamaGuard
    OllamaGuard --> Ollama
    Telegram --> Bot
    Bot --> DB
    API --> DB
    API --> Tools
    Worker --> DB
    Worker --> Ollama
    Worker --> Tools
    Worker --> Parser
    Worker --> ClamAV
    Jarvis --> DB
    Jarvis --> Ollama
    Fetcher --> Squid
    Squid -->|"Allowlisted hosts only"| Internet["Internet"]
```

### Core Security Guarantees

| Layer | Enforced Controls |
|---|---|
| **Network & Ports (`SEC-01`, `SEC-02`, `SEC-05`)** | Every published port binds strictly to `127.0.0.1` (zero `0.0.0.0` listeners). Outbound HTTP/HTTPS flows exclusively through Squid (`infra/squid/allowlist.txt`, currently locked with zero unapproved domains). Internal `tools` and `db` networks have `internal: true`. |
| **Container Baseline (`SEC-07`, `SEC-08`, `SEC-55`)** | Non-root `user: "1000:1000"` (non-root `clamav` `100:101` with zero `root_start` exceptions), `cap_drop: ["ALL"]`, `no-new-privileges:true`, `read_only: true` with `tmpfs` scratch, CPU/memory/PID limits, log rotation, and base images pinned by immutable `@sha256:` digest. |
| **Intake Sandbox (`SEC-06`, `SEC-23`, `SEC-57`)** | `parser` runs with `network_mode: none`, read-only root, and a 120s per-job timeout. Files pass `O_NOFOLLOW` checks, `libmagic`, `yara-x`, `oletools`, `defusedxml`, and non-root `clamd` scanning. Models accept only GGUF/safetensors/ONNX with `trust_remote_code=False` and `HF_HUB_OFFLINE=1` — no untrusted pickle/`torch.load`. |
| **Least-Privilege Roles (`SEC-16`, `SEC-22`, `SEC-50`)** | Separate Postgres roles (`tr_migrator`, `tr_app`, `tr_ro`, `tr_bot` — `bot` cannot read `user_settings` or `jarvis_turns`). Reader models have zero tool bindings; writers are deterministic code; Jarvis routes only owner speech. |
| **Web, API & Identity (`SEC-26`–`29`, `SEC-51`, `SEC-54`, `SEC-56`)** | Telegram responds solely to `TR_TELEGRAM_OWNER_CHAT_ID` (strangers get zero response). Web enforces `Tailscale-User-Login`, strict `Host` allowlists (`400` on foreign `Host`), CSRF checks (`403`), fresh per-request CSP nonces (no `unsafe-eval`), inert Markdown/KaTeX, and single-use confirmation tickets with strict TTLs. |
| **Host & Supply Chain (`SEC-10`, `SEC-33`, `SEC-52`, `SEC-53`)** | Secrets live solely in `secrets/` (`0600`, `1000:1000`), mounted as Docker secrets. Dependencies, MCP servers, and skills are gated by `infra/policy/approved_deps.yaml`, `scripts/check_deps.py`, `check_mcp.py`, `check_skills.py`, `exclude-newer = "2026-12-23T00:00:00Z"`, Semgrep, Gitleaks, OSV Scanner, Hadolint, ShellCheck, and Trivy. Host runtime defense uses Falco, `auditd`, AIDE, and systemd integrity/heartbeat timers. |

---

## 🧱 Tech Stack & Repository Map

### Stack

| Area | Technologies |
|---|---|
| **Backend & Workers** | Python `>=3.14.5`, FastAPI, Uvicorn, SQLAlchemy 2 (async), Alembic, Procrastinate, Pydantic v2, LiteLLM (`LITELLM_LOCAL_MODEL_COST_MAP=True`), LangGraph |
| **Database & Search** | PostgreSQL with `pgvector` and `pgaudit` (migrations `0001`–`0017_add_tr_bot_role`) |
| **Parsing & Security** | Docling, `pypdfium2`, RapidOCR (`onnxruntime`), `python-magic`, `yara-x`, `oletools`, `defusedxml`, `trafilatura`, `feedparser`, ClamAV |
| **AI, Practice & Math** | Local Ollama (`infra/models/approved.yaml`), `sentence-transformers` (`bge-m3`), `fsrs[optimizer]` (`6.3.4`), `sympy`, `spacy`, `wordfreq`, `fastmcp`, `nvidia-ml-py` |
| **Voice & Live Media** | `faster-whisper`, `kokoro-onnx`, `pipecat-ai`, `LanguageTool` (profile `voice`), `onnxruntime-web` (offline browser wake word) |
| **Web Frontend** | Next.js `16.5.3` (standalone BFF), React `19.1.10`, TypeScript `5.9.3`, Tailwind CSS `3.4.19`, KaTeX `0.19.1`, `lucide-react`, Vitest `4.1.12`, Playwright `1.66.1`, `@axe-core/playwright` `4.14.1` |
| **Infra & Policy** | Docker Compose (with profiles: `web`, `voice`, `world`, `exams`, `monitoring`, `jarvis`, `pull`, `test`), Squid, Falco, `auditd`, AIDE, Restic backups, GitHub Actions (SHA-pinned) |

### Repository Layout

```text
src/techradar/
├── api/            # FastAPI routers, deps, schemas, confirmation tickets
├── alerts/         # Fail-closed changedetection exam watcher & setup
├── bot/            # Owner-only Telegram bot (tr_bot least-privilege role)
├── briefing/       # Daily 4-questions briefing composer & selection
├── db/             # SQLAlchemy models & Alembic migrations (0001–0017)
├── digest/         # Allowlist-enforced weekly release & trend fetchers
├── english/        # LanguageTool client (offline rule fallback) & drills
├── exams/          # Past papers, cutoffs, O_NOFOLLOW CSV & answer-key intake
├── feedback/       # Ratings, style examples, vault snapshots, approval gates
├── fetcher/        # Squid-routed allowlisted HTTP/RSS/Wikipedia fetchers
├── group/          # Approved study group polls & leaderboards
├── intake/         # One-door Intake Gateway checks & ClamAV zINSTREAM client
├── jarvis/         # Owner-transcript-only router (Contract 9) & 10 skills
├── library/        # Chunked books, media jobs, summaries, starter packs
├── llm/            # Local Ollama/LiteLLM client & role routing
├── mcp/            # Read-only FastMCP server (search_notes, read_note)
├── models/         # Approved registry, fit, gpu-stats, bench & rollback
├── night/          # Night-window queue & background foundation pages
├── notes/          # Handwritten note intake & zero-eval SymPy verifier
├── ops/            # Retention, health checks & ollama-guard (SEC-51 proxy)
├── parser/         # Sandboxed parser (network_mode: none, Contract 1)
├── pipeline/       # Isolated reader (Contract 2) & deterministic writer (Contract 3)
├── planner/        # Daily study plans, 1–7–30 revisions & energy check-ins
├── practice/       # Quizzes, flashcards, FSRS-5/6 scheduling & optimizer
├── profile/        # Mastery tiers & personalized answer profiles
├── rag/            # Hybrid pgvector retrieval, scoping & citation checks
├── voice/          # FasterWhisper, Wav2Vec2, Kokoro & live post-analysis
├── voice_live/     # WebRTC VoiceLiveServer, echo/barge-in & GPU lease
├── worker/         # Procrastinate job definitions & queues
└── world/          # World Bank econ, SearXNG client & fact-checker
apps/web/           # Hardened Next.js 16.5.3 BFF, proxy, screens & Playwright E2E
infra/              # Dockerfiles, Squid, Falco, AIDE, auditd, policies & models
security/           # Semgrep custom rules & live attack simulations (phase1/2/2c)
evals/              # Guard, RAG/book, and model bench evaluation harnesses
docs/               # Go-live playbook, security gate ledger & phase blueprints
```

---

## 🚀 Getting Started & Verification

### Local Development (Mac or Linux)

```bash
# 1. Sync locked Python dependencies (strictly offline-capable once cached)
uv sync --frozen --all-extras

# 2. Install web dependencies with lifecycle scripts disabled (supply-chain policy)
cd apps/web && npm ci --ignore-scripts && cd ../..

# 3. Run linting, architectural contracts, unit tests & policy checks
make lint
uv run --no-sync lint-imports
make test
uv run --no-sync python scripts/check_deps.py
uv run --no-sync python scripts/check_mcp.py
uv run --no-sync python scripts/check_skills.py

# 4. Run web tests, typecheck & production build
cd apps/web && npx vitest run && npx tsc --noEmit && npm run build
```

### Server & Security Validation (`jarvis`, Ubuntu + RTX 3060)

```bash
make security          # Semgrep, Gitleaks, OSV, Trivy config, Hadolint, ShellCheck, policy checks
make security-images   # Trivy image scan (0 HIGH / 0 CRITICAL)
make test-db           # PostgreSQL + pgvector + tr_bot role integration tests
make test-egress       # Squid egress allowlist verification
make simulate-1        # Phase 1 attack simulation
make simulate-2        # Phase 2 intake & ClamAV fail-closed simulation
make simulate-2c       # Phase 2c networkless parser sandbox simulation
make pull-approved     # Owner-only interactive pull from infra/models/approved.yaml
make gate-12           # Full chained gate suite (gates 1 through 12)
```

> **Note:** Portable `make gate-N-mac` targets exist for development checks only — **never** sign a security gate on a `*-mac` run.

---

## 📖 Documentation & Governance

- **[`docs/TUF_GO_LIVE.md`](docs/TUF_GO_LIVE.md)** — Step-by-step Stage 4 Go-Live Playbook for `jarvis` (NVIDIA driver fix, Falco/host rules, Trivy scans, live evals, Telegram-last setup, and promotion to `main`).
- **[`PROGRESS.md`](PROGRESS.md)** — Live phase-by-phase progress matrix, PR ledger, and baseline verification results.
- **[`TODO.md`](TODO.md)** — Task tracker and remaining owner checklist.
- **[`docs/security/gates.md`](docs/security/gates.md)** — Official Gate 1→12 sign-off table (all currently `NOT PASSED` until Stage 4 live checks complete).
- **[`05_Architecture.md`](05_Architecture.md)** — Full architectural specification and security controls (`SEC-01`–`SEC-68`).
- **[`AGENTS.md`](AGENTS.md)** — Non-negotiable repository, security, branching, and dependency rules.
- **[`docs/superpowers/plans/2026-11-07-techradar-00-overview.md`](docs/superpowers/plans/2026-11-07-techradar-00-overview.md)** — Multi-phase implementation blueprint.
