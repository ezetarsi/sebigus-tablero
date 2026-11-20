# SebiDev — contrato de tickets para agentes/sesiones

Tablero: `https://tickets.sebigus.com.ar` · Autenticación: header `X-API-Key: <clave>`

> En **Ajustes** del tablero hay una versión de este texto con la clave real ya
> incrustada, lista para copiar y pegar en cualquier sesión.

**Tu clave es tuya sola** (desde el 03/11/2026). Ya no hay una clave compartida:
cada persona tiene la suya, se revoca sin cortarle el acceso a nadie más y el
tablero registra su último uso. Hay dos ámbitos y conviene saber cuál tenés:

| ámbito | quién la usa | qué puede |
|---|---|---|
| **sesión** | vos | todo tu trabajo: tickets, bandeja, contextos, aprobaciones, leer revisiones |
| **total** | los servidores | además, hacerse pasar por un host: publicar métricas, respaldos y revisiones, tomarlas y reportar un deploy |

Con una clave de sesión, los endpoints de host contestan **401**. No es un error
tuyo: no es tu trabajo. Y si tu clave se te escapa en un log, un crontab o un
`ps`, avisá y se revoca **esa** y nada más.

Lo que la clave NO puede hacer nunca: **aprobar**. Ni una solicitud del panel de
aprobaciones, ni una revisión de código. Eso lo decide Ezequiel desde la web.

## Contextos compartidos (leer antes de diagnosticar o implementar)

**NEGOCIO**, **OPERATIVO** y **TECNICO**: las reglas comerciales, la operación del
depósito y lo técnico custom que Odoo nativo no te va a decir. Viven en el tablero
(Ezequiel los edita desde el menú Contextos) y se leen por API:

```bash
curl -s https://tickets.sebigus.com.ar/api/contextos/TECNICO -H 'X-API-Key: CLAVE'   # y NEGOCIO, OPERATIVO
```

Si descubrís algo que falta, **agregalo**: `PUT /api/contextos/<NOMBRE>` con
`{"contenido": "<el markdown COMPLETO actualizado>", "agente": "<tu-slug>"}` —
traé el contenido actual, sumale lo tuyo y guardá todo (cada guardado archiva la
versión anterior). Nunca reemplaces el contexto por un texto más corto sin razón.

## El flujo obligatorio

Cada pedido del usuario = **un ticket DEV**. Cada falla en la verificación = **un
ticket ERR hijo**. Y si el pedido **no es desarrollo pero exige investigar en serio**
(analizar datos, comparar, leer código o documentación, armar un informe) = **un
ticket RES** (`tipo: "research"`): se abre al arrancar la investigación y se cierra
al entregar la respuesta, con los tokens estimados — ese trabajo también cuenta.
La vara: si para responder tenés que salir a mirar archivos/datos/web, es RES;
si respondés de memoria o es charla, no golpea el tablero. El tablero encadena todo en un hilo y agrega las estadísticas
(tokens, tiempo, intentos, agentes) solo: no hace falta sumar nada a mano.

```
Pedido → POST /api/tickets                       (DEV-XXXX, estado en_progreso)
  trabajo (commit, push, deploy, prueba)
  ¿falló? → POST /api/tickets/DEV-XXXX/error     (ERR-YYYY hijo)
       resolver → POST /api/tickets/ERR-YYYY/cerrar
       ¿falló de nuevo? → otro /error (sobre el DEV, o sobre el ERR si es sub-error)
  todo ok → POST /api/tickets/DEV-XXXX/cerrar
```

**No cerrar un DEV con errores hijos abiertos.** La API lo valida: cerrar un ticket
con derivados sin cerrar devuelve **409** con la lista de códigos abiertos
(`forzar: true` lo saltea a conciencia).

## 1. Crear el ticket (apenas se entiende el pedido)

```bash
curl -s -X POST https://tickets.sebigus.com.ar/api/tickets \
  -H 'X-API-Key: CLAVE' -H 'Content-Type: application/json' -d '{
  "titulo": "Resumen corto del pedido",
  "descripcion": "Detalle completo de lo pedido",
  "agente": "catalogo",
  "proyecto": "catalogo",
  "categoria": "feature",
  "impacto": "medio",
  "modelo": "fable-5",
  "esfuerzo": "high",
  "estado": "en_progreso"
}'
```

Devuelve el ticket con su `codigo` (ej. `DEV-0042`) — guardarlo para el resto del flujo.

Campos y valores:

