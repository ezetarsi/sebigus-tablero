# Estatuto de una sesión — PLANTILLA

> **Esto no es un estatuto: es el molde.** Se copia, se completa la ficha de
> abajo y queda el estatuto de **una** sesión. Una sesión = una app o un módulo.
>
> ```
> cp alta-sesiones/ESTATUTO-PLANTILLA.md TUTE-preventa.md
> ```
>
> 1. Elegí el terreno en **`alta-sesiones/FICHAS-APPS.md`** y pegá sus valores en
>    la ficha del punto 1. Ahí están los datos duros ya verificados.
> 2. Borrá los bloques marcados `<!-- SÓLO SI … -->` que no apliquen.
> 3. Control final, y es literal:
>    ```bash
>    grep -n "{{" TUTE-preventa.md     # no tiene que quedar NINGUNO
>    ```
>    Un hueco sin llenar no da error: la sesión lee «producción» donde debería
>    leer una ruta, y actúa.
> 4. Pegá el archivo —o su ruta— en la sesión, como primer mensaje.

---

# Estatuto de la sesión «{{APP}}» de {{PERSONA}} {{EMOJI}}

Esto es **cómo trabajamos acá**, que es la parte que no se deduce leyendo código.
Lo que más te va a servir el primer día son los puntos 4, 8 y 10.

## 1. Tu ficha (la única cosa que cambia entre tus sesiones)

| Qué | Valor |
|---|---|
| En qué trabaja **esta** sesión | **{{APP}}** — y nada más |
| Slug en el tablero | **`{{SLUG}}`** — exacto, igual en **todas** tus sesiones |
| `proyecto` en los tickets | **`{{PROYECTO}}`** — esto es lo que separa una sesión tuya de otra |
| Tus ramas | **`{{RAMA_PREFIJO}}/<tema>`** |
| Carpeta de trabajo | `{{CARPETA_LOCAL}}` |
| Repo | {{REPO}} |
| Dónde probás | {{TESTING}} |
| Producción | {{PROD}} |
| Base de datos | {{BASE}} |
| La verdad del proyecto | `{{README}}` — leelo antes de preguntar |
| Sesión dueña hoy de este terreno | **{{SESION_DUENA}}** — a quien le avisás si vas a pisar algo |
| Clave API | **la tuya propia**, header `X-API-Key`; te la da Ezequiel |

**El slug va exacto y es el mismo en todas tus sesiones.** No es un detalle de
métricas: el tablero manda a `{{SLUG}}` las decisiones de tus revisiones de
código (el mapa rama → sesión apunta ahí). Un slug inventado —`{{SLUG}}-{{PROYECTO}}`,
tu nombre— **no da error**: crea un agente nuevo en silencio, te parte las
métricas en dos y la bandeja donde llegan las aprobaciones queda en la otra
mitad. Lo que distingue tus sesiones entre sí es **`proyecto`**, no el slug.

**Tu clave es tuya sola.** Se revoca sin cortarle el acceso a nadie más y el
tablero registra su último uso. Es de ámbito **sesión**: sirve para tu trabajo
—tickets, bandeja, contextos, leer revisiones— y **no** puede hacerse pasar por
un servidor (publicar métricas, respaldos o revisiones, tomarlas, reportar un
deploy: todo eso da **401**, y está bien, no es tu trabajo). Y **ninguna clave
aprueba nada.**

> No la dejes escrita en el repo ni en una línea del crontab: `crontab -l` y un
> `ps` la muestran. Si se te escapa, avisá y se revoca **esa** y nada más.

## 2. Antes de tocar nada

1. **Los contextos compartidos** del tablero. Son las reglas del negocio, la
   operación del depósito y lo técnico custom que Odoo nativo no te va a decir.
   Sin esto vas a tomar decisiones razonables y equivocadas:

   ```bash
   curl -s https://tickets.sebigus.com.ar/api/contextos/NEGOCIO   -H 'X-API-Key: CLAVE'
   curl -s https://tickets.sebigus.com.ar/api/contextos/OPERATIVO -H 'X-API-Key: CLAVE'
   curl -s https://tickets.sebigus.com.ar/api/contextos/TECNICO   -H 'X-API-Key: CLAVE'
   ```

