#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPOSITORY_ROOT="$(cd -- "${SCRIPT_DIR}/../.." && pwd)"

if [[ "$(uname -s)" != "Linux" ]]; then
    echo "This script is intended for Linux." >&2
    exit 1
fi
if [[ "$(uname -m)" != "x86_64" ]]; then
    echo "The locked Linux development environment requires x86_64." >&2
    exit 1
fi

if ! command -v uv >/dev/null 2>&1; then
    echo "uv was not found. Install the version specified in pyproject.toml first." >&2
    exit 1
fi

if [[ $# -gt 0 ]]; then
    export UV_PROJECT_ENVIRONMENT="$1"
fi

cd "${REPOSITORY_ROOT}"
uv sync --locked --managed-python --system-certs
uv run --no-sync python scripts/development/runtime/check_java.py
echo "[SenoQuant] Development environment is ready."
