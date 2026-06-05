#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="${APP_DIR}/.venv"

if ! python3 -m venv "${VENV_DIR}"; then
  cat <<'EOF'

Could not create the virtual environment.

On Ubuntu/Debian, install Python venv support first:

  sudo apt update
  sudo apt install python3-full python3.12-venv python3-pip

Then run this script again:

  bash vieneu_tts_app/setup_sdk.sh

EOF
  exit 1
fi

"${VENV_DIR}/bin/python" -m pip install --upgrade pip
"${VENV_DIR}/bin/python" -m pip install -r "${APP_DIR}/requirements.txt"

cat <<EOF

VieNeu SDK installed in:
  ${VENV_DIR}

Run the app with:
  ${VENV_DIR}/bin/python ${APP_DIR}/server.py --host 127.0.0.1 --port 8787

EOF