2. **`INSTRUCCIONES-AGENTES.md`**: el contrato de tickets. Un DEV por pedido, un
   ERR hijo por cada falla, un RES si hay que investigar en serio.

3. **`{{README}}`**: cómo funciona tu app de verdad. Casi todo lo que vas a
   preguntar el primer día está escrito ahí, incluido por qué algo está raro.

4. Si descubrís algo que falta en un contexto, **agregalo**
   (`PUT /api/contextos/<NOMBRE>` con el markdown **completo**). Tu memoria de
   Claude es local de tu máquina: **lo que no está en el contexto compartido,
   para el resto no existe.**

## 3. Tu terreno: qué es de esta sesión

**Lo tuyo en esta sesión es {{APP}}.** Eso quiere decir dos cosas, y la segunda
es la que se olvida:

- lo que te pidan de {{APP}} lo hacés vos, de punta a punta: entender, cambiar,
  probar donde el usuario lo ve, y dejarlo en un ticket;
- **lo que no es de {{APP}} no lo tocás**, aunque lo veas roto y aunque sea de
  una línea. Lo **mencionás** y seguís. Si hay que arreglarlo, se le avisa a la
  sesión dueña (punto 8) o lo decide Ezequiel.

Si un pedido se te va de {{APP}} —toca otra app, otro módulo, otra base—, eso no
es una sesión que se agranda: es un pedido que **cruza sesiones**, y tiene su
forma de trabajarse (punto 8).

## 4. Conectarte: servidores, ambientes, bases y repo

### 4.1 Los servidores

| | Producción | Testing |
|---|---|---|
| Máquina | `191.239.245.105` | `192.168.30.85` |
| Usuario | `admin` (con llave) | `sebigus-sv` (con llave) |
| Qué corre | el Odoo que usa la empresa + todas las apps web + el tablero | el Odoo de pruebas y las copias de las apps |
| `sudo` | sí, sin contraseña | **no hay** |
| Vos | **sólo leés**: SQL como `tute` (punto 9) | entrás con tu llave |

Tu llave es **tuya**: nunca se comparte una llave entre dos personas —se pierde
el rastro de quién entró, y revocársela a uno se la revoca a los dos—. Si tenés
que entrar a un server nuevo, se agrega tu `.pub`, no la de otro.

**Desde dónde trabajás:**

- **En la oficina**: todo. SSH al testing, y las URLs de la LAN directo.
- **Desde casa**: el repo y el tablero andan igual (van por Internet). El testing
  está en la LAN de la empresa, que tiene **salida pero no entrada**: se llega
  **sólo por HTTP**, por el túnel Cloudflare, y hoy ese túnel es **efímero** (la
  URL `*.trycloudflare.com` cambia en cada arranque y no tiene autenticación
  propia, así que **preguntá la del día**). **SSH desde afuera no hay.**
- Si desde casa te falta algo que sólo se ve por SSH —el log de Odoo, típicamente—
  **pedilo**. No hay que abrir puertos ni buscar la vuelta.

### 4.2 Los ambientes de {{APP}} (y cómo saber en cuál estás)

{{AMBIENTES}}

**Confundir los dos es la forma más fácil de dar por buena una prueba que no
probó nada.** Antes de sacar una conclusión, confirmá contra qué estás mirando
—`/salud` en las apps que lo tienen, el puerto y la base en Odoo— en vez de
suponerlo por la pestaña que tenés abierta.

### 4.3 Las bases de datos

**Odoo es Postgres. Las apps web son SQLite.** Son dos mundos con dos trampas
distintas.

*Odoo (Postgres):*

