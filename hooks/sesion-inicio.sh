#!/bin/bash
# Hook SessionStart — le da a cada sesión el estado real de su bandeja en el
# tablero al arrancar (DEV-0253).
#
# El hook se registra a nivel proyecto porque todas las sesiones comparten cwd,
# así que el filtro por sesión se hace acá adentro: si el session_id no está en
# sesiones.conf, sale sin decir nada.
#
# Por qué existe: el vigía de bandeja vive dentro de la sesión y muere con ella
# (reinicio de la app, cierre, caída). En cada arranque esto le recuerda
# re-armarlo y le da el estado real del tablero.
#
# CAMBIO 2026-09-15 (alta de Tito): antes esto tenía clavados adentro el
# session_id de UNA sesión concreta y la clave API en texto plano. Con dos
# personas eso no servía: los session_id los genera Claude Code por máquina, así
# que en la máquina del otro el hook salía por exit 0 PARA SIEMPRE, en silencio y
# sin un solo error. Ahora la config sale de dos archivos locales, que no se
# versionan y son propios de cada máquina.
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONF="$DIR/sesiones.conf"          # session_id -> slug, uno por línea
ENTORNO="$DIR/entorno.conf"        # BASE y CLAVE
REGISTRO="$DIR/sesion-inicio.log"

BASE="https://tickets.sebigus.com.ar"
CLAVE=""
[ -f "$ENTORNO" ] && . "$ENTORNO"

ENTRADA=$(cat)
ID=$(printf '%s' "$ENTRADA" | grep -o '"session_id"[[:space:]]*:[[:space:]]*"[^"]*"' | head -1 | sed 's/.*"\([^"]*\)"$/\1/')

# Bitácora SIEMPRE. Un descarte invisible es una pérdida silenciosa: si el hook
# nunca dispara para una sesión, acá se ve qué session_id llegó realmente. Es
# además de dónde se copia el id para cargarlo en sesiones.conf.
printf '%s | id=%s\n' "$(date '+%F %T')" "${ID:-SIN_ID}" >> "$REGISTRO" 2>/dev/null
tail -n 200 "$REGISTRO" > "$REGISTRO.tmp" 2>/dev/null && mv "$REGISTRO.tmp" "$REGISTRO" 2>/dev/null

[ -z "$ID" ] && exit 0
[ -f "$CONF" ] || exit 0
[ -z "$CLAVE" ] && exit 0

# ¿Esta sesión está declarada? Se ignoran comentarios y líneas vacías.
SLUG=$(grep -v '^[[:space:]]*#' "$CONF" 2>/dev/null \
       | awk -v id="$ID" '$1 == id { print $2; exit }')
[ -z "$SLUG" ] && exit 0          # sesión no declarada: silencio, como siempre

ESTADO=$(curl -s --max-time 4 "$BASE/api/notificaciones" -H "X-API-Key: $CLAVE" 2>/dev/null) || exit 0
[ -z "$ESTADO" ] && exit 0

APROB=$(echo "$ESTADO" | grep -o '"aprobaciones_pendientes":[0-9]*' | grep -o '[0-9]*$')
MIA=$(curl -s --max-time 4 "$BASE/api/mensajes?agente=$SLUG&pendientes=1" -H "X-API-Key: $CLAVE" 2>/dev/null | grep -c '"id"')
TICKETS=$(curl -s --max-time 4 "$BASE/api/tickets?agente=$SLUG&estado=sin_cerrar" -H "X-API-Key: $CLAVE" 2>/dev/null | grep -c '"codigo"')

TEXTO="[Arranque · tablero SebiDev · sos '${SLUG}'] Tus tickets sin cerrar: ${TICKETS:-0}. Tu bandeja sin leer: ${MIA:-0}. Aprobaciones esperando decisión: ${APROB:-0}."

# Diagnóstico además vigila la bandeja de Soporte y le pasa lo que le toca.
if [ "$SLUG" = "diagnostico" ]; then
  SOP=$(curl -s --max-time 4 "$BASE/api/mensajes?agente=soporte&pendientes=1" -H "X-API-Key: $CLAVE" 2>/dev/null | grep -c '"id"')
  TEXTO="$TEXTO Bandeja de soporte sin leer: ${SOP:-0}."
fi

TEXTO="$TEXTO

PRIMERA ACCIÓN DE ESTE TURNO — RE-ARMÁ TU VIGÍA (murió con el reinicio de la sesión), salvo que ya lo tengas corriendo: un Monitor persistente que cada 60 s consulte, con header X-API-Key, GET ${BASE}/api/mensajes?agente=${SLUG}&pendientes=1 (dedupe por id en un archivo propio) y, al detectar trabajo, lo procese según tu estatuto. Después seguí con los tickets que tengas sin cerrar."

printf '{"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":%s}}' \
  "$(printf '%s' "$TEXTO" | sed 's/\\/\\\\/g; s/"/\\"/g' | awk 'BEGIN{printf "\""} {printf "%s\\n", $0} END{printf "\""}')"
