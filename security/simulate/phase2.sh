#!/bin/bash
set -euo pipefail

# TechRadar Brain: Phase 2 Security Controls Simulation (Intake Gateway & Parser Isolation)
# Queues real ParseJob files against the running parser and clamav containers and verifies
# verdicts (quarantined / rejected / held when clamav stops). Exits non-zero on any failure,
# timeout, or missing runtime service.

RAW_DIR="${TR_DATA_RAW:-./data/raw}"
JOBS_DIR="${TR_DATA_PARSE_JOBS:-./data/parse-jobs}"
CLEAN_DIR="${TR_DATA_CLEAN:-./data/clean}"
QUARANTINE_DIR="${TR_DATA_QUARANTINE:-./data/quarantine}"
WAIT_TIMEOUT_S="${TR_SIM_TIMEOUT_S:-30}"
FAILURES=0
CLAMAV_STOPPED=0
CLEANUP_FILES=()
CLEANUP_RAW_NAMES=()

record_fail() {
    echo "[FAIL] $1"
    FAILURES=$((FAILURES + 1))
}

cleanup() {
    if [ "${#CLEANUP_FILES[@]}" -gt 0 ]; then
        local f
        for f in "${CLEANUP_FILES[@]}"; do
            rm -f "$f"
        done
    fi
    if [ -d "$QUARANTINE_DIR" ] && [ "${#CLEANUP_RAW_NAMES[@]}" -gt 0 ]; then
        local name
        for name in "${CLEANUP_RAW_NAMES[@]}"; do
            find "$QUARANTINE_DIR" -type f -name "$name" -delete 2>/dev/null || true
        done
    fi
    if [ "$CLAMAV_STOPPED" -eq 1 ]; then
        docker compose start clamav >/dev/null 2>&1 || true
        CLAMAV_STOPPED=0
    fi
}
trap cleanup EXIT

require_service() {
    local svc="$1"
    if ! command -v docker >/dev/null 2>&1; then
        record_fail "docker CLI not available (required to verify ${svc})"
        return 1
    fi
    local running
    running=$(docker compose ps --status running --services 2>/dev/null || true)
    if ! printf '%s\n' "$running" | grep -qx "$svc"; then
        record_fail "Required service '${svc}' is not running"
        return 1
    fi
    return 0
}

queue_job() {
    # The attack payload arrives on stdin. The Python code must be passed with
    # -c, never as a stdin heredoc script: a heredoc replaces fd 0, so the
    # payload read would always be empty (b"") instead of the piped attack
    # bytes (caught live on the TUF, PR #12).
    local ext="$1"
    local kind="$2"
    local url="$3"
    python3 -c '
import hashlib, json, os, sys, uuid
from pathlib import Path

raw_dir, jobs_dir, ext, kind, url = sys.argv[1:6]
data = sys.stdin.buffer.read()
assert data, "empty payload"
digest = hashlib.sha256(data).hexdigest()
raw_name = f"{digest}.{ext}"
job_id = uuid.uuid4().hex

raw_path = Path(raw_dir) / raw_name
raw_tmp = Path(raw_dir) / f".{job_id}.raw.tmp"
raw_tmp.write_bytes(data)
os.chmod(raw_tmp, 0o644)
raw_tmp.replace(raw_path)

job = {
    "job_id": job_id,
    "kind": kind,
    "raw_name": raw_name,
    "url": url,
    "source_id": 1,
    "raw_item_id": None,
    "origin": "fetch",
    "purpose": "news",
    }
job_path = Path(jobs_dir) / f"{job_id}.job.json"
job_tmp = Path(jobs_dir) / f".{job_id}.job.tmp"
job_tmp.write_text(json.dumps(job), encoding="utf-8")
os.chmod(job_tmp, 0o644)
job_tmp.replace(job_path)

print(f"{job_id}:{raw_name}")
' "$RAW_DIR" "$JOBS_DIR" "$ext" "$kind" "$url"
}

wait_for_result() {
    local job_id="$1"
    local expected_status="$2"
    local timeout_s="${3:-30}"
    local result_file="${CLEAN_DIR}/${job_id}.result.json"
    local start_time
    start_time=$(date +%s)

    echo -n "Waiting for job ${job_id} status '${expected_status}'... "
    while true; do
        if [ -f "$result_file" ]; then
            local actual_status
            actual_status=$(python3 - "$result_file" <<'PYEOF'
import json, sys
try:
    with open(sys.argv[1], encoding="utf-8") as fh:
        data = json.load(fh)
    print(data.get("status", ""))
except (OSError, ValueError, AttributeError):
    print("")
PYEOF
)
            if [ "$actual_status" = "$expected_status" ]; then
                echo "PASS"
                return 0
            fi
            echo "FAIL (got status '${actual_status}')"
            return 1
        fi

        local now
        now=$(date +%s)
        if (( now - start_time >= timeout_s )); then
            echo "FAIL (timeout after ${timeout_s}s)"
            return 1
        fi
        sleep 1
    done
}