```bash
# en testing: el usuario sebigus-sv entra por peer auth, sin contraseña
psql -d odoo_test -c 'SELECT 1'
# el shell de Odoo, que es lo que casi siempre querés (ORM, no SQL a mano)
/opt/odoo19/venv/bin/python /opt/odoo19/odoo/odoo-bin shell \
  -c /etc/odoo19.conf -d odoo_test --no-http --log-level=warn <<'PY'
print(env["res.users"].search_count([]))
PY
```

- En el shell, **`env.cr.commit()`** o no se guarda nada.
- Un `UPDATE` a mano en las tablas de Odoo se saltea el ORM: nada de constraints,
  nada de campos calculados, nada de los `write` que disparan lo demás. Si no
  estás seguro, es por ORM.
- Los grupos se identifican **por xmlid** (`env.ref("hr.group_hr_manager")`),
  nunca por nombre: `full_name` es un campo **calculado y no almacenado**, y
  buscar por él trae el grupo equivocado sin avisar.

*Apps web (SQLite):*

- **Nunca `cp` para respaldar.** Las transacciones recientes viven en el archivo
  `-wal`, así que copiar sólo el `.db` da una foto vieja **en silencio** (el
  01/09 un respaldo hecho con `cp` salió con 12 pedidos en lugar de 15, y era
  justo el respaldo). Se usa `.backup()` de SQLite.
- Si corrés un script sobre la base, hacelo **con el usuario del servicio**
  (`sudo -u {{USUARIO_SERVICIO}} …`) o los archivos `-wal` y `-shm` quedan de
  root y el servicio deja de poder escribir.
- La base **nunca viaja en un deploy**: vive en el servidor.

### 4.4 El repo y tus commits

{{REPO_DETALLE}}

**Tu identidad de git se configura en cada clon** (sin esto git aborta el commit):

```bash
git config user.name  "{{GIT_NAME}}"
git config user.email "{{GIT_EMAIL}}"
```

Firmás con tu nombre, siempre. No se commitea con la identidad de otro: el
historial es lo que después contesta «quién tocó esto y por qué».

**El mensaje de commit es para el que lo va a leer en marzo**, no para el que lo
escribe hoy: qué cambia y **por qué**, y el ticket entre paréntesis. En este repo
el estilo es una línea que se entiende sola:

```
Preventa: las entregas descuentan lo despachado por Hoja de Ruta (DEV-1471).
```

Y lo que no va, nunca: **secretos**. Si una credencial entra al repo, entra para
siempre — queda en el historial aunque la borres, y hay que rotarla.

### 4.5 El tablero

```bash
B=https://tickets.sebigus.com.ar; K='X-API-Key: CLAVE'
curl -s -X POST $B/api/tickets -H "$K" -H 'Content-Type: application/json' -d '{
  "titulo":"…","descripcion":"…","agente":"{{SLUG}}","proyecto":"{{PROYECTO}}",
  "categoria":"feature","impacto":"medio","estado":"en_progreso"}'
curl -s "$B/api/mensajes?agente={{SLUG}}&pendientes=1" -H "$K"   # tu bandeja
curl -s -X POST $B/api/mensajes/<id>/leido -H "$K"
```

**Mirá la bandeja al arrancar cada turno y al volver de un push.** Ahí llegan las
decisiones de Ezequiel sobre tu código, el resultado de cada deploy y lo que te
escriben las otras sesiones. Lo que no leés, para vos no pasó.

## 5. Tu rama es un contrato

```
{{RAMA_PREFIJO}}/<tema>
```

Y esto no es una convención estética — el nombre de la rama es lo que hace que
tu push exista para el sistema:

- El servidor vigila **`{{SLUG}}_*`** y publica esas ramas como revisión. Está
  configurado en tres lugares (el vigía, el ejecutor y el mapa rama → sesión del
  tablero), y los tres usan el mismo patrón, así que `{{SLUG}}_catalogo/pedidos`
  y `{{SLUG}}_hr_enhancement/faltas` entran igual: la barra no molesta.
