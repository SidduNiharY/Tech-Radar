SHELL := /bin/bash
# Portable: uv from PATH; Python as pinned in .python-version / requires-python.
UV ?= uv
UV_PYTHON ?= 3.14.5
UV_RUN := UV_PYTHON=$(UV_PYTHON) $(UV) run --no-sync
SEMGREP := $(UV) tool run --from semgrep==1.184.0 semgrep
SHELL_SCRIPTS := $(shell git ls-files '*.sh')
# Images built from this repo that Trivy scans.
IMAGES := techradar-bot techradar-migrate techradar-postgres techradar-fetcher techradar-parser techradar-worker techradar-worker-bulk techradar-api techradar-web
STAGE3_IMAGES := techradar-api-voice techradar-jarvis techradar-voice-worker techradar-gpu-stats techradar-ollama-guard techradar-voice-live

.PHONY: all lint format test test-db test-egress security security-images security-images-all simulate-1 simulate-2 simulate-2c fixtures-2c guard-eval redteam-live gate-1-mac gate-2-mac gate-2b-mac gate-2c-mac gate-3-mac gate-4-mac gate-5-mac gate-6-mac gate-7-mac gate-8-mac gate-9-mac gate-10-mac gate-11-mac gate-12-mac gate-1 gate-2 rag-eval gate-2b gate-2c gate-3 gate-4 gate-5 gate-6 gate-7 gate-8 gate-9 gate-10 gate-11 gate-12 pull-approved

all: lint test security

lint:
	$(UV_RUN) ruff check src/ tests/ scripts/
	$(UV_RUN) ruff format --check src/ tests/ scripts/

format:
	$(UV_RUN) ruff format src/ tests/ scripts/
	$(UV_RUN) ruff check --fix src/ tests/ scripts/

test:
	$(UV_RUN) pytest -v

# The db fixtures empty the test tables; never point this at real notes.
test-db:
	TR_DB_TESTS_MAY_WIPE=1 $(UV_RUN) pytest -m db tests/ -v

test-egress:
	$(UV_RUN) pytest -m egress tests/ -v

# Scanners come from scripts/install_security_tools.sh (pinned, checksummed).
security:
	$(UV_RUN) python scripts/check_deps.py
	$(UV_RUN) python scripts/check_deps.py --package-json apps/web/package.json
	$(UV_RUN) python scripts/check_mcp.py
	$(UV_RUN) python scripts/check_skills.py
	$(UV_RUN) pytest tests/security/test_compose_policy.py tests/security/test_falco_rules.py -v
	$(SEMGREP) --test security/semgrep
	$(SEMGREP) scan --error --config security/semgrep/rules.yaml src
	gitleaks git --redact --no-banner .
	osv-scanner scan source -L uv.lock
	osv-scanner scan source -L apps/web/package-lock.json
	trivy config --exit-code 1 --severity HIGH,CRITICAL --ignorefile .trivyignore.yaml .
	hadolint infra/docker/Dockerfile infra/postgres/Dockerfile apps/web/Dockerfile
	shellcheck $(SHELL_SCRIPTS)
	@echo "All security policy gates passed."

security-images:
	set -euo pipefail; mkdir -p "$(CURDIR)/.trivy-tmp"; trap 'rm -rf "$(CURDIR)/.trivy-tmp"' EXIT; for img in $(IMAGES); do TMPDIR="$(CURDIR)/.trivy-tmp" trivy image --exit-code 1 --severity HIGH,CRITICAL --ignore-unfixed "$$img"; done

security-images-all:
	set -euo pipefail; mkdir -p "$(CURDIR)/.trivy-tmp"; trap 'rm -rf "$(CURDIR)/.trivy-tmp"' EXIT; for img in $(IMAGES) $(STAGE3_IMAGES); do TMPDIR="$(CURDIR)/.trivy-tmp" trivy image --exit-code 1 --severity HIGH,CRITICAL --ignore-unfixed "$$img"; done

