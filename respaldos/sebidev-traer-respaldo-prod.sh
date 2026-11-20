#!/bin/bash
# Se trae a TESTING una copia diaria de la base de produccion, SIN SUELDOS.
#
# Por que existe (06/11, pedido de Ezequiel): los respaldos de la v19 se hacen
# todos en /mnt/datos/respaldos del server de produccion y la unica copia
# afuera de esa maquina son los snapshots de Azure. Si se pierde ese disco, se
# pierden con el. Esto deja una copia en otra maquina, en otro lugar fisico.
#
# NO se copian los dumps que ya existen alla: esos traen la liquidacion de
# sueldos adentro. Produccion genera uno nuevo con las tablas de sueldos
# vacias (`dump-sin-sueldos` del comando forzado) y ese es el que viaja.
#
# Tampoco se copian los adjuntos (5 GB por dia): son lo que menos cambia y no
# entran comodos en el disco de testing. Quedan en produccion con Azure.
#
# Corre por cron, una vez por dia, como sebigus-sv.
set -u

ORIGEN="admin@191.239.245.105"
LLAVE="/home/sebigus-sv/.ssh/id_ed25519_copiaprod"
DESTINO="/home/sebigus-sv/respaldos-prod"
RETENER=7                     # cuantas copias diarias se guardan
MINIMO=$((300 * 1024 * 1024)) # un dump sano pesa ~530 MB; menos de 300 es basura

mkdir -p "$DESTINO"
sello="$(date -u +%Y%m%dT%H%M%SZ)"
tmp="$DESTINO/.parcial-$sello.dump"
final="$DESTINO/odoo_prod_sin_sueldos__$sello.dump"

echo "== $(date -u '+%F %T UTC') trayendo la base de produccion (sin sueldos)"

# A un .parcial primero: si se corta la conexion a la mitad, no queda un dump
# truncado con cara de respaldo bueno.
if ! ssh -i "$LLAVE" -o BatchMode=yes -o ConnectTimeout=30 \
        -o ServerAliveInterval=30 "$ORIGEN" dump-sin-sueldos > "$tmp" 2>"$tmp.err"; then
  echo "   FALLO al traerlo:"; sed 's/^/   /' "$tmp.err" | head -5
  rm -f "$tmp" "$tmp.err"
  exit 1
fi

peso=$(stat -c %s "$tmp" 2>/dev/null || echo 0)
if [ "$peso" -lt "$MINIMO" ]; then
  echo "   FALLO: vino cortado ($peso bytes, esperaba mas de $MINIMO). No lo guardo."
  rm -f "$tmp" "$tmp.err"
  exit 1
fi

# Que sea un dump de verdad y no un mensaje de error disfrazado: pg_restore -l
# lo lee sin restaurar nada.
if ! pg_restore -l "$tmp" > /dev/null 2>&1; then
  echo "   FALLO: el archivo no es un dump valido. No lo guardo."
  rm -f "$tmp" "$tmp.err"
  exit 1
fi

chmod 600 "$tmp"
mv -f "$tmp" "$final"
rm -f "$tmp.err"
echo "   listo: $final ($(du -h "$final" | cut -f1))"

# Retencion: se quedan las ultimas, el resto se va.
sobran=$(ls -1t "$DESTINO"/odoo_prod_sin_sueldos__*.dump 2>/dev/null | tail -n +$((RETENER + 1)))
if [ -n "$sobran" ]; then
  echo "   borro las viejas:"
  echo "$sobran" | while read -r v; do echo "      $(basename "$v")"; rm -f "$v"; done
fi

echo "   quedan $(ls -1 "$DESTINO"/odoo_prod_sin_sueldos__*.dump 2>/dev/null | wc -l) copias, $(du -sh "$DESTINO" | cut -f1) en total"
echo "   libre en el disco: $(df -h "$DESTINO" | tail -1 | awk '{print $4}')"
