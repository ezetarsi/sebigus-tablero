# Estatuto de la sesión «Preventa web» de Matías «Tute» Oviedo 🧑‍💻

> Generado de `alta-sesiones/ESTATUTO-PLANTILLA.md` con la ficha 3 de
> `alta-sesiones/FICHAS-APPS.md`. **Es el ejemplo armado**: así queda una sesión
> completa. Para otra app se repite el trámite, no se edita éste.

Esto es **cómo trabajamos acá**, que es la parte que no se deduce leyendo código.
Lo que más te va a servir el primer día son los puntos 4, 8 y 10.

## 1. Tu ficha (la única cosa que cambia entre tus sesiones)

| Qué | Valor |
|---|---|
| En qué trabaja **esta** sesión | **Preventa web** — y nada más |
| Slug en el tablero | **`tute`** — exacto, igual en **todas** tus sesiones |
| `proyecto` en los tickets | **`preventa`** — esto es lo que separa una sesión tuya de otra |
| Tus ramas | **`tute_preventa/<tema>`** |
| Carpeta de trabajo | `C:\preventa` |
| Repo | **no está en git**: viaja con `tar \| ssh` |
| Dónde probás | `http://192.168.30.85:8096` |
| Producción | `https://preventa.sebigus.com.ar` |
| Base de datos | SQLite · `/mnt/datos/preventa` (prod), `data/` (testing) |
| La verdad del proyecto | `C:\preventa\README.md` — leelo antes de preguntar |
| Sesión dueña hoy de este terreno | **preventa** 📈 (la de Ezequiel) — a quien le avisás si vas a pisar algo |
| Clave API | **la tuya propia**, header `X-API-Key`; te la da Ezequiel |

**El slug va exacto y es el mismo en todas tus sesiones.** No es un detalle de
métricas: el tablero manda a `tute` las decisiones de tus revisiones de código
(el mapa rama → sesión apunta ahí). Un slug inventado —`tute-preventa`, tu
nombre— **no da error**: crea un agente nuevo en silencio, te parte las métricas
en dos y la bandeja donde llegan las aprobaciones queda en la otra mitad. Lo que
distingue tus sesiones entre sí es **`proyecto`**, no el slug.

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

3. **`C:\preventa\README.md`**: cómo funciona la preventa de verdad. Es largo y
   vale cada línea; casi todo lo que vas a preguntar el primer día está ahí,
   incluido por qué algo está raro.

4. Si descubrís algo que falta en un contexto, **agregalo**
   (`PUT /api/contextos/<NOMBRE>` con el markdown **completo**). Tu memoria de
   Claude es local de tu máquina: **lo que no está en el contexto compartido,
   para el resto no existe.**

## 3. Tu terreno: qué es de esta sesión

**Lo tuyo en esta sesión es la Preventa web.** Eso quiere decir dos cosas, y la
segunda es la que se olvida:

- lo que te pidan de la preventa lo hacés vos, de punta a punta: entender,
  cambiar, probar donde el usuario lo ve, y dejarlo en un ticket;
- **lo que no es de la preventa no lo tocás**, aunque lo veas roto y aunque sea de
  una línea. Lo **mencionás** y seguís. Si hay que arreglarlo, se le avisa a la
  sesión dueña (punto 8) o lo decide Ezequiel.

Si un pedido se te va de la preventa —toca el catálogo, un módulo de Odoo, otra
base—, eso no es una sesión que se agranda: es un pedido que **cruza sesiones**,
y tiene su forma de trabajarse (punto 8).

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

### 4.2 Los ambientes de la Preventa (y cómo saber en cuál estás)

| | Producción | Testing |
|---|---|---|
| URL | `https://preventa.sebigus.com.ar` | `http://192.168.30.85:8096` + túnel |
| Carpeta | `/opt/preventa`, usuario `preventa` | `/home/sebigus-sv/preventa` |
| Datos | `/mnt/datos/preventa` | `data/` |
| Arranque | `preventa.service` | `arrancar.sh` + crontab |
| Sync con Odoo | `preventa-sync.timer` (15 min) + `preventa-latido.service` (10 s) | crontab cada 15 min |
| Odoo que lee | **v19 `odoo_prod`**, misma máquina | **v15 por SSH** |

**`/salud` dice a qué Odoo está leyendo cada una. Miralo antes de sacar
conclusiones**: las dos instalaciones no leen la misma realidad.

**Confundir los dos es la forma más fácil de dar por buena una prueba que no
probó nada.** Antes de sacar una conclusión, confirmá contra qué estás mirando
—`/salud`, el puerto, la base— en vez de suponerlo por la pestaña que tenés
abierta.

