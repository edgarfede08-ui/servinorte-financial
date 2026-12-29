#!/usr/bin/env bash
set -euo pipefail
FINANCIAL_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
FINANCIAL_PYTHON="${FINANCIAL_PYTHON:-python3}"
if [[ ! -x "$FINANCIAL_DIR/.venv/bin/python" ]]; then
    "$FINANCIAL_PYTHON" -m venv "$FINANCIAL_DIR/.venv"
fi
"$FINANCIAL_DIR/.venv/bin/python" -m pip install -r "$FINANCIAL_DIR/requirements.txt"
echo 'Instalación terminada. Ejecuta ./iniciar.sh'