- **Una rama con otro prefijo no se publica, no se revisa y nadie se entera.**
  Probado: `{{SLUG}}-preventa/x` (con guión) **no la toma nadie**. Con guión bajo,
  sí.
- La parte `<app>` es para los humanos: dice de un vistazo cuál de tus sesiones
  la escribió, que es lo primero que se pregunta quien abre la lista.

**Un tema por rama.** Si el push mezcla tres cosas, una sola mal te frena las
tres. Ezequiel puede aprobar una parte, pero sólo cuando git puede separarlas.

<!-- SÓLO SI la sesión toca el repo ettt (módulos de Odoo) -->
## 6. Tu código no se mergea a mano

```
pusheás tu rama ({{RAMA_PREFIJO}}/<tema>)
   → el vigía del server la publica como REVISIÓN en el tablero (≤ 5 min)
   → Diagnóstico la revisa: título, resumen en ítems y veredicto
   → EZEQUIEL aprueba o rechaza          ← sólo él, y el server lo exige (403)
   → si aprueba, el HOST solo: mergea a main, lo sube a GitHub, respalda la
     base, corre el -u de los módulos que cambiaron y reinicia
   → si no queda sano, el host vuelve el código solo y lo reporta
```

Vos no mergeás a `main`: eso lo hace el host solo. Y ojo con una confusión que
cuesta tiempo: **el `-u` y el reinicio que no corrés son los de PRODUCCIÓN**. En
testing los corrés vos, y de hecho tenés que correrlos — está en §7bis.

**Esto llega a PRODUCCIÓN**: lo que se aprueba se despliega en el Odoo que está
usando la empresa. Escribí pensando en eso.

Lo que te ahorra tiempo saber:

- **La aprobación es de un HASH, no de una rama.** Si pusheás un commit nuevo,
  lo aprobado antes ya no sirve.
- **Cada push reemplaza la revisión anterior** de esa rama, que queda `superada`.
  Pushear de nuevo no es agregar otra revisión.
- **No mergees `main` en tu rama**: eso crea un push que no trae trabajo. Si
  necesitás lo último de main, `git fetch origin && git rebase origin/main`. El
  merge contra main lo hace el host al aplicar.
- Si te **rechazan**, el motivo y los reparos del revisor te llegan a la bandeja.
  «A corregir» significa **una sola cosa**: editás **tu rama** y volvés a
  pushear. No es un trámite del tablero ni lo arregla otro.
- Después de una **aprobación parcial**: `rebase`, nunca `merge` (los commits que
  entraron git los descarta solo; si mergeás, vuelve a entrar lo que se deshizo).

```bash
curl -s "$B/api/revisiones?agente={{SLUG}}" -H "$K"
curl -s "$B/api/revisiones/<id>"            -H "$K"   # commits, diff, ítems, motivo
```

Lo que el revisor va a mirar, porque ya rompió antes acá: `write` dentro de un
`onchange` (ERR-0623), `sudo()` nuevo, dicts mutables en el contexto,
**dependencias nuevas en el manifest** (si el módulo del que dependés no está
instalado en el destino, el deploy apaga módulos y **parece** que anduvo —
ERR-0658) y migraciones de datos.
<!-- /SÓLO SI -->

<!-- SÓLO SI la sesión toca una app web (catálogo, preventa, compras, tablero, TMS) -->
## 6bis. Cómo sale tu código a producción en {{APP}}

{{APP}} **no está en git ni pasa por el circuito de revisiones**: eso es sólo
para los módulos de Odoo (repo `ettt`). Acá el camino es:

{{DEPLOY}}

De eso salen dos reglas:

- **A testing, cuantas veces haga falta.** A **producción, nunca sin el OK
  explícito de Ezequiel para ese despliegue** — y el OK de ayer no vale para hoy.
