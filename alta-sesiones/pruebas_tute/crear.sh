#!/bin/bash
# Arma (una vez) el Odoo de pruebas de Tute: base tute_test copiada de odoo_test, neutralizada,
# su clon de ettt y su filestore. Corre en testing como sebigus-sv. Lo corrió la sesión Tablero.
set -euo pipefail
D=/opt/odoo19/pruebas_tute; BASE=tute_test
[ -e "$D/odoo.conf" ] && { echo "ya existe $D/odoo.conf: no lo rearmo"; exit 1; }
psql -lqt | cut -d'|' -f1 | grep -qw "$BASE" && { echo "ya existe la base $BASE: FRENO"; exit 1; }
ss -ltn | grep -q ":8091 " && { echo "el 8091 está ocupado: FRENO"; exit 1; }
mkdir -p "$D"/{data/filestore,logs,tmp}; chmod 700 "$D/tmp"
cp /tmp/pruebas_tute/*.sh /tmp/pruebas_tute/*.sql /tmp/pruebas_tute/LEEME.md "$D/"; chmod +x "$D"/*.sh

echo "=== 1. odoo.conf"
umask 077
cat > "$D/odoo.conf" <<CONF
[options]
; Odoo de PRUEBAS de las sesiones de Tute (Matías Oviedo). Separado a propósito del Odoo 19
; de testing (8079, odoo_test), que es la base del circuito de revisiones: otro puerto, otra
; base, otro filestore y otro clon de ettt. Copiado del molde de pruebas_hr_tito (8089).
db_host = False
db_port = False
db_user = sebigus-sv
admin_passwd = $(openssl rand -hex 24)
addons_path = /opt/odoo19/odoo/addons,$D/ettt,/opt/odoo19/custom_addons
data_dir = $D/data
http_port = 8091
workers = 0
max_cron_threads = 0
proxy_mode = False
list_db = False
dbfilter = ^$BASE\$
db_name = $BASE
log_level = info
logfile = $D/odoo.log
CONF
umask 022

echo "=== 2. clon de ettt desde GitHub (main)"
git clone -q git@github.com:ezetarsi/ettt.git "$D/ettt"
git -C "$D/ettt" log -1 --format='   main = %h %s' | cut -c1-120

echo "=== 3. copia de odoo_test"
pg_dump -Fc -Z3 -d odoo_test --exclude-table=base_cache_signaling --exclude-table=base_registry_signaling -f "$D/tmp/odoo_test.dump"
createdb "$BASE"
pg_restore -j4 --no-owner -d "$BASE" "$D/tmp/odoo_test.dump"
rm -f "$D/tmp/odoo_test.dump"
echo "   tablas: $(psql -d $BASE -tAc "select count(*) from pg_tables where schemaname='public'")"

echo "=== 4. filestore (enlaces duros: no ocupa lugar y Odoo nunca reescribe un archivo)"
cp -al /opt/odoo19/data/filestore/odoo_test "$D/data/filestore/$BASE"
du -sh --apparent-size "$D/data/filestore/$BASE" | cut -f1 | sed 's/^/   /'

echo "=== 5. neutralización: lo propio primero, después la oficial"
psql -d "$BASE" -q -f "$D/neutralizar_complemento.sql"
/opt/odoo19/venv/bin/python /opt/odoo19/odoo/odoo-bin neutralize -c "$D/odoo.conf" -d "$BASE" 2>&1 | tail -2
psql -d "$BASE" -q -c "INSERT INTO ir_config_parameter (key,value,create_date,write_date) VALUES ('wms_erp.cerrar_digip','true',now(),now()) ON CONFLICT (key) DO UPDATE SET value='true'"

echo "=== 6. verificación"
psql -d "$BASE" -f "$D/verificar_neutralizacion.sql" | tee "$D/logs/neutralizacion.txt" | tail -30
grep -q 'FALLAS=0' "$D/logs/neutralizacion.txt" || { echo "LA NEUTRALIZACIÓN FALLÓ: no se levanta"; exit 1; }

echo "=== 7. arranque"
"$D/arrancar.sh"
rm -rf /tmp/pruebas_tute
