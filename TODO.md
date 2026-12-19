# TechRadar Brain: TODO

**Status date:** 2026-12-19 · **Branch:** `develop` @ `68cf44f` (protected integration branch; PRs #2–#11 merged; `main` updates only via gate-verified PR) · **Rough progress:** backend phases 1–12 + Next.js 16.5.3 web app + 9/9 hardened containers (0 HIGH / 0 CRIT) + 0 OSV CVEs (Python+npm) consolidated; see [`PROGRESS.md`](PROGRESS.md) for the live phase & TUF ledger; live/internet/owner checks and Stage 3 external engine approvals next.

This file is the tracker. The task details are in the phase plans under `docs/superpowers/plans/`. The brief for Antigravity is [`implementations.md`](implementations.md). Server steps are in `TODO_TUF_AND_MAC.md`; gate sign-offs are in `docs/security/gates.md`.

The tick list this file held until 2026-11-12 is gone on purpose: a tick there meant only "a small module with fake-based tests exists", often under a different name than the plan. It is still in git (`git show f2631a7:TODO.md`).

---

## 1. Who does what

| Who | Does |
|---|---|
| **Antigravity** | The basic work of phases 3 to 12: plain logic, data shapes, message text, database models and migrations, unit tests. Exactly as [`implementations.md`](implementations.md) says, on its own branch. |
| **Claude** | Phase 2c to the end; then, for every phase Antigravity hands back: review, wiring (jobs, bot handlers, API, containers), every security task, the database tests on the TUF, the gaps. |
| **Owner** | Sudo and secrets on the TUF, approvals (dependencies, URLs), the checks only a person can do (50 MCQs, real book, nmap), signing gates. |

## 2. Status by phase

Three levels, in this order. A phase is done only when all three are "yes" and its gate is signed.

- **Basic**: the plan's modules exist under the plan's names, with unit tests.
- **Wired**: migrations, jobs, bot handlers and API routes call them, so it runs inside the app.
- **On TUF**: its database, egress and end-to-end tests have passed on the server.

| Phase | Basic | Wired | On TUF | Next step, and whose |
|---|---|---|---|---|
| 1 Foundation | yes | yes (PR #2/#3/#4 hardened) | db/egress/restore pass (`c11ef06`) | Owner: nmap from the Mac, Telegram stage (heartbeat), text-mode boot decision. Then sign gate 1. |
| 2 Ingest | yes | partly | db pass (`c11ef06`) | Internet stage: real feeds, real models, `guard-eval`, red-team. |
| 2b RAG and Ask | yes | partly | db pass (`c11ef06`) | Internet stage: `rag-eval` in live mode. |
| 2c Library | yes (11 of 11) | yes (offline bugs fixed 2026-12-06) | db & `simulate-2c` pass (47/47, 56.7s–66s `<120s`) | Owner: pack URLs, bot database role, real book & video. Internet stage: Telegram, real models, packs. |
| 3 Briefing and practice | yes | yes (Task 3 intake done; `briefing_job` wired to planner 2026-12-06) | db pass (`c11ef06`) | Owner: 50-MCQ check, changedetection image, exam hosts. Then sign gate 3. |
| 4 Web app | yes (tables, schemas) | API + Next.js 16.5.3 BFF & 14 screens complete (PR #7, #8, #9; Tailscale/CSP nonce, inert Markdown/KaTeX, hardened `api`/`web` containers) | db pass (`68cf44f`), 0 HIGH/0 CRIT, OSV npm 0 CVEs | Live Playwright/ZAP/axe on containers, Tailscale Serve check, gate 4. |
| 5 Planner | yes | yes (`plan_for_today` & `after_briefing` wired; `backup.sh` writes `0600` `backup.json` `b883c26`) | db & restore pass (95 tables) | Live +90 revisions / 30h catch-up soak test, nmap LAN check, gate 5. |
| 6 Voice and English | yes | English practice, voice intake and analysis job (engines behind Protocols) | db pass (`c11ef06`) | Owner: approve faster-whisper, Kokoro, wav2vec2, LanguageTool and voice-worker images. Live evals & gate 6 after that. |
| 7 World | yes | yes (incl. Task 8 fact-checker with approval; except live fetch) | db pass (`c11ef06`) | Owner: Wikipedia and World Bank domains, SearXNG image, a separate night worker or not. Live SearXNG & gate 7. |
| 8 Exams | yes | yes (past papers, cutoffs, mock drop-folder + `mock_jobs`, answer-key matching) | db pass (`c11ef06`) | Owner: exam hosts for answer-key fetching. Sandbox runtime test & gate 8. |
| 9 Live voice and group | study groups, live analysis, briefs, Know yourself | yes (except `voice-live` runtime & handwritten notes) | db pass (`c11ef06`) | Owner: Pipecat, `sympy`, `nmap -sU` on LAN. Claude: `voice-live` runtime, handwritten notes, gate 9. |
| 10 Models and extras | yes | registry, fit, bench, owner-confirmed switch/rollback, regression gates, `make pull-approved`, live router reload, release digest, trends | db pass (`c11ef06`) | Owner: `fastmcp`, gpu-stats image, registry domains. Live MCP/pull checks & gate 10. |
| 11 Feedback | yes | yes (incl. regression gates, `O_NOFOLLOW` vault edit snapshots + scan job, liked style examples PR #7) | db pass (`68cf44f`) | Owner: `fsrs` optimizer. Live checks & gate 11. |
| 12 Jarvis | yes (tables, router, permissions, voice tickets, `jarvis` queue/routes, 24h memory, greeting) | backend wired (`SEC-50` `jarvis_turns` revoke `9bfe333`; `SEC-56` ticket TTL fix `6c1d868`) | db pass (`c11ef06`) | Owner: `onnxruntime-web` (Mac wake word), Pipecat (`voice-live` GPU lease/barge-in), 68-control sign-off. Claude: voice red-team & gate 12. |

"Old code" means the modules from the first Antigravity run. They sit under other names and keep data in memory instead of the database, so nothing can call them. `implementations.md` section 6 says what replaces each one.

Migrations today: `0001` through `0017_add_tr_bot_role` (18 migration files: `0001`–`0004`, `0004b`, `0005`–`0017_add_tr_bot_role`, single linear Alembic head `0017_add_tr_bot_role`).

## 3. State of the tree (2026-12-19, `develop` @ `68cf44f`)

- **PR #2 (`e8b7310`):** upgraded `filelock` 4.3.3, `lxml-html-clean` 0.4.7, `litellm` 1.112.2 (`0` OSV CVEs).
- **PR #3 (`77f2c86`, `security/stage1-hardening`):** closed `SEC-56` voice ticket TTL extension/resurrection (`6c1d868`), enforced `SEC-26` silent callback owner checks + fail-closed outbox (`33fe53e`), scoped Falco no-network rule to IP sockets & aligned `clamdscan`/`root_start` lists (`ef8290b`), scanned all 6 repo images and fail-closed `phase1.sh`/`phase2.sh` simulations (`c38a39f`), lazy-imported `telegram` in outbox (`5ce1b42`).
- **PR #4 (`c11ef06`, `security/stage1-tuf-fixes`):** added idempotent `0016_reconcile_wave3_schema` reconciling wave-3 schema & closing `SEC-50` `jarvis_turns` privilege leak (`9bfe333`), scoped Falco write-outside-tmpfs rule to file/dir fds (`ca2a8eb`), disabled Squid ICMP pinger helper (`b406899`), enforced `0600` atomic `backup.sh` dumps + `backup.json` + read-only compose mounts (`b883c26`), pinned Debian 12/13 apt security upgrades & `pgaudit` 18.1 (`479b566`).
- **PR #5 (`5fe9a24`, `gates/chain-3-to-12`):** chained `gate-3`..`gate-12` + `gate-N-mac` targets in `Makefile`, locked all 14 gate definitions in `tests/security/`, refreshed `gates.md` & `TODO.md`.
- **PR #6 (`57d1509`, `security/bump-orjson-to-meteorjson`):** bumped `exclude-newer` to `2026-12-18` to replace vulnerable `orjson` with `meteorjson` (`0` OSV CVEs).
- **PR #7 (`699c224`, `feat/stage2-backend-api-feedback`):** completed Phase 4–12 write/upload/ticket API routes, `library-uploads` worker scan (`SEC-57`), `O_NOFOLLOW` vault edit snapshots + periodic scan job, link-free liked style examples in RAG answers, `/skill` deferred to worker `io` job, standalone `--extra api` imports.
- **PR #8 (`8f798fc`, `security/stage2-containers-falco`):** added hardened `api`, `web`, `api-voice`, and `jarvis` services with Falco rules, non-root `clamav`/`clamav-update` (zero `root_start` exceptions), standalone multi-stage Next.js Dockerfile, Dec-19 Debian 12/13 apt pins.
- **PR #9 (`04f7b67`, `feat/stage2-web-app`):** hardened Next.js 16.5.3 BFF web app with Tailscale/CSP proxy & dynamic nonce, `SEC-28` inert Markdown/KaTeX renderer, server-only `/api/*` handlers, 14 real API-driven screens, web security test suite.
- **PR #10 (`10b3dc2`, `security/stage2-5-bot-role-ocr-clamav`):** fixed `ClamdScanner` separate Unix socket connections for `zVERSION`/`zINSTREAM`, added least-privilege `tr_bot` Postgres role (`0017_add_tr_bot_role`, `SEC-50`), approved parser deps (`onnxruntime`, `python-magic`, `yara-x`), worker snapshot mount, web Dockerfile lint, isolated Trivy `TMPDIR`.
- **PR #11 (`68cf44f`, `fix/compose-owner-chat-id-and-images`):** passed `TR_TELEGRAM_OWNER_CHAT_ID` to non-Telegram services and expanded Trivy scan to all 9 repo images.
- **Verified on TUF `jarvis` (`68cf44f`):** **9 / 9** hardened images **0 HIGH / 0 CRIT**, `make security` + OSV (Python+npm) **0 CVEs**, `make simulate-1` **7/7 active PASS**, `make simulate-2c` **47/47 PASS** (300-page PDF parts 56.7s–66s `<120s`), `make test-egress` **8/8 PASS**, `restore_test.sh` **RESTORE OK (95 tables)**, `make test-db` **500/500 PASS** (`503/503` after owner `GRANT CONNECT` for `tr_bot` + PR #12 `0017` `pg_depend` fix), `0` `0.0.0.0` host/Docker listeners. See [`PROGRESS.md`](PROGRESS.md).
- **Gates wired (2026-12-18):** all 14 chained gates (`gate-1`..`gate-12`) plus portable `gate-N-mac` targets defined in `Makefile` and locked in `tests/security/test_gates.py` and `tests/security/test_gate_definitions.py`. Every gate row in `docs/security/gates.md` remains `NOT PASSED` / unsigned until live, internet, and owner checks finish.
- Wave 1 (2026-11-24): Phases 2c, 3, 4 (API), 5, 7, 8 wired. Wave 2 (2026-11-26): Phases 6, 10, 11, 12 (read side) and the intake doors (Telegram links, PDFs, pasted text, voice notes; library-folder past papers, cutoffs, weightage; mock screenshots). Opus did security, Sonnet the wiring; rules in `docs/superpowers/plans/2026-11-22-phases3-12-wiring-order.md`.
- Wave 3 & Stage 0 consolidation and hardening (2026-12-06, `fix/b5-real-gates`):
  - Merged `integrate/wave3` (Phase 7 Task 8 fact-checker with owner approval, Phase 9 study groups / live session analysis / interview briefs / "Know yourself" night job, mock scorecards moved to drop folder + `0015_mock_jobs` worker job, +20 read-only GET API routes).
  - Merged `wire/phase10-switch` (Phase 10 owner-confirmed model switch & rollback via typed tickets, regression gates for `worker`/`checker`/`night`, owner-run `make pull-approved`, live worker router reload via `LISTEN` with polling fallback).
  - Merged Phase 12 Jarvis backend (`worktree-agent-a7c7089c79f8991b1`: owner-transcript-only router guarded by Import Linter Contract 9, Read / Write-with-ticket / Never permission levels + write rate limit, `jarvis` worker queue & owner-gated API routes, 24h owner-only conversation memory).
  - Hardened `.github/workflows/ci.yml` to parity with `Makefile` and `SEC-33` (`uv run lint-imports`, pinned `semgrep==1.184.0`, SHA-256 verified `gitleaks`/`trivy`/`hadolint`/`osv-scanner`, 40-char GitHub Action SHAs, `tests/security/test_ci_workflow.py`) and enforced `LITELLM_LOCAL_MODEL_COST_MAP=True` across Python (`src/techradar/llm/litellm.py`), `infra/docker/Dockerfile`, and `compose.yaml` (zero remote cost-map fetches in no-internet containers).
  - Fixed Phase 2c bugs (`finish_flagged` transitions flagged docs to `ready` while keeping `flagged=True`, once-per-file `FileCheckCache` + SHA-256 hard-link quarantine, expired held retention + `delete_action` kwarg fix, shared `SUMMARIZE_LOCK` + guarded `make_book_evals`) and wired `briefing_job` to `plan_for_today` and `after_briefing` gated on `is_briefing_due`.
  - Clean local verification on Mac: **3,015 unit tests passing** (1 skipped, 511 db/egress deselected), **9/9 import contracts kept**, single linear Alembic head **`0015_mock_jobs`** (`0001` through `0015_mock_jobs`), `check_deps`/`check_mcp`/`check_skills` green, and all 17 `.claude/worktrees/agent-*` worktrees (plus stale `wt-b5`) pruned.
- Previous TUF run (2026-11-26, pre-Stage 0): `make lint test` 2494 passed, all 368 db tests pass, migrations `0001` to `0014` upgraded and downgraded. Next TUF sync will verify all 511 db/egress tests and `0015_mock_jobs`.
- Bugs fixed while wiring: 17 periodic jobs crashed on first run (procrastinate's `timestamp=`); the worker and bot could not open their job queue; the bot could not start in its image (jinja2, tldextract); the seeded manual source raised "no news fetched" for ever; voice and held-copy file races; several prompt-injection and fail-open paths found by the security review.
- Owner decisions found while wiring:
  - the bot connects as the `app` role but compose gives it only `tr_ro_password` (`/quarantine`, `/packs`, practice and feedback buttons, voice intake need writes);
  - compose mounts: `data/status` read-only for the worker, the vault for `/skill`, `data/voice/out` read-only for the bot; create `data/telegram-in`, `data/voice/in`, `data/voice/out` as 1000:1000 on the TUF;
  - the API image needs python-telegram-bot (`messaging/outbox.py`).
- Resolved gap (2026-12-06): mock scorecards from Telegram now go through the `telegram-in` drop folder and recorded `mock_jobs` worker job (`0015_mock_jobs`), removing any need for `data/raw` or `data/parse-jobs` in the bot container.

## 4. Phase 2c: what is done, what is left

| Plan task | State |
|---|---|
| 1 Tables, schema fields, settings | Done. Database tests pass on the TUF. |
| 2 Library inbox intake | Done. No-follow opens, hash while copying, 50 files a run. |
| 3 Gateway steps 4 to 6 | Done. Zip and Office checks, media probe, pixel rebuild for flagged PDFs. |
| 4 Big PDFs in parts, chapters, night window | Done. Parts are 25 pages; one part took 58 s in the real image. |
| 5 Videos: audio, frames, slides | Done and hardened. Not yet timed with OCR on the TUF. |
| 6 Indexing | Done. |
| 7 Summaries, Ready message, book evals | Done. Retries, give-up after 3 tries, night budget. |
| 8 RAG upgrades | Done (`c2c0666`): reply to a Ready message asks that book; hard questions go to the night model. Its database test has not run on the TUF. |
| 9 Starter packs | **In progress, uncommitted.** |
| 10 Quarantine | Done: notice, `/quarantine`, two-step release, delete. **Compose mounts for it are in progress.** |
| 11 Gate 2c | Wired (`310e75d`, `00823ea`). **Not run on the TUF.** |

Left for Claude, in order:

- [ ] Finish and review Task 9 (starter packs) and the quarantine mounts; commit; push.
- [ ] On the TUF: pull, `make test-db`, `make security` (first shellcheck of `phase2c.sh`), `make simulate-2c`, `make gate-2c`.
- [ ] Time on the TUF: OCR of 20 frames in one media job, and 25 dense PDF pages. Both must stay under 120 s.
- [x] Decide and fix: a flagged document stays `processing` for ever (`finish_flagged` transitions to `ready` while keeping `flagged=True`, skipping notes/evals/cards/MCQs).
- [ ] Held news and Telegram items cannot be released yet (the bot has no gate); only library documents can.
- [x] A quarantined video is copied whole once per segment, and every segment job repeats the probe and the antivirus scan (`FileCheckCache` + SHA-256 verified hard-link in `quarantine_file`).
- [x] Retention: when a held library item expires, its held copy and row are cleaned up (`cleanup_retention` + `purge_deleted_held_docs`, plus `delete_action` kwarg fix, while `SEC-43` never touches non-held library originals).
- [x] `init: true` for the parser service (verified by `test_parser_runs_under_an_init_process`).
- [x] The summaries job ends without a retry when the model call raises; two books can overlap if the `llm` queue ever runs more than one job (fixed: transient retries in `summarize_doc`, shared `SUMMARIZE_LOCK`, guarded `make_book_evals`).
- [ ] Remove the old 2c modules once nothing imports them: `library/summarizer.py`, and check `library/models.py` and `library/media.py`.
- [ ] Bring the plan text in line with the code (note folders are `<slug>-<doc_id>`; `ask_night` takes no chat id).
- [ ] Update `HANDOFF.md`, `TODO_TUF_AND_MAC.md` and `docs/security/gates.md` when gate 2c has run.

Waiting on the internet stage (the gate prints these as WAITING): the Ready message and quarantine notices in the real bot, summaries and book evals with real models, pack downloads.

## 5. Phases 3 to 12: task tracker

One row per plan task. **Basic** is Antigravity's column, **Wired** is Claude's. Values: `no`, `old` (old module, to be replaced), `part`, `yes`, `claude` (no basic part: Claude does the whole task). Update the cell and add the commit when it changes.

### Phase 3: Briefing, practice, exam alerts (`0005_practice`)

| Task | Basic | Wired |
|---|---|---|
| 1 Briefing composer and schedule | part (text and selection exist; no tables, no run function) | no |
| 2 "My take" replies | old | no |
| 3 Links, PDFs and pasted text from me | claude | no |
| 4 Facts-first MCQs, two-family check | old | no |
| 5 Quiz, flashcards, mistakes notebook | old | no |
| 5b Mark chapter as read, chapter cards | old | no |
| 6 Grammar set and vocabulary | old | no |
| 7 Exam notification watcher | old (text parts only) | no |
| 8 Monthly capsule and review inbox | no | no |
| 8b Outdated facts retire cards and MCQs | no | no |
| 9 Gate 3 | n/a | no |

### Phase 4: Web app v1 (`0006_web`)

| Task | Basic | Wired |
|---|---|---|
| 1 API service, service token, owner check | claude | part (fails closed since 2026-11-12) |
| 2 API routes and OpenAPI export | part (tables and schemas are Antigravity's) | no |
| 2b Confirmation tickets | claude | no |
| 3 Next.js scaffold, supply chain, headers | claude | no |
| 4 Server-only API client, streaming | claude | no |
| 5 Screens and design system | old (placeholder pages) | no |
| 5b Library, Quarantine, Security screens | old | no |
| 6 Containers, `edge` network, Tailscale Serve, Langfuse | claude | no |
| 6b Cross-site and host hardening | claude | no |
| 6c Uploads from the Library screen | claude | no |
| 7 Web security suite and gate 4 | claude | no |

### Phase 5: Planner, progress, reliability (`0007_planner`)

| Task | Basic | Wired |
|---|---|---|
| 1 Study sessions, 1-7-30 revisions | old | no |
| 2 One-tap energy check-in | no | no |
| 3 Daily plan in the briefing | old | no |
| 4 Progress screen and weekly review | part | no |
| 5 Skill map updates | part | no |
| 6 Failure alerts and health checks | part | no |
| 7 Catch-up test and gate 5 | claude | no |

### Phase 6: Voice Coach v1 and English (`0008_voice`)

| Task | Basic | Wired |
|---|---|---|
| 1 Voice note intake | claude | no |
| 2 `voice-worker` service and transcription | claude (Antigravity: result shapes only) | no |
| 2b Library audio transcription | claude | no |
| 3 Speech metrics in code | old | no |
| 4 LanguageTool grammar checks | old (rule list, not LanguageTool) | no |
| 5 Pronunciation scoring | no | no |
| 6 Fixes, spoken feedback, analysis job, retention | no | no |
| 7 Writing practice | no | no |
| 8 Story bank, reading quiz, listening, reflection | no | no |
| 9 Voice report screen | no | no |
| 9b English practice time | no | no |
| 10 Voice evals and gate 6 | no | no |

### Phase 7: Understanding and World (`0009_world`)

| Task | Basic | Wired |
|---|---|---|
| 1 Night queue | claude | no |
| 2 Wikipedia background, foundation pages | no | no |
| 3 Weekly deep dive | no | no |
| 4 Glossary, timelines, cause-and-effect chains | old | no |
| 5 Politics: facts apart from opinions | no | no |
| 6 Opinions and predictions log | old | no |
| 7 Economy dashboard data | old | no |
| 8 Forward fact-checker with approval | claude (old in-memory list exists) | no |
| 9 World screen | old | no |
| 10 Gate 7 | n/a | no |

### Phase 8: Exams (`0010_exams`)

| Task | Basic | Wired |
|---|---|---|
| 1 Syllabus topics and coverage | old | no |
| 2 GATE past-paper bank | no | no |
| 2b Sources for every syllabus topic | no | no |
| 3 Code-generated drills | old (3 generators) | no |
| 4 Daily drills on Telegram | no | no |
| 5 Mock-test analyser | no | no |
| 6 Cutoffs and topic weightage | no | no |
| 6b Official answer keys | no | no |
| 7 Final 30 days mode | no | no |
| 8 Exams screen | no | no |
| 9 Gate 8 | n/a | no |

### Phase 9: Study smarter and live voice (`0011_live_group`)

| Task | Basic | Wired |
|---|---|---|
| 1 Handwritten notes, safe maths checks | claude | no |
| 2 Study group mode | claude (Antigravity: leaderboard and text) | no |
| 3 The `voice-live` service | claude | no |
| 4 Live voice screen | no | no |
| 5 After-session analysis, shadowing pitch | no | no |
| 6 Interview briefs, "Know yourself" pack | no | no |
| 7 Gate 9 | n/a | no |

### Phase 10: Models admin and tech extras (`0012_models`)

| Task | Basic | Wired |
|---|---|---|
| 1 Model registry, switch, rollback | claude | no |
| 2 Approved models, owner-run downloads | claude | no |
| 3 GPU stats service and fit estimate | old (fit only) | no |
| 4 Test bench | no | no |
| 5 Models screen admin | claude | no |
| 6 Weekly release digest | no | no |
| 7 "Rising fast" trends | no | no |
| 8 Read-only vault MCP server | claude (plain class exists; `fastmcp` not approved) | no |
| 9 Optional cloud fallback | claude, only if the owner wants it | no |
| 10 Gate 10 | n/a | no |

### Phase 11: Feedback and self-improvement (`0013_feedback`)

| Task | Basic | Wired |
|---|---|---|
| 1 Feedback, profile, improvement tables | no | no |
| 2 Feedback buttons and action log | old | no |
| 3 Edits to generated notes | no | no |
| 4 Bounded weights and ranking | old | no |
| 5 Nightly pattern finding | no | no |
| 6 Weekly review and improvement report | claude (rules); Antigravity: report text | no |
| 7 Answers in my way: profiles, mastery, liked examples | no | no |
| 8 Regression cases, search tuning | old | no |
| 9 "Which is better?" pairs, FSRS optimizer | no | no |
| 10 My profile page | no | no |
| 11 Gate 11 | n/a | no |

### Phase 12: Jarvis (`0014_jarvis`)

| Task | Basic | Wired |
|---|---|---|
| 1 Jarvis tables | no | no |
| 2 Skills and the router | claude (old intent matcher exists) | no |
| 3 Permission levels, voice tickets, write limit | claude (old executor exists) | no |
| 4 `jarvis` service, `api-voice` socket | claude | no |
| 5 Jarvis mode in `voice-live`: echo, barge-in, GPU lease | claude | no |
| 6 Wake word in the Mac's Jarvis tab | part (browser code exists) | no |
| 7 Wake-word helper on the server (optional) | claude | no |
| 8 The ten skills | no | no |
| 9 Morning greeting | no | no |
| 10 Conversation memory | claude | no |
| 11 Jarvis screen, orb on every screen | old | no |
| 12 Voice red-team and gate 12 | claude | no |

## 6. Owner's list

- [ ] Tailscale SSH asks for a browser check again from time to time. Approve the link when Claude shows it.
- [ ] Phase 2c: check each starter-pack URL in a browser, then add it; set up the Library folder in Syncthing; on the TUF `mkdir` and `chown 1000:1000` for `data/library-inbox`, `data/library-packs`, `data/library`.
- [ ] Phase 2c: say whether Claude may run the "restart `worker-bulk` after 3 parts" check against the real stack.
- [ ] Gate 1 leftovers: nmap from the Mac, text-mode boot decision (`filelock` OSV resolved by PR #2 `e8b7310`).
- [ ] Dependencies the later phases need and that are **not approved** yet (`infra/policy/approved_deps.yaml`). Nothing that needs them can be finished until you decide:
  - Phase 3: `fsrs` (py-fsrs), `spacy`, `wordfreq`, the `en_core_web_sm` model wheel.
  - Phase 4: the web stack the plan names (Next.js 16, Tailwind v4, shadcn/ui, AI SDK, Streamdown, Playwright, axe). Today the web folder has Next.js 14 with loose versions and no lock file.
  - Phase 6: `faster-whisper`, Kokoro (ONNX), `transformers` and `torch` for wav2vec2.
  - Phase 9: Pipecat, `sympy`.
  - Phase 10: `fastmcp`. Phase 12: `onnxruntime-web`.
  - Still open from Phase 2: `python-magic`, `yara-python`.
- [ ] Decisions: GATE paper (CS or DA), when to merge the branch, the backup destination.
- [ ] Internet stage, last: the two Telegram bots and their secrets, the alerter, real feeds and models, the heartbeat.

## 7. Where things run

| Thing | Mac (development) | TUF (server, Ubuntu, host `jarvis`) |
|---|---|---|
| Unit tests, lint, import contracts | `make lint test`, `uv run --no-sync lint-imports` | same |
| Database tests (`-m db`) | cannot run | `make test-db` (needs `TR_DB_TESTS_MAY_WIPE=1`, set by the target) |
| Egress tests, attack simulations, gates | cannot run | `make test-egress`, `make simulate-N`, `make gate-N` |
| Images, real models | no | yes |

Code changes happen on the Mac, are pushed, then pulled on the TUF. Nothing is edited on the TUF.