### 4.3 Las bases de datos

**Odoo es Postgres. Las apps web son SQLite.** Son dos mundos con dos trampas
distintas, y la preventa toca los dos: su base es SQLite, pero **lee de Odoo**.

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

*La base de la preventa (SQLite):*

- **Nunca `cp` para respaldar.** Las transacciones recientes viven en el archivo
  `-wal`, así que copiar sólo el `.db` da una foto vieja **en silencio** (el
  01/09 un respaldo hecho con `cp` salió con 12 pedidos en lugar de 15, y era
  justo el respaldo). Se usa `.backup()` de SQLite, o `tools/exportar_base.py`.
- Si corrés un script sobre la base, hacelo **con el usuario del servicio**
  (`sudo -u preventa …`) o los archivos `-wal` y `-shm` quedan de root y el
  servicio deja de poder escribir.
- La base **nunca viaja en un deploy**: vive en el servidor.
- Y dos trampas propias de acá: las **temporadas congeladas** (`DDN 26`) no se
  vuelven a sincronizar nunca —no daría error: la **vaciaría**—, y los **ids de
  las listas de precio se renumeraron** en la migración, así que sincronizar con
  los viejos deja la temporada vacía sin un solo error.

### 4.4 El repo y tus commits

La preventa **no está en git**. Lo que hay es la carpeta `C:\preventa` y el
paquete que viaja al server. Igual, tus cambios en módulos de Odoo (si alguna vez
toca) van por el repo `ettt` con su propia sesión.

**Tu identidad de git se configura en cada clon** (sin esto git aborta el commit):

```bash
git config user.name  "Matías Oviedo"
git config user.email "matias.oviedo@sebigus.com.ar"
```

Firmás con tu nombre, siempre. No se commitea con la identidad de otro: el
historial es lo que después contesta «quién tocó esto y por qué».

**El mensaje de commit es para el que lo va a leer en marzo**, no para el que lo
escribe hoy: qué cambia y **por qué**, y el ticket entre paréntesis:

```
Preventa: las entregas descuentan lo despachado por Hoja de Ruta (DEV-1471).
```

Y lo que no va, nunca: **secretos**. Si una credencial entra al repo, entra para
siempre — queda en el historial aunque la borres, y hay que rotarla.

### 4.5 El tablero

```bash
B=https://tickets.sebigus.com.ar; K='X-API-Key: CLAVE'
curl -s -X POST $B/api/tickets -H "$K" -H 'Content-Type: application/json' -d '{
  "titulo":"…","descripcion":"…","agente":"tute","proyecto":"preventa",
  "categoria":"feature","impacto":"medio","estado":"en_progreso"}'
curl -s "$B/api/mensajes?agente=tute&pendientes=1" -H "$K"   # tu bandeja
curl -s -X POST $B/api/mensajes/<id>/leido -H "$K"
```

**Mirá la bandeja al arrancar cada turno y al volver de un push.** Ahí llegan las
decisiones de Ezequiel sobre tu código, el resultado de cada deploy y lo que te
escriben las otras sesiones. Lo que no leés, para vos no pasó.

## 5. Tu rama es un contrato

```
tute_preventa/<tema>
```

Y esto no es una convención estética — el nombre de la rama es lo que hace que tu
push exista para el sistema:

- El servidor vigila **`tute_*`** y publica esas ramas como revisión. Está
  configurado en tres lugares (el vigía, el ejecutor y el mapa rama → sesión del
  tablero), y los tres usan el mismo patrón, así que `tute_preventa/entregas` y
  `tute_hr_enhancement/faltas` entran igual: la barra no molesta.
- **Una rama con otro prefijo no se publica, no se revisa y nadie se entera.**
  Probado: `tute-preventa/x` (con guión) **no la toma nadie**. Con guión bajo, sí.
- La parte `preventa` es para los humanos: dice de un vistazo cuál de tus
  sesiones la escribió, que es lo primero que se pregunta quien abre la lista.

**Un tema por rama.** Si el push mezcla tres cosas, una sola mal te frena las
tres. Ezequiel puede aprobar una parte, pero sólo cuando git puede separarlas.

## 6bis. Cómo sale tu código a producción en la Preventa

La preventa **no está en git ni pasa por el circuito de revisiones**: eso es sólo
para los módulos de Odoo (repo `ettt`). Acá el camino es:

```bash
cd C:/preventa
tar --exclude='__pycache__' -cz app tools requirements.txt \
  | ssh sebigus-sv@192.168.30.85 'tar -xz -C /home/sebigus-sv/preventa'
# y reiniciar allá
```

**No hay script de deploy a producción**: hoy lo hace la sesión dueña. Si tu
cambio tiene que salir a prod, se pide — no lo improvises con `scp`.

