# Variables y funciones comunes del Odoo de pruebas de Tute. Se carga con «source».
D=/opt/odoo19/pruebas_tute
BASE=tute_test
PUERTO=8091
CONF=$D/odoo.conf
PY=/opt/odoo19/venv/bin/python
BIN=/opt/odoo19/odoo/odoo-bin
PIDF=$D/odoo.pid

corriendo() {   # el pid del Odoo de este directorio, o nada
  local p; p=$(cat "$PIDF" 2>/dev/null || true)
  if [ -n "$p" ] && kill -0 "$p" 2>/dev/null && tr '\0' ' ' < /proc/$p/cmdline | grep -q -- "odoo-bin -c $CONF"; then echo "$p"; return; fi
  # si el pidfile no sirve, lo busca por la línea de comando (y lo corrige)
  p=$(pgrep -u "$(id -u)" -f -- "odoo-bin -c $CONF\$" | head -1)
  if [ -n "$p" ]; then echo "$p" > "$PIDF"; echo "$p"; fi
}
responde() {    # espera hasta 120 s a que /web/login conteste 200
  for _ in $(seq 1 60); do
    [ "$(curl -s -o /dev/null -m 3 -w '%{http_code}' http://127.0.0.1:$PUERTO/web/login)" = 200 ] && return 0
    sleep 2
  done; return 1
}
