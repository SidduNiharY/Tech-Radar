# Security Validation Gates

One row per gate from the overview plan (`docs/superpowers/plans/2026-11-07-techradar-00-overview.md`, "Security gates"). A gate is signed only when every check in its definition has passed, with the evidence named here. Columns follow Phase 1 Task 19.

**Reset on 2026-11-12.** The rows recorded on 2026-11-08 (gates 1, 2, 2b, 2c, 3, 4 and 5 marked PASS) are withdrawn. They cited nmap scans and a received heartbeat although the Linux server did not exist yet, the `make gate-N` targets ran far less than the gate definitions, gate 4 was signed before the web UI was committed, and the rows for gates 6 to 14 named phases that are not in the plans (there are no phases 13 or 14). An audit on 2026-11-10 found the database code had never run against Postgres.

| Gate | Date | Commit | nmap LAN | nmap tailnet | Heartbeat | Notes | Signed |
|---|---|---|---|---|---|---|---|
| gate-1: Secure foundation | | | not run | not run | not set up | NOT PASSED. Verified on TUF `jarvis` through `develop` @ `68cf44f` (PRs #2–#11, 2026-12-19): **9/9** hardened repo images Trivy **0 HIGH / 0 CRIT**; `make security` + OSV (Python+npm, incl. `orjson`->`meteorjson` PR #6) **0 CVEs**; `make simulate-1` **7/7 active PASS**; `make test-egress` **8/8 PASS**; `restore_test.sh` **RESTORE OK (95 tables)**; `make test-db` **500/500 PASS** (3 `tr_bot` role tests await owner `GRANT CONNECT` + PR #12 `0017` `pg_depend` fix); `0` `0.0.0.0` host/Docker listeners; non-root `clamav` (zero `root_start` exceptions, PR #8); `0016` (`SEC-50` `jarvis_turns` revoke) & `0017_add_tr_bot_role` (PR #10); `0600` atomic `backup.sh` + `backup.json`; Squid `pinger_enable off`; Falco rules hardened. Still open: nmap from the Mac; heartbeat (Telegram stage); disk encryption skipped by owner decision (accepted risk, shows as FAIL); text-mode boot decision. | |
| gate-2: Secure ingest and vault | | | | | | NOT PASSED. Verified (`68cf44f`): Intake Gateway runs on every parser job with approved `onnxruntime`, `python-magic`, `yara-x` (PR #10); non-root `clamav` + `ClamdScanner` separate-connection `zVERSION`/`zINSTREAM` fix (PR #8, #10); `parser`, `worker`, `fetcher`, `clamav` images **0 HIGH / 0 CRIT**; `make test-db` 500/500 PASS; import contracts 9/9 KEPT; `phase2.sh` fail-closed (`c38a39f`) + `queue_job` stdin `-c` fix (PR #12). Missing: re-run `make simulate-2` on `jarvis` after PR #12, `clamav` no-network test, parser no-network runtime test, promptfoo on real models, `make guard-eval` (needs the injection model). | |
| gate-2b: Knowledge index and Ask | | | | | | NOT PASSED. Verified: RAG db tests pass inside `make test-db` 500/500 on TUF (`68cf44f`). Missing: poisoned-note tests on the server, `make rag-eval` with real models. | |
| gate-2c: Library | | | | | | NOT PASSED. `make gate-2c` and `make simulate-2c` verified on TUF `jarvis` (`68cf44f`): `make simulate-2c` 47/47 passed (300-page PDF parts parsed in 56.7s–66s, `<120s`); library db tests pass inside `make test-db` 500/500; web `library-uploads` intake wired (PR #7) and least-privilege `tr_bot` role added (PR #10, `0017` `pg_depend` fix in PR #12). Waiting on the internet stage: Telegram messages, real models (summaries, book evals), pack downloads; owner `GRANT CONNECT` for `tr_bot`; and the owner's real-material check. | |
| gate-3: Briefing, practice, exam alerts | | | | | | NOT PASSED. `make gate-3` chained to `gate-2c` with unit + db suites and WAITING lines; db tests pass inside `make test-db` 500/500 on TUF (`68cf44f`). Waiting: owner 50-MCQ check, live `changedetection` egress, live retention job run. | |
| gate-4: Web app v1 | | | | | | NOT PASSED. `make gate-4` chained to `gate-3`; API fails closed and Phase 4–12 write/upload/ticket routes complete (PR #7); hardened `api` + standalone Next.js 16.5.3 `web` containers with Tailscale/CSP nonce proxy, `SEC-28` inert Markdown/KaTeX & 14 real screens landed (PR #8, #9) — **0 HIGH / 0 CRIT** and **0** npm OSV CVEs; API db tests pass inside `make test-db` 500/500 on TUF (`68cf44f`). Waiting: Playwright security suite, OWASP ZAP baseline, axe accessibility on live containers, Tailscale Serve check. | |
| gate-5: Planner, progress, reliability | | | | | | NOT PASSED. `make gate-5` chained to `gate-4`; `0600` atomic `backup.sh` + `backup.json` & read-only compose mounts landed (`b883c26`); `restore_test.sh` RESTORE OK (95 tables); planner/ops/catch-up db tests pass inside `make test-db` 500/500 on TUF (`68cf44f`). Waiting: live +90 revisions & 30-hour catch-up soak test, nmap LAN check. | |
| gate-6: Voice Coach and English | | | | | | NOT PASSED. `make gate-6` chained to `gate-5`; voice/english db tests pass inside `make test-db` 500/500 on TUF (`68cf44f`). Waiting: live Whisper/wav2vec2/Kokoro voice evals, LanguageTool & `voice-worker` no-internet test, `check_model_files.py` on live model dir, 24h audio retention check. | |
| gate-7: Understanding and World | | | | | | NOT PASSED. `make gate-7` chained to `gate-6`; world/night db tests pass inside `make test-db` 500/500 on TUF (`68cf44f`). Waiting: live SearXNG egress via Squid, Wikipedia/World Bank allowlist approval and live fetch. | |
| gate-8: Exams | | | | | | NOT PASSED. `make gate-8` chained to `gate-7` (includes `lint-imports` Contract 8); exams db tests pass inside `make test-db` 500/500 on TUF (`68cf44f`). Waiting: sandbox runtime test for exam screenshot/PDF parsing, official exam host approvals. | |
| gate-9: Study smarter and live voice | | | | | | NOT PASSED. `make gate-9` chained to `gate-8`; group/voice_live db tests pass inside `make test-db` 500/500 on TUF (`68cf44f`). Waiting: `nmap -sU` on LAN, foreign-Host 403 probes on `voice-live` and Ollama, microphone permission check, Pipecat/`sympy` approvals. | |
| gate-10: Models admin and tech extras | | | | | | NOT PASSED. `make gate-10` chained to `gate-9`; models/digest/admin db tests pass inside `make test-db` 500/500 on TUF (`68cf44f`). Waiting: disallowed model download refusal via `make pull-approved`, live MCP write refusal, `fastmcp`/gpu-stats/domain approvals. | |
| gate-11: Feedback and self-improvement | | | | | | NOT PASSED. `make gate-11` chained to `gate-10`; `O_NOFOLLOW` vault edit snapshots + scan job and liked style examples landed (PR #7); feedback/profile db tests pass inside `make test-db` 500/500 on TUF (`68cf44f`). Waiting: live regression-case block on model switch, live injection-in-content/non-owner feedback checks, `fsrs` optimizer approval. | |
| gate-12: Jarvis (last gate) | | | | | | NOT PASSED. `make gate-12` chained to `gate-11` (includes `lint-imports` Contract 9); `SEC-50` `jarvis_turns` privilege leak closed (`9bfe333`), `SEC-56` voice ticket TTL/resurrection fixed (`6c1d868`), hardened `api-voice` + `jarvis` containers & Falco rules landed (PR #8); jarvis db tests pass inside `make test-db` 500/500 on TUF (`68cf44f`). Waiting: live voice red-team, 24h transcript purge check, owner residual-risk review and sign-off of all 68 security controls. | |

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