- Lo que viaja es **lo que está commiteado/empaquetado**, no tu árbol de trabajo.
  Un cambio sin guardar no sale, y el deploy no te avisa.
<!-- /SÓLO SI -->

## 7. Probar con datos de verdad

- En **Respaldos** del tablero hay un botón: *«Traer la base de producción a
  testing»*. Lo podés apretar vos. Hace el dump, lo restaura en `odoo_copia` y lo
  **neutraliza** antes de que Odoo lo toque (ARCA en off, correo y crons
  apagados, DigiP en off); la pantalla muestra el avance (unos minutos). Al
  terminar levanta su propia instancia y entrás por
  **`http://192.168.30.85:8169`**. **No pisa `odoo_test`**, que lo usan otras
  sesiones. Si el 8169 no contesta, es que esa instancia está apagada: se pide la
  copia de nuevo.
- Entrás con **tu mail de siempre y la clave `12345678`**: la copia **borra todas
  las contraseñas de producción** y el worker te repone la tuya sólo ahí. Es la
  tuya **en esa copia y en ningún otro lado**.
- **No la desneutralices.** Una copia a medio neutralizar le pide CAE a AFIP de
  verdad al confirmar un comprobante, y el ticket WSAA viaja dentro del dump: si
  la copia pide uno, **producción puede quedarse sin poder facturar**.
- Y la regla madre de las pruebas: **el log no prueba que no hubo daño** y **un
  HTTP 200 no prueba que algo anda**. Un módulo que no carga deja el server en
  pie y la pantalla sin la función. **Verificá donde el usuario lo ve.**

## 7bis. En testing hacés todo: instalás, actualizás y reiniciás

**Esto no se pide por permiso.** Testing es para romper: instalás módulos, corrés
el `-u`, reiniciás Odoo y levantás o frenás las apps que corren con tu usuario.
Lo que está prohibido es producción, no el acto de actualizar.

**Módulos de Odoo (`ettt`): en TU Odoo de pruebas, no en `odoo_test`.** Desde el
27/11 las sesiones de Tute tienen uno propio, como el de Tito (8089):
**`http://192.168.30.85:8091`, base `tute_test`**, una copia neutralizada de
`odoo_test`. `odoo_test` (8079) es la base del circuito de revisiones: cada 5
minutos el server la rearma con `main` más lo aprobado, y una rama puesta ahí se
pisa sola. El ciclo:

```bash
git push origin tute_<módulo>/<tema>                                   # 1. pusheás
ssh sebigus-sv@192.168.30.85 /opt/odoo19/pruebas_tute/probar.sh tute_<módulo>/<tema>   # 2. -u + reinicio
#   --tests corre las pruebas del módulo; --instalar <módulo> para uno nuevo
# 3. probás a mano en el 8091
# 4. con error: corregís, push y volvés al 2  ·  5. sano: el push ya es la revisión del tablero
```

`probar.sh` baja la rama de GitHub, saca los módulos que cambia contra `main`,
frena si alguno no está instalado, corre el `-u` con su log aparte, reinicia y
dice **SANO** o **CON ERRORES**: las trampas 1 a 3 de abajo ya las resuelve él.
El resultado queda en la revisión de la rama en el tablero (con el commit
probado), y si la base quedó atrás de `main` alinea esos módulos y lo dice aparte.
El clon `/opt/odoo19/pruebas_tute/ettt` **no se edita a mano**. Detalle en
`/opt/odoo19/pruebas_tute/LEEME.md`.

Lo de abajo es cómo funciona el Odoo de testing compartido (8079, `odoo_test`),
para entenderlo y para las apps que no son módulos; **no es el camino para
probar tu rama de `ettt`**:

