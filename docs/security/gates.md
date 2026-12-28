# Security Validation Gates

One row per gate from the overview plan (`docs/superpowers/plans/2026-11-07-techradar-00-overview.md`, "Security gates"). A gate is signed only when every check in its definition has passed, with the evidence named here. Columns follow Phase 1 Task 19.

**Reset on 2026-11-12.** The rows recorded on 2026-11-08 (gates 1, 2, 2b, 2c, 3, 4 and 5 marked PASS) are withdrawn. They cited nmap scans and a received heartbeat although the Linux server did not exist yet, the `make gate-N` targets ran far less than the gate definitions, gate 4 was signed before the web UI was committed, and the rows for gates 6 to 14 named phases that are not in the plans (there are no phases 13 or 14). An audit on 2026-11-10 found the database code had never run against Postgres.

| Gate | Date | Commit | nmap LAN | nmap tailnet | Heartbeat | Notes | Signed |
|---|---|---|---|---|---|---|---|
| gate-1: Secure foundation | 2026-12-29 | `bc7dcc4` | 0/1000 open (filtered on 192.168.29.42; 0/65535 on 2026-12-19) | 22/tcp ssh + 443/tcp Tailscale Serve + 47553/tcp peerapi only | LIVE (`@siddu_tr_alerter_bot`, `techradar-heartbeat.timer` active 06:25 IST, test heartbeat delivered 2026-12-29) | Automated & live checks PASSED on TUF `jarvis` (`bc7dcc4`): **15/15** repo images Trivy **0 HIGH / 0 CRITICAL** (`make security-images-all`); **21/21** containers `(healthy)`; `make security` + OSV (Python + npm) **0 CVEs**; `make simulate-1` **7/7 critical PASS** (incl. real RTX 3060 GPU watchdog); AIDE DB initialized (`5,387` entries); `make test-egress` **8/8 PASS**; `restore_test.sh` **RESTORE OK (95 tables)**; `make test-db` **503/503 PASS**; `0` `0.0.0.0` listeners; Falco 0.45.2 validated & live healthcheck noise eliminated (PR #23, PR #31); `SEC-10` non-string URL log redaction fixed (PR #31). Awaiting owner explicit waiver signature for LUKS (dual-boot) & `graphical.target`. | |
| gate-2: Secure ingest and vault | 2026-12-29 | `bc7dcc4` | | | | Live automated checks PASSED (`bc7dcc4`): `make simulate-2` **3/3 PASS** (with live ClamAV stale-DB fail-closed proven & `clamav-update` daemon healthy); `make guard-eval` **83.9% detection / 0.0% false alarms**; **`make redteam-live` (Promptfoo vs live `qwen3.5:4b` on RTX 3060) 12/12 (100%) PASS**; `qwen3.5:4b` (`100% GPU`) & `gemma4:e2b-it-qat` (`100% GPU`) live smoke PASS; 9/9 import contracts KEPT. Ready for owner sign-off. | |
| gate-2b: Knowledge index and Ask | 2026-12-29 | `bc7dcc4` | | | | Live RAG eval ran in `mode=live` against real Postgres + `bge-m3` + `qwen3.5:4b` (**0 invalid citations**, **100.0% out-of-scope rejection**); `make test-db` 503/503 PASS. Awaiting owner's first vault notes/books to verify live `recall@5 >= 0.80`. | |
| gate-2c: Library | 2026-12-29 | `bc7dcc4` | | | | `make simulate-2c` **47/47 PASS** on live `techradar-parser` (300-page PDF parts 55–57s `<120s`, `--network none`); `techradar-bot` live & owner-only (`7249289392`). Awaiting owner real book + lecture video drop check. | |
| gate-3: Briefing, practice, exam alerts | 2026-12-29 | `bc7dcc4` | | | | `changedetection` `(healthy)` & 100% Squid-only (direct `1.1.1.1:443` unreachable, non-allowlisted blocked `403`); `make test-db` 503/503 PASS; `load_fsrs_params` wired (PR #22). Awaiting owner 50-MCQ check & live retention run. | |
| gate-4: Web app v1 | 2026-12-29 | `bc7dcc4` | | | | Live Tailscale Serve HTTPS **https://jarvis.tail3f5210.ts.net** verified: **16/16** routes `HTTP/2 200`; `SEC-27` (`403`), `SEC-28` (CSP nonces + HSTS + inert Markdown/KaTeX), `SEC-29` CSRF (`403`), `SEC-51` foreign `Host` (`400`), `SEC-57` multipart (`415`); **10/10 Playwright + Axe E2E PASS** with **0** critical/serious Axe violations live on `https://jarvis.tail3f5210.ts.net` (PR #25); `techradar-web` Trivy **0 HIGH / 0 CRITICAL**. | |
| gate-5: Planner, progress, reliability | | | | | | NOT PASSED. `make gate-5` chained to `gate-4`; `0600` atomic `backup.sh` + `backup.json` & read-only compose mounts landed (`b883c26`); `restore_test.sh` RESTORE OK (95 tables); planner/ops/catch-up db tests pass inside `make test-db` 500/500 on TUF (`68cf44f`). Waiting: live +90 revisions & 30-hour catch-up soak test, nmap LAN check. | |
| gate-6: Voice Coach and English | 2026-12-29 | `bc7dcc4` | | | | `voice-worker` & `languagetool` `(healthy)` on internal `tools` network (zero internet verified); **178/178** voice/voice_live/MCP tests PASS; `make test-db` 503/503 PASS. Awaiting live downloaded Whisper/wav2vec2/Kokoro audio evals & 24h retention check. | |
| gate-7: Understanding and World | 2026-12-29 | `bc7dcc4` | | | | `searxng` `(healthy)` & 100% Squid-only (direct `1.1.1.1:443` unreachable, non-allowlisted blocked `403`, PR #24); `make test-db` 503/503 PASS. Awaiting owner domain approvals in `infra/squid/allowlist.txt`. | |
| gate-8: Exams | 2026-12-29 | `bc7dcc4` | | | | Contract 8 KEPT; `changedetection` `(healthy)` via Squid; `make test-db` 503/503 PASS. Awaiting official exam host approvals. | |
| gate-9: Study smarter and live voice | 2026-12-29 | `bc7dcc4` | | | | `voice-live` (`127.0.0.1:7860`) & `ollama-guard` (`127.0.0.1:11435`) `(healthy)`, foreign `Host` -> **`400`** (`SEC-51`), localhost `/healthz` -> `200`; Tailscale ACL `40000-40100/udp` configured; **4/4** `/voice/live` Playwright E2E PASS (incl. zero mic requests on idle/non-voice pages). Awaiting `nmap -sU` LAN check. | |
| gate-10: Models admin and tech extras | 2026-12-29 | `bc7dcc4` | | | | `gpu-stats` `(healthy)` reporting live RTX 3060 telemetry; `ollama` running `qwen3.5:4b` & `gemma4:e2b-it-qat` at **`100% GPU`**; `/api/models/status` & `/api/models/registry` live `200`; `make pull-approved DRY=1` PASS; FastMCP read-only tests PASS. | |
| gate-11: Feedback and self-improvement | 2026-12-29 | `bc7dcc4` | | | | `O_NOFOLLOW` vault snapshots, FSRS-6 optimizer + `load_fsrs_params` (PR #22), `make test-db` 503/503 PASS. Awaiting live model-switch regression check. | |
| gate-12: Jarvis (last gate) | 2026-12-29 | `bc7dcc4` | | | | `api-voice` (UDS only), `jarvis`, `voice-live`, `ollama-guard` all `(healthy)`; Contract 9 KEPT; `SEC-50`/`SEC-56` verified; live Telegram bot + alerter + heartbeat active. Awaiting owner 68-control sign-off & promotion to `main`. | |

## Gate 2c: Library

**What it checks** (`make gate-2c`, Phase 2c Task 11; SEC-15, SEC-20, SEC-43, SEC-44, SEC-54, SEC-57, and every earlier control again):

1. All of `gate-2b`, so gates 1, 2 and 2b run first, unchanged (a test keeps every gate-2b step inside gate-2c).
2. `lint-imports`; the library, intake, night-window, ops, parser, pipeline and eval tests, plus the exact `doc_id` scope test (`tests/rag/test_retrieve_scope.py`, which replaced the deleted `test_scoped_ask.py`).
3. The `db` tests of the library, intake, parser, RAG and evals, and the `slow` tests (Docling page budgets, pixel rebuild, the local run of the simulation).
4. `make rag-eval` (run by gate-2b) now includes the book evals: recall@5 of each book's own questions, scoped to that book, at least 0.80. When no real models or database are reachable it falls back to the mock evaluator and prints a `WAITING: internet stage` line: that run does not count.
5. `make simulate-2c` (`security/simulate/phase2c.sh`): hostile library files through a temp copy of the inbox intake and the parser's own job loop (Intake Gateway plus the sandboxed parse), inside the parser image with `--network none`, read-only root, no capabilities. Expected results:

   | File | Expected |
   |---|---|
   | `control.docx` (clean) | taken, gateway pass (the gateway does not refuse everything) |
   | `zip_bomb.docx` (250 MB of zeros) | taken, gateway reject: inflates past 200 MB |
   | `ratio_bomb.docx` (ratio about 1000) | taken, gateway reject: compression ratio over 100 |
   | `macro.docx` (`vbaProject.bin`) | taken, gateway quarantine, held 0400 |
   | `entity_bomb.epub` (billion laughs) | taken, gateway reject: `xml_entities` |
   | `playlist.mp4` (M3U) | inbox reject (unsupported type), owner told why |
   | `ftyp_playlist.mp4` (MP4 header, playlist inside) | taken, gateway reject: playlist marker |
   | `pdf_with_js.pdf` | taken, gateway quarantine, held 0400 |
   | `oversized.pdf` (sparse, 301 MB) | inbox reject (too large); written straight into originals: gateway reject at the size step |
   | symlinks in the inbox (file and folder) | skipped, left in place, target untouched; a link in originals: reject |
   | `big_300_pages.pdf` | taken, probe sees 300 pages and 10 chapters; parts 1-25 and 276-300 parse inside 120 s with page markers |

   Then it checks nothing escaped: the job spool is empty, results only, quarantine holds exactly the quarantined files, no media written, no links but the planted ones, no files outside the temp folders, the canary outside the inbox unchanged, and inside the container only `lo`, no route out, no DNS, read-only root. Antivirus answers "clean" in this run (ClamAV is checked by `simulate-2`). Any unexpected result exits non-zero.
6. The compose policy test, the Falco rule and name tests, and the gate wiring test (`tests/security/test_gate_2c.py`: no missing test files, parser timeout still 120 s).

**How to run it** (on the TUF, as the owner, not root, with the images built):

```bash
make gate-2c            # the whole chain, gates 1 to 2c
make simulate-2c        # only the attack simulation (needs the techradar-parser image)
make fixtures-2c        # writes tests/fixtures/library/big_300_pages.pdf (git-ignored)
```

`TR_SIM_PYTHON=.venv/bin/python bash security/simulate/phase2c.sh` runs the same simulation with the repo's Python on any machine (LOCAL MODE: no sandbox checks, no Docling parts). It is a development check only; never sign the gate on it.

**WAITING: internet stage** (printed by the gate; not passed until done):

- Telegram: the Ready message, quarantine notices and the two-step release in the real bot.
- Real models: chapter summaries, the book evals at recall@5 >= 0.80 and `rag-eval` in live mode (the report's `mode` must be `live`).
- Starter-pack downloads through Squid (owner adds the URLs, checked in a browser).

**Owner steps** (plan Task 11 step 2): drop one book you own and one lecture video into the Library folder on the Mac. Expected: the book's Ready message arrives and its chapter summaries appear in Obsidian; a reply to the Ready message answers from that book with page numbers; the video waits as `awaiting_transcription` until phase 6. The plan's "restart `worker-bulk` after 3 parts, no part processed twice" check runs against the real stack only after the owner approves it; until then it is covered by the `db` tests in `tests/library/test_jobs.py` (resume after restart). Sign the row above only when every item here has passed.
