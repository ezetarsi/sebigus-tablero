#!/bin/bash
# Pone una rama de ettt en el Odoo de pruebas de Tute, actualiza sus módulos y reinicia.
#
#   probar.sh <rama> [módulos]            -u de esos módulos (si no los pasás: los que la rama cambia contra main)
#   probar.sh <rama> [módulos] --tests    además corre las pruebas de esos módulos
#   probar.sh <rama> --instalar m1,m2     -i de módulos que todavía no están instalados
#   probar.sh --estado                    qué rama está puesta y cómo salió la última vuelta
#
# La rama sale de GitHub (origin): primero pusheás, después probás. Este clon no se edita a mano.
# Sale con 0 si quedó todo sano y con 1 si hubo ERROR, CRITICAL o una prueba que falló.
set -uo pipefail; source /opt/odoo19/pruebas_tute/comun.sh
E=$D/ESTADO
[ "${1:-}" = "--estado" ] && { cat "$E" 2>/dev/null || echo "todavía no se probó nada"; exit 0; }
RAMA="${1:?uso: probar.sh <rama> [módulos] [--tests] [--instalar m1,m2]}"; shift
MODS=""; TESTS=0; INST=""
while [ $# -gt 0 ]; do case "$1" in
  --tests) TESTS=1 ;;
  --instalar) INST="${2:?}"; shift ;;
  *) MODS="$1" ;;
esac; shift; done

exec 9>"$D/.probar.lock"
flock -n 9 || { echo "otra sesión está probando ahora mismo ($(cat "$E" 2>/dev/null | head -1)): esperá y volvé a correrlo"; exit 1; }

cd "$D/ettt"
[ -n "$(git status --porcelain)" ] && { echo "el clon $D/ettt tiene cambios a mano: no se edita acá. Pusheá a tu rama y volvé a correr."; git status --short | head; exit 1; }
git fetch -q origin "+refs/heads/$RAMA:refs/remotes/origin/$RAMA" 2>/dev/null || { echo "no encuentro la rama '$RAMA' en GitHub: ¿la pusheaste?"; exit 1; }
git fetch -q origin main
git checkout -q --detach "origin/$RAMA" || exit 1
COMMIT=$(git rev-parse --short HEAD)
ATRAS=$(git rev-list --count HEAD..origin/main)
[ "$ATRAS" -gt 0 ] && echo "ojo: tu rama está $ATRAS commits atrás de main (rebaseá con: git fetch origin && git rebase origin/main)"

if [ -z "$MODS" ]; then
  MODS=$(git diff --name-only "origin/main...HEAD" | cut -d/ -f1 | sort -u | while read -r m; do [ -f "$m/__manifest__.py" ] && echo "$m"; done | paste -sd, -)
fi
[ -z "$MODS$INST" ] && { echo "la rama no cambia ningún módulo contra main: no hay nada que actualizar"; exit 1; }

# Un -u sobre un módulo que NO está instalado no hace nada y no avisa: frenarlo.
for m in ${MODS//,/ }; do
  st=$(psql -d "$BASE" -tAc "select state from ir_module_module where name='$m'")
  [ "$st" = "installed" ] || { echo "$m no está instalado en $BASE (estado: ${st:-no existe}). Si es nuevo, va con --instalar $m"; exit 1; }
done

TS=$(date +%Y%m%d-%H%M%S); LOG=$D/logs/$TS.log; mkdir -p "$D/logs"
echo "probando $RAMA ($COMMIT) · -u ${MODS:-—} · -i ${INST:-—} · pruebas: $([ $TESTS = 1 ] && echo sí || echo no)"
printf '%s\n' "EN CURSO desde $(date '+%d/%m %H:%M'): $RAMA ($COMMIT)" > "$E"

"$D/parar.sh" >/dev/null
ARGS=(-c "$CONF" -d "$BASE" --stop-after-init --logfile "$LOG" --max-cron-threads=0)
[ -n "$MODS" ] && ARGS+=(-u "$MODS")
[ -n "$INST" ] && ARGS+=(-i "$INST")
if [ $TESTS = 1 ]; then TT=$(echo "${MODS},${INST}" | tr ',' '\n' | grep . | sed 's|^|/|' | paste -sd, -); ARGS+=(--test-enable --test-tags "$TT"); fi
"$PY" "$BIN" "${ARGS[@]}"; RC=$?
"$D/arrancar.sh" >/dev/null; ARRIBA=$?

NERR=$(grep -cE " (ERROR|CRITICAL) " "$LOG")
NFAIL=$(grep -cE "(FAIL|ERROR): test" "$LOG")
echo "  -u/-i: rc=$RC · ERROR/CRITICAL en el log: $NERR · pruebas que fallaron: $NFAIL"
[ "$NERR" -gt 0 ] && grep -E " (ERROR|CRITICAL) " "$LOG" | cut -c1-220 | head -15
[ $ARRIBA = 0 ] && echo "  Odoo arriba: http://192.168.30.85:$PUERTO" || echo "  el Odoo NO levantó: mirá $D/odoo.log"
echo "  log completo: $LOG"
OK=$([ $RC = 0 ] && [ "$NERR" = 0 ] && [ $ARRIBA = 0 ] && echo SANO || echo "CON ERRORES")
printf '%s\n' "$OK · $(date '+%d/%m %H:%M') · $RAMA ($COMMIT) · -u ${MODS:-—} · -i ${INST:-—} · log $LOG" > "$E"
echo "resultado: $OK"
[ "$OK" = SANO ]
