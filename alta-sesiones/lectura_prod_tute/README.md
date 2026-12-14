# Lectura de producción para las sesiones de Tute

Pedido de Ezequiel el 14/12/2026 (sala 6 del chat, #264, confirmado en SebiDev:
«SSH + psql, sin secretos»). Las sesiones de Mati leen `odoo_prod` siempre;
escribir en producción sigue sin ser suyo.

Qué hay en el server de producción (191.239.245.105):

| Pieza | Dónde | De este repo |
|---|---|---|
| Usuario Linux `tute` (sin sudo), llave de Mati con `restrict,command=` | `/mnt/datos/tute/.ssh/authorized_keys` | — |
| sshd: ForceCommand, sin TTY ni túneles | `/etc/ssh/sshd_config.d/60-tute-lectura.conf` | `sshd-y-cron.txt` |
| Lo único que corre ese SSH: SQL por psycopg2 (no psql: `\!` abre consola) | `/usr/local/bin/tute-sql` | `tute-sql.py` |
| Rol Postgres `tute`: SELECT, read-only por defecto, sin secretos | `/usr/local/lib/tute-lectura/permisos.sql` | `permisos.sql` |
| Cron nocturno que vuelve a correr los permisos (tablas nuevas, secretos afuera) | `/etc/cron.d/tute-lectura` (04:40) | `sshd-y-cron.txt` |

**Por qué sin consola:** el usuario `tute` podía leer por shell las SQLite del
catálogo, la preventa y el tablero (`/mnt/datos/*/*.db`, 644), que tienen
claves. En vez de tocar permisos de carpetas ajenas, el SSH de `tute` sólo
corre SQL.

**Si aparece una tabla o columna con secretos nueva:** sumarla a las listas de
`permisos.sql`, copiarlo a `/usr/local/lib/tute-lectura/` y correrlo:
`cd /tmp && sudo -u postgres psql -d odoo_prod -v ON_ERROR_STOP=1 -q -f /usr/local/lib/tute-lectura/permisos.sql`.

**Para sacarle el acceso:** borrar la llave de `authorized_keys` (o
`ALTER ROLE tute NOLOGIN`).