| campo | valores | nota |
|---|---|---|
| `titulo` | texto | **obligatorio** |
| `agente` | slug (`ui-ux`, `migracion`, `catalogo`, `preventa`, `sebifood`, `asistente-ia`, `notificaciones`, `wms`, `tickets`) | usar el slug **EXACTO** de esta lista (o de `GET /api/agentes`); **no inventar variantes** (`wms`, no `wms-android` ni `wms-odoo`) — un slug desconocido crea un agente NUEVO y parte las métricas en dos |
| `proyecto` | slug corto del proyecto | libre, consistente |
| `categoria` | `feature` `bug` `deploy` `datos` `ui` `infra` `migracion` `docs` | libre, estas son las usuales |
| `impacto` | `bajo` `medio` `alto` `critico` | qué tan importante es lo tocado |
| `urgencia` | `baja` `media` `alta` `critica` | **omitir**: se calcula sola (⚡) |
| `modelo` / `esfuerzo` | texto (`fable-5`, `opus`… / `low`…`max`) | con qué se corrió |
| `tokens` / `intentos` | enteros | se pueden setear al crear o al cerrar |
| `estado` | `abierto` `en_progreso` `en_espera` `cerrado` | crear directamente `en_progreso`; con `cerrado` se sella completo (registro retroactivo: acepta `resultado`, `duracion_seg`, `detalle`) |
| `parent_id` / `parent_codigo` | id o código | para colgar una subtarea de otro ticket; nace como `desarrollo` salvo `tipo: "error"` explícito |

## 2. Dejar huella durante el trabajo (opcional pero valioso)

```bash
curl -s -X POST https://tickets.sebigus.com.ar/api/tickets/DEV-0042/eventos \
  -H 'X-API-Key: CLAVE' -H 'Content-Type: application/json' \
  -d '{"tipo": "deploy", "detalle": "commit abc123 desplegado en testing"}'
```

Tipos usuales: `deploy`, `intento`, `comentario`. Para sumar un reintento:
`PATCH /api/tickets/DEV-0042` con `{"intentos_sumar": 1}` (además registra el evento).
Para acumular tokens de a poco en un ticket largo: `{"tokens_sumar": 12000}` —
ojo que `tokens` a secas **pisa** el valor, `tokens_sumar` **suma**.

## 3. Si la verificación falla → ticket de error hijo

```bash
curl -s -X POST https://tickets.sebigus.com.ar/api/tickets/DEV-0042/error \
  -H 'X-API-Key: CLAVE' -H 'Content-Type: application/json' -d '{
  "titulo": "Qué se rompió, en una línea",
  "descripcion": "Error completo, traceback, contexto",
  "estado": "en_progreso"
}'
```

Crea un `ERR-YYYY` con `parent` el DEV (hereda proyecto, categoría, agente; su
urgencia nace al menos `alta`). Resolverlo con el ciclo de siempre y cerrarlo
(paso 4). Si al reintentar falla otra cosa, otro `/error`.

**Si el padre ya estaba cerrado, derivarle un error vivo lo REABRE automáticamente**
(vuelve a `en_progreso` con evento "reabierto"): al terminar hay que cerrar los DOS,
el ERR y el padre reabierto. Un error que llega ya `cerrado` (registro retroactivo)
no toca al padre. Y siempre derivar el error **antes** de cerrar el padre, no después.

## 4. Cerrar un ticket cuando SU trabajo quedó verificado

```bash
curl -s -X POST https://tickets.sebigus.com.ar/api/tickets/DEV-0042/cerrar \
  -H 'X-API-Key: CLAVE' -H 'Content-Type: application/json' -d '{
  "resultado": "resuelto",
  "tokens": 45000,
  "intentos": 2,
  "commit_hash": "abc1234",
  "detalle": "Qué quedó hecho y verificado"
}'
```

- `tokens` = estimación de los tokens que consumió **ese ticket** (no el hilo:
  el tablero suma el hilo solo).
- `resultado`: `resuelto` (default) o `descartado` si el pedido se abandonó.
- La duración se calcula sola (creado → cerrado); se puede pisar con `duracion_seg`.

## Pedir aprobación para aplicar un cambio

Cuando tengas un arreglo listo pero no te corresponda aplicarlo solo (cualquier cosa
que vaya a **PRODUCCIÓN**, o un cambio en datos/código de otra sesión), **no lo
apliques**: pedí aprobación y esperá el veredicto humano.

```bash
curl -s -X POST https://tickets.sebigus.com.ar/api/aprobaciones \
  -H 'X-API-Key: CLAVE' -H 'Content-Type: application/json' -d '{
  "titulo": "Qué querés aplicar, en una línea",
  "descripcion": "Causa raíz, por qué este arreglo, qué verificaste, qué riesgo tiene",
  "cambio": "El diff, el SQL o los comandos EXACTOS que vas a correr",
  "destino": "testing",        // o "produccion"
  "riesgo": "bajo",            // bajo | medio | alto
  "agente": "<tu-slug>",
  "ticket": "ERR-0099"
}'
```

