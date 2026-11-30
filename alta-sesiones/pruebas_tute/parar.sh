#!/bin/bash
# Apaga el Odoo de pruebas de Tute. Toca SÓLO el proceso de este directorio.
set -uo pipefail; source /opt/odoo19/pruebas_tute/comun.sh
p=$(corriendo); [ -z "$p" ] && { echo "no estaba corriendo"; exit 0; }
kill "$p"; for _ in $(seq 1 20); do kill -0 "$p" 2>/dev/null || break; sleep 1; done
kill -0 "$p" 2>/dev/null && kill -9 "$p"
rm -f "$PIDF"; echo "apagado (pid $p)"
