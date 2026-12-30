#!/bin/bash
set -euo pipefail

if [[ "$(uname -m)" != arm64 ]]; then
    echo 'SenoQuant requires native Apple Silicon macOS (arm64). Intel and Rosetta are unsupported.' >&2
    exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RESOURCES_DIR="$(cd "${SCRIPT_DIR}/../Resources" && pwd)"
if [[ "${1:-}" == --smoke-test ]]; then
    exec "${RESOURCES_DIR}/post_install.sh" "${RESOURCES_DIR}" smoke
fi
# Finder launches without a terminal. Keep first-launch download progress visible.
if [[ -z "${SENOQUANT_TERMINAL:-}" && ! -t 1 ]]; then
    /usr/bin/osascript - "${SCRIPT_DIR}/launch_senoquant.sh" <<'APPLESCRIPT'
on run argv
    tell application "Terminal"
        activate
        do script "export SENOQUANT_TERMINAL=1; exec " & quoted form of (item 1 of argv)
    end tell
end run
APPLESCRIPT
    exit 0
fi

if "${RESOURCES_DIR}/post_install.sh" "${RESOURCES_DIR}" launch; then
    exit 0
else
    status=$?
    echo 'SenoQuant could not start. See ~/Library/Application Support/SenoQuant/launch.log.' >&2
    if [[ -t 0 ]]; then
        read -r -p 'Press Enter to close this window...' || true
    fi
    exit "${status}"
fi