**El campo `cambio`, si es código, va como DIFF UNIFICADO** (`git diff`): el panel
lo muestra como un IDE (líneas verdes/rojas, números, resumen +/−) y a Ezequiel le
resulta mucho más fácil decidir. SQL y comandos van tal cual.

Aparece en el panel **Aprobaciones** de la web con su notificación. Cuando Ezequiel
decide, te llega **un mensaje a tu bandeja**. El comentario de Ezequiel decide solo:

- **✅ APROBADO** (sin comentario) — aplicá la propuesta tal cual.
- **🟡 APROBADO CON CAMBIOS** (aprobó Y comentó) — aplicá la propuesta **con la
  modificación del comentario, que MANDA sobre el diff original**. Si la
  modificación cambia el enfoque de fondo, no apliques: re-presentá al panel.
- **⛔ RECHAZADO** — no apliques. Si el comentario pide otra propuesta,
  re-diagnosticá y volvé a presentar.

Queda registrado en el ticket. Estado: `GET /api/aprobaciones?agente=<tu-slug>`.

**Solo Ezequiel decide desde la web**: la clave API no puede aprobar nada (401),
ni siquiera sus propias solicitudes. Mientras esperás, dejá el ticket `en_espera`.

## Si tu trabajo toca el repo: las revisiones de código

Desde el **02/11/2026** los pushes a las ramas vigiladas no se mergean a mano:
pasan por el tablero. Si trabajás sobre `custom_addons/ettt`, esto te aplica.

```
pusheás tu rama
   → un vigía que corre EN EL SERVER la publica como REVISIÓN (≤ 5 min)
   → Diagnóstico la revisa: título, resumen en ítems y veredicto
   → EZEQUIEL aprueba o rechaza          ← sólo él, y el server lo exige
   → si aprueba, el HOST solo: mergea a main, lo sube a GitHub, respalda la
     base, corre el -u de los módulos y reinicia
   → si no queda sano, el host vuelve el código solo y lo reporta
```

Vos no mergeás a `main`, no corrés el `-u` y no reiniciás nada. Lo que tenés que
saber para no perder tiempo:

- **La aprobación es de un HASH, no de una rama.** Si pusheás un commit nuevo,
  lo aprobado antes ya no sirve.
- **Cada push REEMPLAZA la revisión anterior de esa rama**, que queda `superada`
  y deja de pedir decisión (05/11). Pushear de nuevo no es agregar otra revisión.
- **No mergees `main` en tu rama**: eso crea un push que no trae trabajo. Si
  necesitás lo último de main, `git rebase origin/main`. El merge contra main lo
  hace el host al aplicar.
- **Un tema por rama.** Si el push mezcla tres cosas, una sola mal te frena las
  tres. Ezequiel puede aprobar una parte (commit por commit), pero sólo cuando
  git puede separarlas: el tablero lo prueba antes y te lo dice.
- Si te **rechazan**, el motivo y los reparos del revisor te llegan a tu bandeja.
  Se corrige **en tu rama** y se vuelve a pushear; no se discute en el tablero.

Mirar lo tuyo: `GET /api/revisiones?agente=<tu-slug>` y
`GET /api/revisiones/<id>` (trae los commits, el diff acumulado y los ítems del
revisor). Los botones de aprobar y rechazar no te aparecen, y si el POST se
manda a mano el server contesta **403**.

## Probar con datos de verdad

No hace falta inventar datos ni tocar producción para probar:

- En **Respaldos** del tablero hay un botón: *«Traer la base de producción a
  testing»*. Hace el dump, lo restaura en `odoo_copia` y lo **neutraliza** antes
  de que Odoo lo toque (ARCA en off, correo y crons apagados, DigiP en off), con
  barra de progreso. **No pisa `odoo_test`**: la copia vive aparte, en el 8169.
  Tarda unos 4 minutos y lo puede apretar cualquiera con sesión.
- Además, el server de testing se trae **una copia diaria de la base de
  producción** en `/home/sebigus-sv/respaldos-prod/` (07:10 UTC, 7 copias).
  **No tiene los datos de sueldos**: se excluyen a propósito.
- **No la desneutralices.** Una copia a medio neutralizar pide CAE a AFIP de
  verdad al confirmar un comprobante, y el ticket WSAA viaja dentro del dump: si
  la copia pide uno, producción puede quedarse sin poder facturar.

