#!/bin/bash
# Levanta la sonda de servidor del tablero. Mismo patrón que arrancar.sh:
# sin systemd (no hay sudo sin clave), persistencia por @reboot en el crontab.
# Es un REINICIO: baja la que esté corriendo antes de levantar.
cd /home/sebigus-sv/tickets

# El patron tiene que ser subcadena del argv REAL. Antes decia
# "tickets/sonda.py" y el proceso se lanza como "./venv/bin/python
# sonda.py": nunca matcheaba, asi que el "reinicio" solo sumaba sondas.
PATRON="venv/bin/python sonda.py"
VIEJOS=$(pgrep -u "$USER" -f "$PATRON" || true)
if [ -n "$VIEJOS" ]; then
  echo "$(date '+%F %T') arrancar-sonda: bajando $VIEJOS" >> sonda.log
  kill $VIEJOS 2>/dev/null
  for i in $(seq 1 20); do
    pgrep -u "$USER" -f "$PATRON" >/dev/null || break
    sleep 0.5
  done
  RESTOS=$(pgrep -u "$USER" -f "$PATRON" || true)
  [ -n "$RESTOS" ] && kill -9 $RESTOS 2>/dev/null
fi

# La clave sale de la MISMA base del tablero: nada de credenciales duplicadas
# en archivos sueltos. Si la sonda corre en otra máquina, se pasa por entorno.
if [ -z "$SONDA_CLAVE" ]; then
  export SONDA_CLAVE=$(./venv/bin/python -c "import sqlite3;print(sqlite3.connect('data/tickets.db').execute(\"select valor from config where clave='api_key'\").fetchone()[0])")
fi
# Config PROPIA DE ESTA MAQUINA, sobre todo SONDA_REINICIABLES (la lista blanca
# de lo que este host autoriza reiniciar). Va en un archivo y no en la linea del
# crontab por dos motivos: sobrevive al reboot -y el primer reboot exitoso es
# justo cuando se perderia-, y deja la decision de "que se puede reiniciar aca"
# en la maquina, escrita, revisable y versionable aparte del tablero.
[ -f sonda.env ] && . ./sonda.env

export SEBIDEV_BASE="${SEBIDEV_BASE:-http://127.0.0.1:8098}"
export SONDA_INTERVALO="${SONDA_INTERVALO:-15}"

echo "$(date '+%F %T') arrancar-sonda: levantando" >> sonda.log
nohup ./venv/bin/python sonda.py >> sonda.log 2>&1 &
sleep 1
echo "$(date '+%F %T') arrancar-sonda: sondas vivas: $(pgrep -u "$USER" -fc "$PATRON")" >> sonda.log
