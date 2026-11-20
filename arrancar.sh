#!/bin/bash
# Levanta SebiDev (tablero de tickets) en el puerto 8098.
# Mismo patrón que catálogo (8095) y preventa (8096): sin systemd a propósito
# (no hay sudo sin password), persistencia por @reboot en el crontab.
#
# Es un REINICIO, no un arranque: baja lo que esté escuchando antes de levantar.
cd /home/sebigus-sv/tickets

# Patrón exacto a propósito: en este usuario corren otros uvicorn (8095/8096)
# y un pkill genérico se los llevaría puestos.
PATRON="uvicorn app.main:app --host 0.0.0.0 --port 8098"
VIEJOS=$(pgrep -u "$USER" -f "$PATRON" || true)
if [ -n "$VIEJOS" ]; then
  echo "$(date '+%F %T') arrancar.sh: bajando $VIEJOS" >> /home/sebigus-sv/tickets/tickets.log
  kill $VIEJOS 2>/dev/null
  for i in $(seq 1 20); do
    pgrep -u "$USER" -f "$PATRON" >/dev/null || break
    sleep 0.5
  done
  RESTOS=$(pgrep -u "$USER" -f "$PATRON" || true)
  [ -n "$RESTOS" ] && kill -9 $RESTOS 2>/dev/null
fi

echo "$(date '+%F %T') arrancar.sh: levantando" >> /home/sebigus-sv/tickets/tickets.log
nohup ./venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8098 \
  >> /home/sebigus-sv/tickets/tickets.log 2>&1 &