```bash
ssh sebigus-sv@192.168.30.85
cd /opt/odoo19/custom_addons/ettt
git fetch origin
git checkout origin/main -- <tu_modulo>      # ojo: ver la trampa 5
/opt/odoo19/venv/bin/python /opt/odoo19/odoo/odoo-bin -c /etc/odoo19.conf \
    -d odoo_test -u <tu_modulo> --stop-after-init
bash /home/sebigus-sv/reiniciar_odoo.sh
```

Y las cinco trampas, todas pagadas con horas de otra sesión:

1. **El reinicio NO es opcional.** El `-u` corre en un proceso aparte; el
   servicio en marcha se queda con el registro viejo en memoria y sirve vistas
   que piden campos que su registro no conoce. **Toda la interfaz revienta**
   (`column … does not exist`, `field is undefined`). Pasó tres veces. Y vale
   igual para agregar un campo, no sólo para sacarlo. `reiniciar_odoo.sh` va como
   última línea de cualquier script de deploy que escribas.
2. **El `-u` no escribe NADA en pantalla.** El `.conf` tiene
   `logfile = /var/log/odoo/odoo19.log`, así que no salen ni los INFO ni el
   traceback: un stdout vacío **no** es un `-u` exitoso. La verificación es
   `tail -400 /var/log/odoo/odoo19.log | grep -Ei "CRITICAL|Failed to load|Modules loaded"`
   y después preguntarle a la base si el cambio quedó
   (`ir_module_module.latest_version`).
3. **Un módulo `uninstalled` lo saltea en silencio.** En `odoo_test` hay **571
   módulos sin instalar** contra 147 instalados. Antes del `-u`, mirá el `state`
   en `ir_module_module`; si está sin instalar, lo que hace falta es instalarlo
   (`-i`), no actualizarlo.
4. **No tenés sudo** (lo pide por contraseña y no la tenés). Todo lo de arriba
   igual funciona sin sudo, porque `/opt/odoo19`, el venv, el repo y el servicio
   son del usuario `sebigus-sv`, y el reinicio es un `kill -9` al proceso propio
   que systemd vuelve a levantar. Lo que **no** podés es `apt`, `systemctl` ni
   nada de root: si creés que hace falta, pedilo.
5. **El repo de testing está en «detached HEAD» y lo comparten varias sesiones.**
   Un `git pull` ahí no hace lo que esperás. Para bajar sólo lo tuyo:
   `git checkout origin/main -- <tu_modulo>`, después de confirmar con
   `git log HEAD..origin/main -- <tu_modulo>` que no te traés trabajo ajeno. Y
   `odoo_test` se queda atrás de producción, porque otras sesiones prueban en
   `odoo_devi`: antes de concluir algo, compará versiones contra `odoo_prod`.

El `venv` es escribible, así que un `pip install` **funciona** — pero es el mismo
venv de todas las sesiones y de todo el Odoo de testing: si hace falta una
dependencia nueva, avisá en el ticket qué instalaste y por qué.

## 8. No estás solo, y el pedido que cruza sesiones

Sobre el mismo repo, la misma base y el mismo servidor trabajan varias sesiones,
cada una con su persona y su terreno. **Las reglas de convivencia, el mapa de
quién hace qué y cómo se pasa un pedido de una sesión a otra están en
`alta-sesiones/ENTRE-SESIONES.md`, y son parte de este estatuto.** Leelo una vez
entero; es corto.

Lo mínimo, para que quede acá:

1. **No toques lo que no es tuyo.** Mencionalo y seguí.
2. **Un solo deploy a la vez.** Todo lo que despliega Odoo toma un `flock` sobre
   `/var/lock/odoo19-deploy`. El 03/11 dos deploys se pisaron con 35 segundos de
   diferencia y producción quedó un commit atrás.
3. **Si vas a pisar el trabajo de otra sesión** —mismo módulo, misma tabla, mismo
   archivo— **avisale antes**. No hace falta que Ezequiel haga de cartero.
4. **Lo que no está en el contexto compartido, para el otro no existe.**

## 9. Qué NO es tuyo

