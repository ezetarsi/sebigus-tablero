#!/bin/bash
# ⛔ OBSOLETO desde el 2026-09-01: el tablero se mudo al server de Azure.
# Este script desplegaba al server de testing (192.168.30.85), que quedo
# DESHABILITADO. Desplegar con el te deja los cambios en una maquina muerta.
# El destino nuevo es /opt/tickets en 191.239.245.105 (usuario tickets,
# servicio systemd 'tickets'). Ver DEV-0461.
echo "desplegar.sh esta OBSOLETO: el tablero vive en https://tickets.sebigus.com.ar"
echo "El destino viejo (192.168.30.85) esta deshabilitado. Ver DEV-0461."
exit 1

# Deploy de SebiDev desde Windows (correr en Git Bash, NO en PowerShell:
# el pipe binario de PowerShell corrompe el tar — lección de SebiFood).
# Camino probado: tar a ARCHIVO + scp + extraer remoto + arrancar.sh.
#
# NUNCA se manda data/ : en el server vive la base real (tickets, usuarios).
set -e
cd "$(dirname "$0")"

ARCHIVO="$(mktemp -t sebidev-XXXX).tar.gz"
tar -czf "$ARCHIVO" app contextos requirements.txt arrancar.sh tunel.sh centinela.py README.md INSTRUCCIONES-AGENTES.md
scp -q "$ARCHIVO" sebigus-sv@192.168.30.85:/home/sebigus-sv/tickets/deploy.tar.gz
rm -f "$ARCHIVO"
ssh sebigus-sv@192.168.30.85 '
  cd /home/sebigus-sv/tickets &&
  tar -xzf deploy.tar.gz && rm deploy.tar.gz &&
  chmod +x arrancar.sh tunel.sh &&
  ./arrancar.sh
'
sleep 2
if curl -s -o /dev/null -w "%{http_code}" http://192.168.30.85:8098/ | grep -q 200; then
  echo "✔ Desplegado y respondiendo en http://192.168.30.85:8098"
else
  echo "✘ Desplegado pero NO responde — mirar: ssh sebigus-sv@192.168.30.85 tail -30 /home/sebigus-sv/tickets/tickets.log"
  exit 1
fi
