#!/usr/bin/env bash
set -euo pipefail
FINANCIAL_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ ! -x "$FINANCIAL_DIR/.venv/bin/python" ]]; then
    echo 'Primero ejecuta ./instalar.sh'; exit 1
fi
exec "$FINANCIAL_DIR/.venv/bin/python" "$FINANCIAL_DIR/main.py" "$@"
