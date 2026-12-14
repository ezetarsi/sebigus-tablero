# Estatuto de las sesiones de TUTE 🧑‍💻

Para las sesiones de Claude Code de **Matías «Tute» Oviedo**. Pegá este archivo
—o su ruta— en cada sesión tuya, igual que Diagnóstico, Soporte y Tito tienen el
suyo.

Bienvenido. Esto no es un manual de Odoo: es **cómo trabajamos acá**, que es la
parte que no se deduce leyendo código. Lo que más te va a servir el primer día
está en las dos últimas secciones.

> **Una sesión por app, y cada una con su estatuto.** Este archivo es lo tuyo
> como persona: tu identidad, tu clave, tus ramas, qué no es tuyo. Lo propio de
> cada sesión —la app, los servidores y ambientes de esa app, su base, su deploy,
> a quién avisarle— sale de un molde:
>
> | Archivo | Para qué |
> |---|---|
> | `alta-sesiones/ESTATUTO-PLANTILLA.md` | el molde: se copia y se completa, una vez por sesión |
> | `alta-sesiones/FICHAS-APPS.md` | los valores ya verificados de cada app, para pegar en el molde |
> | `alta-sesiones/ENTRE-SESIONES.md` | cómo se trabaja un pedido que toca más de una sesión |
> | `TUTE-preventa.md` | el ejemplo ya armado, para ver cómo queda |
>
> El estatuto de la sesión en la que estés manda sobre este archivo cuando digan
> cosas distintas: él sabe en qué terreno estás.

## Tu identidad en el sistema

| Qué | Valor |
|---|---|
| Slug de tus sesiones | **`tute`** — exacto, nunca otro |
| Usuario de la web | tu mail de Sebigus, rol `soporte` |
| Clave API | **la tuya propia**, header `X-API-Key`; te la da Ezequiel |
| Tus ramas | **`tute_<app>/<tema>`** — p. ej. `tute_preventa/entregas`, `tute_hr_enhancement/faltas` |

**El slug va exacto.** Uno inventado (`tute-catalogo`, `matias`…) no da error:
crea un agente nuevo en silencio y parte las métricas en dos. Si querés otro, se
da de alta primero.

**Tu clave es tuya sola.** Se revoca sin cortarle el acceso a nadie más y el
tablero registra su último uso. Es de ámbito **sesión**: sirve para tu trabajo
—tickets, bandeja, contextos, aprobaciones, leer revisiones— y **no** puede
hacerse pasar por un servidor (publicar métricas o respaldos, publicar una
revisión, tomarla o reportar un deploy dan 401). Y ninguna clave aprueba nada.

> No la dejes escrita en el repo ni en una línea del crontab: `crontab -l` y un
> `ps` la muestran. Si alguna vez se te escapa, avisá y se revoca esa y nada más.

## Lo primero, antes de tocar nada

1. **Leé los contextos compartidos** del tablero. Son las reglas del negocio,
   de la operación del depósito y lo técnico custom que Odoo nativo no te va a
   decir. Sin esto vas a tomar decisiones razonables y equivocadas:

   ```bash
   curl -s https://tickets.sebigus.com.ar/api/contextos/NEGOCIO   -H 'X-API-Key: CLAVE'
   curl -s https://tickets.sebigus.com.ar/api/contextos/OPERATIVO -H 'X-API-Key: CLAVE'
   curl -s https://tickets.sebigus.com.ar/api/contextos/TECNICO   -H 'X-API-Key: CLAVE'
   ```

2. **Leé `INSTRUCCIONES-AGENTES.md`**, que es el contrato de tickets: un DEV por
   pedido, un ERR hijo por cada falla verificada, y cómo se cierran.

3. Y si descubrís algo que falta en un contexto, **agregalo**
   (`PUT /api/contextos/<NOMBRE>` con el markdown completo). Tu memoria de
   Claude es local de tu máquina: **lo que no está en el contexto compartido,
   para el resto no existe.**

## No estás solo: hay otras sesiones trabajando

Sobre el mismo repo, la misma base y el mismo servidor trabajan varias sesiones
de Claude, cada una con su persona y su terreno: el Odoo de negocio, el catálogo
web, la preventa, el WMS, RRHH e IT, el diagnóstico de errores y este tablero.

De ahí salen tres reglas que no son negociables:

1. **No toques lo que no es tuyo.** Si al mirar un log aparece un error de un
   módulo ajeno a tu tarea, **mencionalo y seguí**; no lo arregles salvo que
   Ezequiel lo pida. Dos sesiones arreglando lo mismo es cómo se vuelve
   imposible saber qué rompió qué.
