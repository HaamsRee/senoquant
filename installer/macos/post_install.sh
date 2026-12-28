#!/bin/bash
set -euo pipefail

if [[ "$(uname -m)" != arm64 ]]; then
    echo 'SenoQuant requires native Apple Silicon macOS (arm64). Intel and Rosetta are unsupported.' >&2
    exit 1
fi

RESOURCES_DIR="${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
MODE="${2:-setup}"
if [[ ! -f "${RESOURCES_DIR}/macos.txt" ]]; then
    echo "Bundled dependency manifest not found at ${RESOURCES_DIR}/macos.txt." >&2
    exit 1
fi
APP_SUPPORT="${HOME}/Library/Application Support/SenoQuant"
RUNTIME="${APP_SUPPORT}/runtime"
for path in "${APP_SUPPORT}" "${RUNTIME}" "${RUNTIME}/python" "${RUNTIME}/cache"; do
    if [[ -L "${path}" ]]; then
        echo "Refusing to use a linked SenoQuant install path: ${path}" >&2
        exit 1
    fi
done
mkdir -p "${RUNTIME}"
MARKER="${RUNTIME}/.senoquant-managed-runtime"
if [[ ! -f "${MARKER}" ]]; then
    shopt -s nullglob dotglob
    for entry in "${RUNTIME}"/*; do
        if [[ "${entry}" != "${MARKER}" && ! -f "${MARKER}" ]]; then
            echo "Refusing to reuse a directory without a SenoQuant ownership marker: ${RUNTIME}" >&2
            exit 1
        fi
    done
    touch "${MARKER}"
fi

case "${MODE}" in
    setup) LOG="${APP_SUPPORT}/post_install.log" ;;
    launch|smoke) LOG="${APP_SUPPORT}/launch.log" ;;
    *) echo "Unknown runtime mode: ${MODE}" >&2; exit 1 ;;
esac

export UV_PYTHON_INSTALL_DIR="${RUNTIME}/python"
export UV_CACHE_DIR="${RUNTIME}/cache"
export UV_PYTHON_INSTALL_BIN=0
unset SSL_CERT_FILE SSL_CERT_DIR
VERSION="$(cat "${RESOURCES_DIR}/.python-version")"
PYTHON="cpython-${VERSION}-macos-aarch64"
"${RESOURCES_DIR}/tools/uv" --no-config --system-certs run --isolated --no-project --managed-python \
    --python "${PYTHON}" python -E -s -B "${RESOURCES_DIR}/runtime_bootstrap.py" \
    "${APP_SUPPORT}" macos "${MODE}" 2>&1 | tee -a "${LOG}"
