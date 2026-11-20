# SebiDev — tablero de tickets de desarrollo

Web para monitorear, medir y cuantificar el trabajo de las sesiones/agentes de
Claude: cada pedido del usuario se registra como ticket DEV, cada falla como
ticket ERR hijo, y el tablero muestra el hilo completo con estadísticas
agregadas (tokens, tiempos, intentos, agentes).

- **Local**: `C:\tickets` (convención de `C:\preventa`: carpeta propia, fuera de
  `C:\odoo19` para no caer en el tar del catálogo). No es repo git por ahora.
- **Server**: `/opt/tickets` en el server de Azure (191.239.245.105), puerto **8098** tras nginx →
  `https://tickets.sebigus.com.ar`
- **Stack**: FastAPI + SQLite (`data/tickets.db`) + frontend vanilla sin build.
  Python del server (3.12), venv propio.

## Operación

| qué | cómo |
|---|---|
| Deploy desde Windows | `tar` de `app/` + `scp` a `/tmp` del server y `install` a `/opt/tickets`, en **Git Bash** (jamás `tar \| ssh` desde PowerShell: corrompe el tar). `desplegar.sh` está **OBSOLETO** desde el 01/09: apuntaba al server viejo |
| Reiniciar el servicio | `ssh admin@191.239.245.105 sudo systemctl restart tickets` |
| Ojo al reiniciar | si hay un deploy de revisión corriendo, el ejecutor no puede reportar el resultado y la revisión queda en «aplicando». Reintenta solo y guarda el reporte en disco, pero mejor no reiniciar en el medio |
| Log | `/home/sebigus-sv/tickets/tickets.log` |
| Persistencia | entrada `@reboot` en el crontab de `sebigus-sv` (no hay systemd: no hay sudo sin clave) |
| Túnel público | `./tunel.sh` en el server (URL efímera en `tunel-url.txt`; no está en @reboot) |
| Matar a mano | nunca `pkill -f 8098` en una línea de ssh (se mata a sí mismo — lección de preventa); usar `arrancar.sh` que baja y sube |

## Autenticación

- **Web**: login con cookie (30 días). El admin inicial se crea en el primer
  arranque con base vacía y la clave se imprime **una sola vez** en `tickets.log`.
  Cambio de contraseña en Ajustes.
- **Agentes**: header `X-API-Key`. La clave vive en la tabla `config`, se ve y
  se rota en **Ajustes**. El contrato completo de la API está en
  [INSTRUCCIONES-AGENTES.md](INSTRUCCIONES-AGENTES.md) y (con la clave ya
  incrustada) en la pantalla Ajustes del tablero.

## Modelo de datos (SQLite)

- `ticket`: `codigo` (DEV-####/ERR-####), `tipo` (desarrollo|error), `estado`
  (abierto|en_progreso|cerrado), `resultado`, `parent_id` (de qué ticket nació),
  `root_id` (raíz del hilo), agente, proyecto, categoría, impacto, urgencia
  (auto-calculada si no se manda, flag `urgencia_auto`), modelo, esfuerzo,
  tokens, intentos, commit_hash, fechas y `duracion_seg`.
- `evento`: timeline por ticket (creado, intento, deploy, error, cerrado,
  comentario…). El detalle de un ticket muestra su historial y el del hilo.
- `agente`: las sesiones con slug, emoji y color; se auto-crean si un ticket
  llega con un slug nuevo.
- Los contadores de código viven en `config`: borrar tickets no recicla códigos.
- Estadísticas del hilo: **no se guardan** — se calculan de `root_id` al leer.

## Decisiones / trampas

- Los tickets se borran **solo desde la web con sesión** (la clave API no puede
  borrar): borrar una raíz borra el hilo entero, con confirmación.
- `Cache-Control: no-cache` para HTML/JS/CSS (lección del catálogo: sin esto el
  navegador corre JS viejo y los "bugs" son fantasmas).
- La paleta de los gráficos es la del skill dataviz validada para daltonismo en
  modo oscuro (azul/naranja/aqua para estados; violeta/rojo para
  desarrollo/error, pareja adyacente validada). No cambiar colores a ojo.
- El frontend es dark-only a propósito; acentos magenta `#e87cdc` + violeta,
  como el tema oscuro de Odoo de la sesión UI/UX.
- **Nunca mandar `data/` al server**: pisa la base real (usuarios, tickets).
  `desplegar.sh` ya no la incluye; el esquema se crea solo al arrancar.