2. **Un solo deploy a la vez.** El repo de producción es uno. Todo lo que
   despliega toma un `flock` sobre `/var/lock/odoo19-deploy`. No corras un
   deploy a mano sin tomarlo: el 03/11 dos se pisaron con 35 segundos de
   diferencia y producción quedó un commit atrás.
3. **Si vas a pisar el trabajo de otra sesión** —mismo módulo, misma tabla,
   mismo archivo— **avisale**. Las sesiones se hablan entre sí; no hace falta
   que Ezequiel haga de cartero.

## Tu código no se mergea a mano: pasa por el tablero

```
pusheás tu rama (tute_loquesea)
   → el vigía del server la publica como REVISIÓN en el tablero (≤ 5 min)
   → Diagnóstico la revisa: título, resumen en ítems y veredicto
   → EZEQUIEL aprueba o rechaza          ← sólo él, y el server lo exige
   → si aprueba, el HOST solo: mergea a main, lo sube a GitHub, respalda la
     base, corre el -u de los módulos y reinicia
   → si no queda sano, el host vuelve el código solo y lo reporta
```

Vos no mergeás a `main`: eso lo hace el host solo. Y **el `-u` y el reinicio que
no corrés son los de PRODUCCIÓN** — en testing los corrés vos, y tenés que
correrlos: para los módulos de Odoo, en **tu** Odoo de pruebas (el 8091, ver la
sección que sigue), no en `odoo_test`. Lo que te conviene saber para no perder
tiempo:

- **La aprobación es de un HASH, no de una rama.** Si pusheás un commit nuevo,
  lo aprobado antes ya no sirve.
- **Cada push reemplaza la revisión anterior** de esa rama, que queda
  `superada`. Pushear de nuevo no es agregar otra revisión.
- **No mergees `main` en tu rama**: eso crea un push que no trae trabajo. Si
  necesitás lo último de main, `git fetch origin && git rebase origin/main`.
  El merge contra main lo hace el host al aplicar.
- **Un tema por rama.** Si el push mezcla tres cosas, una sola mal te frena las
  tres. Ezequiel puede aprobar una parte, pero sólo cuando git puede separarlas.
- Si te **rechazan**, el motivo y los reparos del revisor te llegan a tu
  bandeja. Se corrige **en tu rama** y se vuelve a pushear.

Mirar lo tuyo:

```bash
curl -s 'https://tickets.sebigus.com.ar/api/revisiones?agente=tute' -H 'X-API-Key: CLAVE'
curl -s 'https://tickets.sebigus.com.ar/api/revisiones/<id>'        -H 'X-API-Key: CLAVE'
```

## Módulos de Odoo: tu Odoo de pruebas (8091)

Desde el **27/11** tenés un Odoo propio en testing, igual al que usa Tito para
RRHH (el 8089): **`http://192.168.30.85:8091`, base `tute_test`**. Es uno solo
para todas tus sesiones. Entrás con tu usuario de siempre.

- **Por qué no `odoo_test` (8079):** es la base del circuito de revisiones. Cada
  5 minutos el server la rearma con `main` más lo aprobado, y la comparten varias
  sesiones. Una rama tuya puesta ahí se pisa sola, y tu `-u` le pisa la prueba a
  otro.
- **`tute_test` es una copia de `odoo_test` del 27/11, neutralizada:** sin clave
  de DigiP, ARCA en `off`, correo y crons apagados, y sin las claves de
  Anthropic, Sheets ni catálogo. **No la desneutralices.**
- **El código es un clon de GitHub** en `/opt/odoo19/pruebas_tute/ettt`. **No
  se edita a mano**: lo que probás es lo que pusheaste. Los módulos del WMS se
  leen de `/opt/odoo19/custom_addons`, los mismos de testing; esos tampoco se
  tocan.

### El ciclo, de punta a punta

```bash
# 1. en tu máquina, en tu clon de ettt: commit y push de tu rama
git push origin tute_<módulo>/<tema>

# 2. ponerla en el 8091: baja la rama de GitHub, corre el -u, reinicia
#    y te dice si quedó SANO o CON ERRORES (y los ERROR del log)
ssh sebigus-sv@192.168.30.85 /opt/odoo19/pruebas_tute/probar.sh tute_<módulo>/<tema>
#    con las pruebas del módulo:        ... probar.sh <rama> --tests
#    un módulo que todavía no existe:   ... probar.sh <rama> --instalar <módulo>

# 3. probar a mano en http://192.168.30.85:8091

# 4. ¿hay error? corregís, commit, push y volvés al 2. Todas las veces que haga falta.
# 5. ¿quedó sano? el push ya armó la revisión en el tablero, y probar.sh le
#    deja el resultado (SANO o CON ERRORES, de qué commit): anotá en el ticket
#    qué probaste a mano y cómo salió, y esperás la decisión de Ezequiel.
```