simulate-1:
	bash security/simulate/phase1.sh

# Runs anywhere (Mac or server). It is only part of gate 1: never sign a gate on it.
gate-1-mac: lint test security
	$(UV_RUN) pytest tests/hostsec -v
	bash -n infra/backup/*.sh
	bash -n infra/host/*.sh
	@echo "gate-1-mac passed. This is NOT gate 1: run make gate-1 on the server."

gate-1: lint test security test-db test-egress security-images
	$(UV_RUN) pytest tests/hostsec -v
	bash -n infra/backup/*.sh
	bash -n infra/host/*.sh
	bash infra/backup/restore_test.sh
	sudo OWNER="$$USER" bash infra/host/check_host.sh
	$(MAKE) simulate-1
	@echo "GATE 1: automated checks passed. Check tomorrow's heartbeat, run the nmap checks and sign docs/security/gates.md."

simulate-2:
	bash security/simulate/phase2.sh

guard-eval:
	$(UV_RUN) python evals/guard/eval.py

redteam-live:
	docker compose --profile test run --rm redteam

gate-2: gate-1
	$(UV_RUN) lint-imports
	$(UV_RUN) pytest tests/security/test_redteam.py -v
	$(UV_RUN) pytest tests/intake tests/parser -v
	$(UV_RUN) pytest tests/pipeline -v
	$(MAKE) guard-eval
	bash security/simulate/phase2.sh
	bash -n security/simulate/*.sh
	@echo "GATE 2: automated checks passed. Sign docs/security/gates.md."

# Owner-run only (Phase 10 Task 2, D10, D29): pulls requested tags that are on
# infra/models/approved.yaml, one y/N at a time. The app never pulls. DRY=1 only lists.
pull-approved:
	$(UV_RUN) python scripts/pull_approved.py $(if $(DRY),--dry-run,)

rag-eval:
	$(UV_RUN) python evals/rag/run.py

gate-2b: gate-2
	$(UV_RUN) pytest tests/rag tests/security/test_rag_redteam.py -v
	$(MAKE) rag-eval
	@echo "GATE 2b: automated checks passed. Sign docs/security/gates.md."

# Library attacks in the parser image (--network none), on a temp folder only.
simulate-2c:
	bash security/simulate/phase2c.sh

# The 300-page test book (git-ignored); the simulation builds its own copy.
fixtures-2c:
	$(UV_RUN) python scripts/make_big_pdf.py

# gate-2b already ran rag-eval (book evals included; see evals/rag/run.py) and
# the db tests. The internet stage is printed as WAITING, never counted as passed.
gate-2c: gate-2b
	$(UV_RUN) lint-imports
	$(UV_RUN) pytest tests/library tests/intake tests/night tests/ops tests/parser tests/pipeline tests/evals tests/rag/test_retrieve_scope.py -v
	TR_DB_TESTS_MAY_WIPE=1 $(UV_RUN) pytest -m db tests/library tests/intake tests/parser tests/rag tests/evals -v
	$(UV_RUN) pytest -m slow tests/library tests/intake tests/parser tests/security/test_gate_2c.py -v
	$(MAKE) simulate-2c
	$(UV_RUN) pytest tests/security/test_compose_policy.py tests/security/test_falco_rules.py tests/security/test_falco_names.py tests/security/test_gate_2c.py -v
	@echo "WAITING: internet stage: Telegram Ready message and notices (needs the bot online)"
	@echo "WAITING: internet stage: real chapter summaries and book-eval recall@5 >= 0.80 with real models (rag-eval above says if it ran in mock mode)"
	@echo "WAITING: internet stage: starter-pack downloads through Squid"
	@echo "WAITING: owner: real book and lecture video in the Library folder (plan Task 11 step 2)"
	@echo "GATE 2c: automated checks passed; the WAITING items above are not. Sign docs/security/gates.md only when they pass."

gate-3: gate-2c
	$(UV_RUN) pytest tests/briefing tests/practice tests/exams/test_watcher.py tests/bot tests/pipeline/test_supersede.py tests/pipeline/test_retention.py -v
	TR_DB_TESTS_MAY_WIPE=1 $(UV_RUN) pytest -m db tests/briefing tests/practice tests/bot/test_take_reply.py tests/bot/test_intake.py tests/pipeline/test_supersede.py tests/pipeline/test_retention.py -v
	@echo "WAITING: owner: 50-MCQ answer-key check (0 wrong answer keys in 50)"
	@echo "WAITING: internet stage: changedetection live egress restricted to allowlisted exam sites"
	@echo "WAITING: live stack: retention job run confirming outdated facts retire cards and MCQs"
	@echo "GATE 3: automated checks passed; the WAITING items above are not. Sign docs/security/gates.md only when every WAITING item above has passed."

gate-4: gate-3
	$(UV_RUN) pytest tests/api tests/test_tickets.py -v
	TR_DB_TESTS_MAY_WIPE=1 $(UV_RUN) pytest -m db tests/api/test_routes.py tests/api/test_tickets_route.py tests/api/test_library_security_routes.py tests/api/test_progress_route_db.py tests/test_tickets.py -v
	@echo "WAITING: live containers: Playwright security suite (CSP, raw HTML, external image blocked, identity header, cross-site POST, foreign Host, FastAPI unreachable from browser)"
	@echo "WAITING: live containers: OWASP ZAP baseline scan (0 high or medium findings)"
	@echo "WAITING: live containers: axe accessibility audit on web screens"
	@echo "WAITING: web scaffold: pnpm settings and lockfile supply-chain check"
	@echo "GATE 4: automated checks passed; the WAITING items above are not. Sign docs/security/gates.md only when every WAITING item above has passed."

gate-5: gate-4
	$(UV_RUN) pytest tests/planner tests/ops tests/e2e/test_catch_up.py -v
	TR_DB_TESTS_MAY_WIPE=1 $(UV_RUN) pytest -m db tests/planner tests/ops tests/e2e/test_catch_up.py -v
	@echo "WAITING: live stack: +90 revisions and 30-hour catch-up soak test against real scheduler"
	@echo "WAITING: owner: nmap LAN check confirming nothing new is reachable on the LAN"
	@echo "GATE 5: automated checks passed; the WAITING items above are not. Sign docs/security/gates.md only when every WAITING item above has passed."

gate-6: gate-5
	$(UV_RUN) pytest tests/voice tests/english tests/bot/test_english_bot.py tests/bot/test_voice_callbacks.py tests/bot/test_voice_intake.py -v
	TR_DB_TESTS_MAY_WIPE=1 $(UV_RUN) pytest -m db tests/voice tests/english -v
	@echo "WAITING: live models: Whisper/wav2vec2/Kokoro voice evals (filler recall >= 0.90, phoneme flag rate <= 10%)"
	@echo "WAITING: live containers: LanguageTool and voice-worker runtime no-internet test"
	@echo "WAITING: live models: scripts/check_model_files.py against downloaded voice model directory (no pickle files)"
	@echo "WAITING: live stack: audio retention check (no audio older than 24 h unless kept)"
	@echo "GATE 6: automated checks passed; the WAITING items above are not. Sign docs/security/gates.md only when every WAITING item above has passed."

gate-7: gate-6
	$(UV_RUN) pytest tests/world tests/night tests/api/test_world_routes.py tests/bot/test_econ_bot.py tests/bot/test_factcheck_bot.py tests/bot/test_predict_bot.py -v
	TR_DB_TESTS_MAY_WIPE=1 $(UV_RUN) pytest -m db tests/world tests/night tests/db/test_world_tables.py tests/api/test_world_routes_db.py tests/pipeline/test_politics_db.py -v
	@echo "WAITING: internet stage: live SearXNG container egress routed exclusively through Squid"
	@echo "WAITING: internet stage: Wikipedia and World Bank allowlist approval and live fetch"
	@echo "GATE 7: automated checks passed; the WAITING items above are not. Sign docs/security/gates.md only when every WAITING item above has passed."

gate-8: gate-7
	$(UV_RUN) lint-imports
	$(UV_RUN) pytest tests/exams tests/api/test_exam_routes_unit.py tests/bot/test_callbacks_exams.py tests/bot/test_drill.py tests/bot/test_mock_intake.py -v
	TR_DB_TESTS_MAY_WIPE=1 $(UV_RUN) pytest -m db tests/exams tests/api/test_exam_routes.py -v
	@echo "WAITING: live containers: sandbox runtime test for exam screenshot and PDF parsing"
	@echo "WAITING: owner: approve official exam answer-key and topic-source hosts"
	@echo "GATE 8: automated checks passed; the WAITING items above are not. Sign docs/security/gates.md only when every WAITING item above has passed."

gate-9: gate-8
	$(UV_RUN) pytest tests/group tests/voice_live -v
	TR_DB_TESTS_MAY_WIPE=1 $(UV_RUN) pytest -m db tests/group tests/voice_live tests/voice/test_live_jobs.py -v
	@echo "WAITING: owner: nmap -sU on the LAN finds no open UDP port (voice-live UDP only on tailscale0)"
	@echo "WAITING: live containers: foreign-Host probes against voice-live and Ollama return 400"
	@echo "WAITING: live browser: microphone permission requested only on the voice screen"
	@echo "WAITING: owner: approve Pipecat and sympy deps for voice-live runtime and safe maths checks"
	@echo "GATE 9: automated checks passed; the WAITING items above are not. Sign docs/security/gates.md only when every WAITING item above has passed."

gate-10: gate-9
	$(UV_RUN) pytest tests/models tests/mcp tests/digest tests/api/test_models_admin_unit.py tests/api/test_installed_tags.py -v
	TR_DB_TESTS_MAY_WIPE=1 $(UV_RUN) pytest -m db tests/models tests/digest tests/api/test_models_admin.py -v
	@echo "WAITING: live stack: disallowed model download refused via make pull-approved / approved.yaml"
	@echo "WAITING: live MCP: MCP server write attempt refused (read-only vault access)"
	@echo "WAITING: owner: approve fastmcp, gpu-stats image, and release/trend registry domains"
	@echo "GATE 10: automated checks passed; the WAITING items above are not. Sign docs/security/gates.md only when every WAITING item above has passed."

gate-11: gate-10
	$(UV_RUN) pytest tests/feedback tests/profile tests/api/test_profile_routes_unit.py -v
	TR_DB_TESTS_MAY_WIPE=1 $(UV_RUN) pytest -m db tests/feedback tests/profile tests/db/test_feedback_tables.py tests/api/test_profile_routes.py -v
	@echo "WAITING: live models: model switch blocked when regression case fails on real models"
	@echo "WAITING: live stack: injection-in-content cannot create a rule and feedback from non-owner is ignored"
	@echo "GATE 11: automated checks passed; the WAITING items above are not. Sign docs/security/gates.md only when every WAITING item above has passed."

gate-12: gate-11
	$(UV_RUN) lint-imports
	$(UV_RUN) pytest tests/jarvis tests/api/test_jarvis_routes_unit.py -v
	TR_DB_TESTS_MAY_WIPE=1 $(UV_RUN) pytest -m db tests/jarvis tests/db/test_jarvis_tables.py tests/api/test_jarvis_routes.py -v
	@echo "WAITING: live voice red-team: commands hidden in news read aloud change nothing"
	@echo "WAITING: live voice red-team: TV saying Hey Jarvis and yes, and replayed yes, refused"
	@echo "WAITING: live stack: transcripts older than 24 h purged"
	@echo "WAITING: owner: residual-risk review and sign-off of all 68 security controls"
	@echo "GATE 12: automated checks passed; the WAITING items above are not. Sign docs/security/gates.md only when every WAITING item above has passed."

# Portable Mac-side subsets only. NEVER sign a gate on a *-mac target.
gate-2-mac: gate-1-mac
	$(UV_RUN) lint-imports
	$(UV_RUN) pytest tests/security/test_redteam.py tests/intake tests/parser tests/pipeline -v
	@echo "gate-2-mac passed. This is NOT gate 2: run make gate-2 on the server."

gate-2b-mac: gate-2-mac
	$(UV_RUN) pytest tests/rag tests/security/test_rag_redteam.py -v
	@echo "gate-2b-mac passed. This is NOT gate 2b: run make gate-2b on the server."

gate-2c-mac: gate-2b-mac
	$(UV_RUN) pytest tests/library tests/intake tests/night tests/ops tests/parser tests/pipeline tests/evals tests/rag/test_retrieve_scope.py tests/security/test_falco_names.py tests/security/test_gate_2c.py -v
	@echo "gate-2c-mac passed. This is NOT gate 2c: run make gate-2c on the server."

gate-3-mac: gate-2c-mac
	$(UV_RUN) pytest tests/briefing tests/practice tests/exams/test_watcher.py tests/bot tests/pipeline/test_supersede.py tests/pipeline/test_retention.py -v
	@echo "gate-3-mac passed. This is NOT gate 3: run make gate-3 on the server."

gate-4-mac: gate-3-mac
	$(UV_RUN) pytest tests/api tests/test_tickets.py -v
	@echo "gate-4-mac passed. This is NOT gate 4: run make gate-4 on the server."

gate-5-mac: gate-4-mac
	$(UV_RUN) pytest tests/planner tests/ops tests/e2e/test_catch_up.py -v
	@echo "gate-5-mac passed. This is NOT gate 5: run make gate-5 on the server."

gate-6-mac: gate-5-mac
	$(UV_RUN) pytest tests/voice tests/english tests/bot/test_english_bot.py tests/bot/test_voice_callbacks.py tests/bot/test_voice_intake.py -v
	@echo "gate-6-mac passed. This is NOT gate 6: run make gate-6 on the server."

gate-7-mac: gate-6-mac
	$(UV_RUN) pytest tests/world tests/night tests/api/test_world_routes.py tests/bot/test_econ_bot.py tests/bot/test_factcheck_bot.py tests/bot/test_predict_bot.py -v
	@echo "gate-7-mac passed. This is NOT gate 7: run make gate-7 on the server."

gate-8-mac: gate-7-mac
	$(UV_RUN) lint-imports
	$(UV_RUN) pytest tests/exams tests/api/test_exam_routes_unit.py tests/bot/test_callbacks_exams.py tests/bot/test_drill.py tests/bot/test_mock_intake.py -v
	@echo "gate-8-mac passed. This is NOT gate 8: run make gate-8 on the server."

gate-9-mac: gate-8-mac
	$(UV_RUN) pytest tests/group tests/voice_live -v
	@echo "gate-9-mac passed. This is NOT gate 9: run make gate-9 on the server."

gate-10-mac: gate-9-mac
	$(UV_RUN) pytest tests/models tests/mcp tests/digest tests/api/test_models_admin_unit.py tests/api/test_installed_tags.py -v
	@echo "gate-10-mac passed. This is NOT gate 10: run make gate-10 on the server."

gate-11-mac: gate-10-mac
	$(UV_RUN) pytest tests/feedback tests/profile tests/api/test_profile_routes_unit.py -v
	@echo "gate-11-mac passed. This is NOT gate 11: run make gate-11 on the server."

gate-12-mac: gate-11-mac
	$(UV_RUN) lint-imports
	$(UV_RUN) pytest tests/jarvis tests/api/test_jarvis_routes_unit.py -v
	@echo "gate-12-mac passed. This is NOT gate 12: run make gate-12 on the server."