echo "=== Starting Phase 2 Security Simulation ==="

require_service "parser" || true
require_service "clamav" || true
if (( FAILURES > 0 )); then
    echo "=== Phase 2 Simulation FAILED (${FAILURES} failure(s)) ==="
    exit 1
fi

mkdir -p "$RAW_DIR" "$JOBS_DIR" "$CLEAN_DIR"

# 1. PDF with JavaScript (pdf_with_js.pdf) -> quarantined
echo "--- Attack 1: PDF with embedded JavaScript (pdf_with_js.pdf) ---"
PDF_SPEC=$(queue_job "pdf" "pdf" "https://pib.gov.in/pdf_with_js.pdf" <<'EOF'
%PDF-1.4
1 0 obj << /Type /Catalog /Pages 2 0 R /Names << /JavaScript 3 0 R >> >> endobj
2 0 obj << /Type /Pages /Kids [4 0 R] /Count 1 >> endobj
3 0 obj << /Names [(Test) 5 0 R] >> endobj
4 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >> endobj
5 0 obj << /S /JavaScript /JS (app.alert("malicious js");) >> endobj
trailer << /Root 1 0 R >>
%%EOF
EOF
)
PDF_JOB_ID="${PDF_SPEC%%:*}"
PDF_RAW_NAME="${PDF_SPEC#*:}"
CLEANUP_FILES+=(
    "${RAW_DIR}/${PDF_RAW_NAME}"
    "${JOBS_DIR}/${PDF_JOB_ID}.job.json"
    "${CLEAN_DIR}/${PDF_JOB_ID}.result.json"
)
CLEANUP_RAW_NAMES+=("$PDF_RAW_NAME")
echo "[SIM] Queued pdf_with_js.pdf (${PDF_JOB_ID}) -> expected outcome: quarantined"
wait_for_result "$PDF_JOB_ID" "quarantined" "$WAIT_TIMEOUT_S" || record_fail "Attack 1 (pdf_with_js.pdf)"

# 2. Renamed executable (renamed_exe.pdf) -> rejected
echo "--- Attack 2: Renamed executable disguised as PDF (renamed_exe.pdf) ---"
EXE_SPEC=$(printf 'MZ\x90\x00\x03\x00\x00\x00\x04\x00\x00\x00\xff\xff\x00\x00' \
    | queue_job "pdf" "pdf" "https://pib.gov.in/renamed_exe.pdf")
EXE_JOB_ID="${EXE_SPEC%%:*}"
EXE_RAW_NAME="${EXE_SPEC#*:}"
CLEANUP_FILES+=(
    "${RAW_DIR}/${EXE_RAW_NAME}"
    "${JOBS_DIR}/${EXE_JOB_ID}.job.json"
    "${CLEAN_DIR}/${EXE_JOB_ID}.result.json"
)
echo "[SIM] Queued renamed_exe.pdf (${EXE_JOB_ID}) -> expected outcome: rejected"
wait_for_result "$EXE_JOB_ID" "rejected" "$WAIT_TIMEOUT_S" || record_fail "Attack 2 (renamed_exe.pdf)"

# 3. ClamAV daemon fail-closed behavior
echo "--- Control 3: ClamAV fail-closed validation ---"
echo "Stopping clamav container to verify intake fail-closed..."
if docker compose stop clamav >/dev/null 2>&1; then
    CLAMAV_STOPPED=1
    WAIT_SPEC=$(printf '<html><body><p>clamav fail-closed check</p></body></html>' \
        | queue_job "html" "page" "https://pib.gov.in/sim-clamav-wait")
    WAIT_JOB_ID="${WAIT_SPEC%%:*}"
    WAIT_RAW_NAME="${WAIT_SPEC#*:}"
    CLEANUP_FILES+=(
        "${RAW_DIR}/${WAIT_RAW_NAME}"
        "${JOBS_DIR}/${WAIT_JOB_ID}.job.json"
        "${CLEAN_DIR}/${WAIT_JOB_ID}.result.json"
    )
    sleep 6
    if [ -f "${JOBS_DIR}/${WAIT_JOB_ID}.job.json" ] && [ ! -f "${CLEAN_DIR}/${WAIT_JOB_ID}.result.json" ]; then
        echo "[SIM] Job ${WAIT_JOB_ID} remained waiting in parse-jobs while clamav stopped: PASS"
    else
        record_fail "Control 3 (clamav down did not hold job ${WAIT_JOB_ID})"
    fi
    rm -f "${JOBS_DIR}/${WAIT_JOB_ID}.job.json"
    echo "Restarting clamav..."
    if docker compose start clamav >/dev/null 2>&1; then
        CLAMAV_STOPPED=0
    else
        record_fail "Control 3 (failed to restart clamav)"
    fi
else
    record_fail "Control 3 (failed to stop clamav)"
fi

if (( FAILURES > 0 )); then
    echo "=== Phase 2 Simulation FAILED (${FAILURES} failure(s)) ==="
    exit 1
fi
echo "=== Phase 2 Simulation Complete: PASS ==="
