#!/usr/bin/env bash
# Render infra/searxng/settings.yml into data/searxng/settings.yml (mode 0600)
# substituting secrets/searxng_secret without logging or printing the secret (SEC-10).
set -euo pipefail

umask 077

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TEMPLATE_PATH="${1:-${REPO_ROOT}/infra/searxng/settings.yml}"
SECRET_PATH="${TR_SEARXNG_SECRET_FILE:-${REPO_ROOT}/secrets/searxng_secret}"
OUT_DIR="${TR_SEARXNG_DATA_DIR:-${REPO_ROOT}/data/searxng}"
OUT_PATH="${OUT_DIR}/settings.yml"

if [[ ! -f "${TEMPLATE_PATH}" || -L "${TEMPLATE_PATH}" ]]; then
    echo "error: template file missing or symlink: ${TEMPLATE_PATH}" >&2
    exit 1
fi

if [[ -L "${SECRET_PATH}" || ! -f "${SECRET_PATH}" ]]; then
    echo "error: missing or symlink secret file: ${SECRET_PATH}" >&2
    exit 1
fi

# Verify secret file has no group/other permission bits (0600 or 0400).
if stat -f '%Lp' "${SECRET_PATH}" >/dev/null 2>&1; then
    mode="$(stat -f '%Lp' "${SECRET_PATH}")"
else
    mode="$(stat -c '%a' "${SECRET_PATH}")"
fi
case "${mode}" in
    600|400) ;;
    *)
        echo "error: secret permissions too open on ${SECRET_PATH} (expected 0600 or 0400)" >&2
        exit 1
        ;;
esac

secret_val="$(tr -d '\r\n' < "${SECRET_PATH}")"
if [[ -z "${secret_val}" ]]; then
    echo "error: empty secret file: ${SECRET_PATH}" >&2
    exit 1
fi
if [[ "${secret_val}" == *'"'* || "${secret_val}" == *'\'* ]]; then
    echo "error: searxng_secret must not contain double quotes or backslashes" >&2
    exit 1
fi

mkdir -p "${OUT_DIR}"
chmod 0700 "${OUT_DIR}"

tmp_out="${OUT_PATH}.tmp.$$"
trap 'rm -f "${tmp_out}"' EXIT

while IFS= read -r line || [[ -n "${line}" ]]; do
    printf '%s\n' "${line//@@SECRET@@/${secret_val}}"
done < "${TEMPLATE_PATH}" > "${tmp_out}"

chmod 0600 "${tmp_out}"
mv "${tmp_out}" "${OUT_PATH}"
trap - EXIT