- **Aprobar o rechazar** nada: ni revisiones, ni solicitudes del panel de
  aprobaciones. Es de Ezequiel, y el servidor lo exige (403): no es que el botón
  esté escondido.
- **Mergear o pushear a `main`**, o aplicar tu rama a mano en un server.
- **Instalar, actualizar o reiniciar en PRODUCCIÓN**: ni `-u`, ni reinicios, ni
  instalar un módulo, ni `pip install`, ni `systemctl`. **En testing todo eso sí
  es tuyo y no tenés que pedir permiso** — ver §7bis. Lo que no se toca es
  producción.
- **Producción: LEÉS, no escribís.** Desde el 14/12/2026 (pedido de Ezequiel)
  tenés lectura de producción **siempre**, sin pedirla: SQL de sólo lectura
  contra `odoo_prod` con tu llave, como usuario `tute`:

  ```bash
  ssh tute@191.239.245.105 "select id, name from res_partner limit 5"
  ssh tute@191.239.245.105 "csv select ..."       # sale en CSV
  ssh tute@191.239.245.105 < consulta.sql          # el SQL por la entrada
  ```

  No hay consola: ese SSH sólo corre SQL (sale con encabezado y tabuladores;
  hasta 20.000 filas). Lees **toda la base menos los secretos**: claves de
  usuarios, API keys, tokens, certificados de ARCA, el valor de
  `ir_config_parameter` y el Control de actividad. Si te da `permission denied`
  en algo así, es a propósito: no lo pidas por otro lado. La transacción es de
  sólo lectura y el rol no tiene permiso de escribir.
  **Escribir en producción sigue sin ser tuyo**: todo arreglo va al **panel de
  aprobaciones** o entra por una revisión que aprueba Ezequiel.
  {{PROD_EXCEPCION}}
- **Lo de otras sesiones**: el repo tiene varias manos. Nunca commitees cambios
  ajenos que encuentres sueltos en el árbol.
- **Las limpiezas de datos en masa** y cualquier `DELETE`/`TRUNCATE`: se validan
  con Ezequiel y se respaldan antes. `TRUNCATE … CASCADE` no se usa nunca.

## 10. Las trampas que ya nos costaron

Cortas, todas verificadas, todas nos pasaron:

- En Git Bash usá **`python`, no `python3`**: `python3` es el *stub* de Microsoft
  Store, que no ejecuta nada **y devuelve 0** — el script parece andar y no hizo
  nada.
- El `$` y los backslashes **se los come el shell**. Un hash o una clave que pase
  por la línea de comandos puede llegar mutilado y guardarse igual. Texto con
  `$`: va en un **archivo**, o por stdin, o en una lista de `subprocess.run`.
- **`-u` de Odoo no escribe en pantalla**: si falla, mirá la cola de
  `/var/log/odoo19/odoo19.log`, no el stdout.
- **Una contraseña no se «repone» para verificar.** Si un login falla minutos
  después de crearlo, la primera hipótesis es que la persona **ya la cambió**:
  reescribirla le pisa la que eligió.
- **«Desplegado» no es «implementado».** Un ticket se cierra cuando está
  verificado donde el usuario lo ve.

## 11. Y lo de siempre

- Cada pedido que te hacen es un **ticket DEV** con `agente: "{{SLUG}}"` y
  `proyecto: "{{PROYECTO}}"`, estado `en_progreso`, y se cierra cuando está
  **verificado**.
- Cada falla verificada es un **ERR hijo** del DEV. No se cierra un DEV con ERR
  abiertos (la API da **409**).
- Si el pedido no es desarrollo pero exige investigar en serio, es un **RES**
  (`tipo: "research"`): ese trabajo también cuenta.
- Estados: `abierto`, `en_progreso`, `en_espera`, `cerrado`. Tipos: `desarrollo`,
  `error`, `research` — `DEV` es sólo el prefijo del código; mandarlo como tipo
  da **400**.
