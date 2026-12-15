#!/usr/bin/env bash
# Prepara el entorno la primera vez y lanza la herramienta.
set -euo pipefail
dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ ! -f "$dir/.venv/.listo" ]]; then
    echo "Preparando el entorno (solo la primera vez)..."
    python3 -m venv "$dir/.venv"
    "$dir/.venv/bin/pip" install -q -r "$dir/requirements.txt"
    touch "$dir/.venv/.listo"
fi
# -E ignora PYTHONPATH: el de ROS puede colar paquetes incompatibles.
exec "$dir/.venv/bin/python" -E "$dir/telemetria.py" "$@"
