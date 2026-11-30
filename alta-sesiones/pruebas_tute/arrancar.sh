#!/bin/bash
# Levanta el Odoo de pruebas de Tute (8091, base tute_test). Sin sudo: corre como sebigus-sv.
set -uo pipefail; source /opt/odoo19/pruebas_tute/comun.sh
if [ -n "$(corriendo)" ]; then echo "ya está corriendo (pid $(corriendo))"; exit 0; fi
if ss -ltn | grep -q ":$PUERTO "; then echo "el $PUERTO está ocupado por otro proceso: FRENO"; exit 1; fi
cd "$D" || exit 1
nohup "$PY" "$BIN" -c "$CONF" >> "$D/server.out" 2>&1 < /dev/null 9>&- &   # 9>&-: no hereda el candado de probar.sh
echo $! > "$PIDF"
if responde; then echo "arriba: http://192.168.30.85:$PUERTO (pid $(cat "$PIDF"))"; else echo "NO contesta: mirá $D/odoo.log"; exit 1; fi