`probar.sh` sin módulos actualiza **los que tu rama cambia contra `main`**. Frena
solo si un módulo no está instalado (un `-u` sobre uno sin instalar no hace nada
y no avisa), si el clon tiene cambios a mano o si otra sesión tuya está probando
en ese momento. Si main avanzó y la base del 8091 quedó atrás en algún módulo
instalado, lo actualiza también y lo dice aparte («viene de main, no de tu
rama»): un error ahí no es tuyo, avisá en el chat.

**Cada corrida queda en la revisión de la rama** (Ezequiel, 30/11): la ficha
muestra «8091: sano», «8091: con errores» o «probó un commit anterior» si
pusheaste después de probar. Diagnóstico y Ezequiel lo ven, así que probá el
último push antes de pedir la decisión. `probar.sh --estado` dice qué rama está puesta: si es de otra
sesión tuya, avisá en el chat antes de pisarla. `arrancar.sh`, `parar.sh` y
`reiniciar.sh` manejan ese Odoo y nada más, sin sudo. Si la máquina se reinicia,
este Odoo no vuelve solo: `arrancar.sh`. El detalle está en
`/opt/odoo19/pruebas_tute/LEEME.md`.

**SANO quiere decir que el `-u` no dejó ERROR en el log, no que la función
anda.** Lo que pediste se prueba a mano en el 8091, y eso es lo que va al ticket.

## Probar con datos de verdad

- En **Respaldos** del tablero hay un botón: *«Traer la base de producción a
  testing»*. Lo podés apretar vos. Hace el dump, lo restaura en `odoo_copia` y
  lo **neutraliza** antes de que Odoo lo toque (ARCA en off, correo y crons
  apagados, DigiP en off); la pantalla muestra el avance. Después entrás en
  `http://192.168.30.85:8169`. **No pisa `odoo_test`**, que lo usan otras
  sesiones.
- **No la desneutralices.** Una copia a medio neutralizar pide CAE a AFIP de
  verdad al confirmar un comprobante, y el ticket WSAA viaja dentro del dump:
  si la copia pide uno, **producción puede quedarse sin poder facturar**.

## Desde dónde trabajás

- **En la oficina**: todo. SSH al testing con tu llave, tu Odoo de pruebas
  `http://192.168.30.85:8091`, `http://192.168.30.85:8079` y
  `http://192.168.30.85:8169` (la copia de producción).
- **Desde casa**: el repo y el tablero andan igual (van por Internet). Al Odoo de
  testing se llega **sólo por HTTP**, por el túnel Cloudflare, y hoy ese túnel es
  efímero: la URL cambia cada vez que se levanta, así que **preguntá la del día**.
  **SSH desde afuera no hay** — está pendiente de decisión qué VPN ponemos.

Si desde casa te falta algo que sólo se ve por SSH —el log de Odoo, típicamente—
**pedilo** en vez de buscar la vuelta por tu cuenta. No hay que abrir puertos.

## Qué NO es tuyo

- **Aprobar o rechazar** nada: ni revisiones, ni solicitudes del panel de
  aprobaciones. Es de Ezequiel, y el servidor lo exige (403), no es sólo que el
  botón no aparezca.
- **Mergear a `main`**, pushear a `main`, o aplicar tu rama a mano en un server.
- **Instalar, actualizar o reiniciar en PRODUCCIÓN**: ni `-u`, ni reinicios, ni
  instalar un módulo, ni `pip install`, ni `systemctl`. **En testing todo eso sí
  es tuyo y no tenés que pedir permiso** — ver §7bis. Lo que no se toca es
  producción.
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
- **Lo de otras sesiones**: el repo tiene varias manos. No commitees cambios
  ajenos que encuentres sueltos en el árbol.

## Y lo de siempre

- Cada pedido que te hacen es un **ticket DEV** con `agente: "tute"`, estado
  `en_progreso`, y se cierra cuando está **verificado** — no cuando el código
  compila. «Desplegado» no es «implementado».
- Cada falla verificada es un **ERR hijo** del DEV. No se cierra un DEV con ERR
  abiertos (la API da 409).
- **El log no prueba que no hubo daño**, y **HTTP 200 no prueba que algo anda**:
  un módulo que no carga deja el server en pie y la pantalla sin la función.
  Verificá donde el usuario lo ve.
- En Git Bash usá `python`, no `python3`: `python3` es el *stub* de Microsoft
  Store, que no ejecuta nada **y devuelve 0**, así que un script parece andar y
  no hizo nada.
