# Lectura de producción para las sesiones de Tito

Pedido de Ezequiel (SebiDev, 14/12/2026): «lectura en PROD pero escritura no,
sigue con aprobaciones en el tablero». Mismo molde que `../lectura_prod_tute`.

Lo que hay en producción (`191.239.245.105`):

| Qué | Dónde |
|---|---|
| Usuario Linux `tito` | home `/mnt/datos/tito` (700), sin sudo, sin grupos extra |
| Su llave | `/mnt/datos/tito/.ssh/authorized_keys`, con `restrict,command="/usr/local/bin/tito-sql"` |
| sshd | `/etc/ssh/sshd_config.d/61-tito-lectura.conf`: ForceCommand, sin TTY ni reenvíos |
| El único comando | `/usr/local/bin/tito-sql` (= `tito-sql.py`) |
| Rol de Postgres `tito` | `/usr/local/lib/tito-lectura/permisos.sql` (= `permisos.sql`): SELECT sin secretos, read-only, 120 s, 4 conexiones |
| Cron | `/etc/cron.d/tito-lectura`, 04:45, vuelve a correr `permisos.sql` |

Probado el 14/12 por SSH de punta a punta (con una llave temporal que después se
sacó): lee `sale_order` y `hr_employee`; `res_users`, `ir_config_parameter.value`,
`arca_token` y `control_actividad_evento` dan *permission denied*; `DELETE` da
error aun con `set transaction read write`; `pg_read_file`, `lo_import` y
`COPY ... TO PROGRAM` rechazados; sin consola, sin sftp y el túnel `-L` no pasa
datos; `sudo` pide contraseña.

Para darlo de baja: borrar el `.conf` de sshd (y `systemctl reload ssh`), el cron,
`userdel tito` y `DROP OWNED BY tito; DROP ROLE tito;` en `odoo_prod`.
