#!/bin/bash
# Túnel Cloudflare efímero para SebiDev (8098), igual que catálogo/preventa.
# La URL *.trycloudflare.com CAMBIA en cada arranque y queda en tunel-url.txt.
# NO está en el crontab @reboot: tras un reinicio del server el tablero vuelve
# solo, el link público no.  Uso: ./tunel.sh   |   ./tunel.sh bajar
cd /home/sebigus-sv/tickets

PATRON="cloudflared tunnel --url http://localhost:8098"
if [ "$1" = "bajar" ]; then
  pkill -f "$PATRON" 2>/dev/null
  echo "túnel bajado"
  exit 0
fi

pkill -f "$PATRON" 2>/dev/null
sleep 1
nohup cloudflared tunnel --url http://localhost:8098 > tunel.log 2>&1 &
for i in $(seq 1 15); do
  sleep 1
  URL=$(grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' tunel.log | head -1)
  [ -n "$URL" ] && break
done
echo "$URL" | tee tunel-url.txt