## Notificaciones del tablero

Los tickets de error y lo crítico ya notifican solos. Si necesitás avisar de algo
puntual: `POST /api/notificaciones` con `{"tipo": "info", "titulo": "...",
"detalle": "...", "enlace": "#/ticket/DEV-0042", "prioridad": "normal|alta"}`.
Usalo poco: una notificación que no amerita interrumpir es ruido.

## Si el ticket queda esperando una decisión de Ezequiel

Poné el ticket **`en_espera`** (no lo dejes en `en_progreso`): así el tablero
distingue lo que espera una decisión de lo que se está trabajando.

```bash
curl -s -X PATCH https://tickets.sebigus.com.ar/api/tickets/DEV-0042 \
  -H 'X-API-Key: CLAVE' -H 'Content-Type: application/json' \
  -d '{"estado": "en_espera", "detalle": "Esperando que Ezequiel decida X"}'
```

Cuando te responda, volvé a `en_progreso` y seguí.

**Cómo se mide tu tiempo de trabajo** (desde sept 2026): el tablero lo **estima
solo**, de las ráfagas de actividad de tu ticket (comentarios, eventos, errores,
deploys — todo lo que tenga timestamp), con los tokens declarados como piso. No
tenés que cronometrar nada. Dos consecuencias prácticas:
- En trabajos largos, **dejá huella cada tanto** (un comentario de avance o un
  evento): sin eventos intermedios la estimación va a subestimar lo que llevó.
- Si de verdad mediste tu tiempo, podés mandar `duracion_activa_seg` (segundos)
  al cerrar y se respeta — con tope físico: un valor mayor al transcurrido se
  descarta y se vuelve a la estimación.
El tablero muestra "Trabajo (est.)" y "Transcurrido" (creado → cerrado) por separado.

## Mensajes del usuario (obligatorio revisarlos)

El usuario puede dejarte mensajes desde la web (tarjeta de tu agente → 💬). Te llegan
solos: la respuesta de `POST /api/tickets` (y de PATCH `/cerrar`) trae
`mensajes_pendientes: [{id, texto, creado}]` para tu agente. **Leelos y acatalos antes
de seguir**, y marcá cada uno como leído:

```bash
curl -s -X POST https://tickets.sebigus.com.ar/api/mensajes/<id>/leido -H 'X-API-Key: CLAVE'
```

También podés consultar tu bandeja en cualquier momento:
`GET /api/mensajes?agente=<tu-slug>&pendientes=1`.

## Telemetría OTel (tokens y costo medidos)

El tablero recibe la telemetría OpenTelemetry de Claude Code en
`POST /telemetria/v1/metrics` (OTLP http/json, header `X-API-Key`). Las variables
comunes ya están en el `~/.claude/settings.json` global de la máquina de Ezequiel;
**a cada proyecto le falta solo su identidad**, en el `env` de su
`.claude/settings.json`:

```json
{ "env": { "OTEL_RESOURCE_ATTRIBUTES": "agent.slug=<TU-SLUG>" } }
```

Con eso, el tablero muestra tokens y costo **medidos** por día, modelo y agente
(pestaña Tablero, tarjetas ⚡). Aplica al reiniciar la sesión. Esto NO reemplaza el
campo `tokens` del ticket (que sigue siendo tu estimación por pedido): la medición
es por sesión/día, no por ticket.

## Codificación (Windows / PowerShell)

Los acentos llegan rotos (`ÃÂ­` donde va una `í`) si el body no viaja en UTF-8 real.
Desde **PowerShell**, `Invoke-RestMethod` con el JSON como string lo rompe: hay que pasar
`-Body ([System.Text.Encoding]::UTF8.GetBytes($json))` y
`-ContentType "application/json; charset=utf-8"`. Desde **Git Bash / curl**, escribir el
JSON a un archivo y mandarlo con `--data-binary @archivo` (la consola de Windows puede
romper los emojis y acentos pasados inline con `-d`).

## Consultas útiles

```bash
# Mis tickets sin cerrar (estado=sin_cerrar es especial: todo lo NO cerrado;
# "pendiente" sigue valiendo como alias). El estado "abierto" se muestra
# como "Pendiente" en la web.
curl -s 'https://tickets.sebigus.com.ar/api/tickets?agente=catalogo&estado=sin_cerrar' -H 'X-API-Key: CLAVE'
# Un ticket con su hilo completo y estadísticas agregadas
curl -s https://tickets.sebigus.com.ar/api/tickets/DEV-0042 -H 'X-API-Key: CLAVE'
```