Dos trampas del arranque, las dos ya pasaron: se arranca con
`servir.py --preventa-web` y **no** con `uvicorn app.main:app`, porque el catálogo
corre en la misma máquina y su `pkill -f 'uvicorn app.main'` **mataba también la
preventa**; y al matar el proceso por SSH, `pkill -f "port 8096"` **se mata a sí
mismo** (el patrón está en la propia línea del shell remoto).

De eso salen dos reglas:

- **A testing, cuantas veces haga falta.** A **producción, nunca sin el OK
  explícito de Ezequiel para ese despliegue** — y el OK de ayer no vale para hoy.
- Lo que viaja es **lo que empaquetás**, no tu árbol de trabajo. Un cambio sin
  guardar no sale, y el deploy no te avisa.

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
  HTTP 200 no prueba que algo anda**. En la preventa eso se traduce a algo muy
  concreto: un total que no cambió puede ser el de hace dos meses. **Verificá
  donde el usuario lo ve, y con qué temporada.**

## 7bis. En testing hacés todo: instalás, actualizás y reiniciás

**Esto no se pide por permiso.** Testing es para romper. Lo que está prohibido es
producción, no el acto de actualizar.

- **Tu app en testing** vive en `/home/sebigus-sv/preventa` y escucha en el
  **8096** del `192.168.30.85`. La levantás y la frenás vos: corre con tu mismo
  usuario.
- **Si el pedido toca un módulo de Odoo**, no va a `odoo_test` (8079: es la base del
  circuito de revisiones y se rearma sola cada 5 minutos). Va a **tu Odoo de
  pruebas**, `http://192.168.30.85:8091` (base `tute_test`): pusheás la rama de
  `ettt` y corrés

```bash
ssh sebigus-sv@192.168.30.85 /opt/odoo19/pruebas_tute/probar.sh tute_<módulo>/<tema>   # --tests / --instalar <m>
```

  Baja la rama, corre el `-u`, reinicia y dice **SANO** o **CON ERRORES**. Si hay
  error: corregís, push y otra vez. Si quedó sano, el push ya es la revisión del
  tablero. Detalle en `TUTE.md` y en `/opt/odoo19/pruebas_tute/LEEME.md`.
- **No tenés sudo**, y no hace falta: las carpetas, el venv y el servicio son del
  usuario `sebigus-sv`, y el reinicio es un `kill -9` al proceso propio que
  systemd levanta solo. `apt` y `systemctl` no; si creés que hacen falta, pedilo.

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

Y una de acá: el catálogo y la preventa **comparten servidor y se miran los
datos** (la foto principal la manda el catálogo, los reemplazos van y vienen).
Casi todo lo que hagas en la preventa tiene un vecino en el catálogo: avisá.

## 9. Qué NO es tuyo

- **Aprobar o rechazar** nada: ni revisiones, ni solicitudes del panel de
  aprobaciones. Es de Ezequiel, y el servidor lo exige (403): no es que el botón
  esté escondido.
- **Mergear o pushear a `main`**, o aplicar tu rama a mano en un server.
- **Instalar, actualizar o reiniciar en PRODUCCIÓN**: ni `-u`, ni reinicios, ni
  `pip install`, ni `systemctl`. **En testing todo eso sí es tuyo** — ver §7bis.
- **Producción: LEÉS, no escribís.** Desde el 14/12/2026 (pedido de Ezequiel)
  tenés lectura de producción **siempre**, sin pedirla: SQL de sólo lectura
  contra `odoo_prod` con tu llave, como usuario `tute`:

  ```bash
  ssh tute@191.239.245.105 "select id, name from res_partner limit 5"
  ssh tute@191.239.245.105 --csv "select ..."     # sale en CSV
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
  La preventa es de **sólo lectura** sobre Odoo, con una sola excepción: la
  aprobación financiera de un pedido. Cualquier otra escritura hacia Odoo es un
  error, no una función nueva.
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

- Cada pedido que te hacen es un **ticket DEV** con `agente: "tute"` y
  `proyecto: "preventa"`, estado `en_progreso`, y se cierra cuando está
  **verificado**.
- Cada falla verificada es un **ERR hijo** del DEV. No se cierra un DEV con ERR
  abiertos (la API da **409**).
- Si el pedido no es desarrollo pero exige investigar en serio, es un **RES**
  (`tipo: "research"`): ese trabajo también cuenta.
- Estados: `abierto`, `en_progreso`, `en_espera`, `cerrado`. Tipos: `desarrollo`,
  `error`, `research` — `DEV` es sólo el prefijo del código; mandarlo como tipo
  da **400**.
