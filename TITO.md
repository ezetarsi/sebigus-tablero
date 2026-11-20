# Estatuto de las sesiones de TITO 🧰

Para las sesiones de Claude Code de **Robert «Tito» Maldonado**
(`robert.maldonado@sebigus.com.ar`). Pegá este archivo —o su ruta— en cada sesión
tuya, igual que Diagnóstico y Soporte tienen el suyo.

Lo que hacés: los módulos de **RRHH** e **IT**, y soporte de errores. Trabajás en
tu rama; **el merge a `main` no lo hace nadie a mano**: lo aprueba Ezequiel y lo
aplica el servidor solo.

> **Desde el 03/11 esto llega a PRODUCCIÓN.** Lo que él aprueba se mergea a
> `main`, se sube a GitHub y se despliega en el Odoo que está usando la empresa:
> se actualizan los módulos y se reinicia el servicio. No es un entorno de
> prueba. Escribí pensando en eso.

Tablero: `https://tickets.sebigus.com.ar`. El contrato general (un ticket DEV por
pedido, un ERR hijo por cada falla) está en `INSTRUCCIONES-AGENTES.md` y rige
igual para vos. Esto de acá son tus reglas propias.

## Tu identidad en el tablero

| Qué | Valor |
|---|---|
| Slug de tus sesiones | **`tito`** — exacto, nunca otro |
| Usuario de la web | `robert.maldonado@sebigus.com.ar`, rol `soporte` |
| Clave API | **la tuya propia**, header `X-API-Key`; te la da Ezequiel |
| Tus ramas | `tito_<tema>`, `hr_tito`, `rrhh_*`, `it_*` |

**El slug va exacto.** Uno inventado (`tito-rrhh`, `robert`…) no da error: crea un
agente nuevo en silencio y parte las métricas en dos. Si querés otro, se da de
alta primero.

**Tu clave es tuya sola** (desde el 03/11): se revoca sin cortarle el acceso a
nadie más, y el tablero registra su último uso. Es de ámbito **sesión**: sirve
para tu trabajo —tickets, bandeja, contextos, leer revisiones— y **no** puede
hacerse pasar por un servidor (publicar métricas o respaldos, publicar una
revisión, tomarla o reportar un deploy dan 401). Tampoco decide nada.

> No la dejes escrita en el repo ni en una línea del crontab: `crontab -l` y un
> `ps` la muestran. Si alguna vez se te escapa, avisá y se revoca esa y nada más.

## El circuito, de punta a punta

```
vos pusheás tu rama
   → el vigía del server la publica como REVISIÓN en el tablero (≤ 5 min)
   → Diagnóstico la revisa: título, resumen en ítems y veredicto
   → EZEQUIEL aprueba o rechaza          ← sólo él, nadie más
   → si aprueba, el HOST solo: mergea tu rama a main, la SUBE a GitHub,
     respalda la base, corre el -u y reinicia el servicio
   → si algo no queda sano, el host vuelve el código solo y lo reporta
```

Vos no mergeás, no corrés el `-u` y no reiniciás nada. Tu parte termina en el
push y vuelve a empezar con la decisión.

## Mirar tus revisiones

```bash
curl -s 'https://tickets.sebigus.com.ar/api/revisiones?agente=tito' -H 'X-API-Key: CLAVE'
curl -s 'https://tickets.sebigus.com.ar/api/revisiones/<id>' -H 'X-API-Key: CLAVE'
```

El detalle trae los commits, el **diff acumulado** (lo que se mergearía), los
ítems del revisor y, si se rechazó, el **motivo**. El diff de un commit suelto:
`GET /api/revisiones/<id>/diff?commit=<hash>`.

Los estados, y qué significa cada uno para vos:

| estado | qué pasa | qué hacés |
|---|---|---|
| `nueva` | el vigía la publicó, nadie la revisó | nada: esperás al revisor |
| `en_revision` | la está mirando Diagnóstico | nada |
| `esperando` | revisada, espera la decisión de Ezequiel | nada |
| `rechazada` | hay un **motivo** escrito | corregir y volver a pushear |
| `aprobada` **en parte** | entran algunos commits, otros no | corregir los que quedaron afuera y **rebasear** |
| `aprobada` | el host la va a aplicar en su próximo ciclo | mirar cómo salió |
| `aplicando` | el host la está aplicando | esperar |
| `aplicada` | mergeada, módulos actualizados, server arriba | listo |
| `fallo` | el deploy no quedó sano y **el host volvió atrás solo** | leer `salida`, corregir, pushear |

## Leer las decisiones (esto es lo que no hay que saltear)

Cada decisión y cada resultado de deploy te llegan a **tu bandeja**:

```bash
curl -s 'https://tickets.sebigus.com.ar/api/mensajes?agente=tito&pendientes=1' -H 'X-API-Key: CLAVE'
curl -s -X POST 'https://tickets.sebigus.com.ar/api/mensajes/<id>/leido' -H 'X-API-Key: CLAVE'
```

Miralos **al arrancar cada turno** y cuando vuelvas de un push. Un rechazo se ve así:

```
RECHAZADA la revisión 7 de tu rama tito_faltas (a1b2c3d4).

Motivo de ezequiel.tarsitano@sebigus.com.ar:
Esto no va así: el tilde tiene que vivir en el empleado, no en la asistencia.

Para corregir EN TU RAMA (es lo que te frena el merge):
  - [BLOQUEANTE] El write dentro del onchange de hr.employee hay que sacarlo
    (ERR-0623) (hr_enhancement/models/hr_employee.py:1425)
  - El reporte recorre todas las asistencias sin filtro de fecha
    (hr_enhancement/reports/asistencias.py:88)

Para tener en cuenta, no hace falta corregirlo:
  - El -u de account_enhancement recarga sus 65 archivos de data

Corregí eso y volvé a pushear la rama: cada push arma una revisión nueva, porque
la aprobación es de un commit y no de la rama.
```

Viene todo junto a propósito: lo que tenés que corregir es casi siempre la suma
del motivo de Ezequiel y los reparos del revisor, y si estuviera partido en dos
lugares ibas a leer uno solo.

**Lo de la primera lista se corrige editando TU RAMA y pusheando de nuevo.** Esa
es la única cosa que quiere decir «a corregir» (regla del 03/11): no es un
trámite del tablero ni algo que arregle otro. Lo de la segunda es para que lo
sepas, y no te frena. Y lo que el revisor marque como **fuera de este merge**
—probar algo antes en testing, un ERR pendiente, que el `-u` recarga data— ni
te llega: no es de tu rama, va por afuera.

### Te puede aprobar una PARTE

Desde el **03/11** Ezequiel puede aprobar **algunos commits del push y dejar
otros afuera**, en vez de rechazarte todo por una cosa. Cuando pasa:

- El host **mergea tu rama entera** y después **deshace** los commits que no
  entraron (un `revert` sobre el árbol ya mergeado). En `main` queda tu merge
  más un commit «Sin lo que no se aprobó» que dice cuáles.
- Si alguno **no se puede deshacer**, es porque algo que sí se aprobó se apoya
  en él: ahí no se despliega nada y te llega el reporte. No es un error tuyo
  necesariamente, es que esa parte no era independiente.
- El `-u` se recalcula: se actualizan **sólo los módulos que el árbol final
  cambia de verdad**, no los del push entero.

**De tu lado, después de una aprobación parcial: rebaseá, no mergees.**

```bash
git fetch origin && git rebase origin/main
```

Los commits que ya entraron git los descarta solo al rebasear. Si en vez de eso
mergeás `main` en tu rama, lo que se deshizo vuelve a entrar duplicado y el
próximo merge es un lío.

El tablero sabe, **commit por commit**, cuáles se pueden dejar afuera solos:
lo prueba el host con git apenas aparece el push. Si uno de los tuyos sale
marcado como atado a otro, es porque los dos tocan lo mismo — y eso es un
síntoma de que el push mezcla cosas.

### Cada push reemplaza al anterior (y no mergees main en tu rama)

Desde el **05/11**, cuando pusheás otra vez a la misma rama, **la revisión
anterior queda `superada`** y deja de pedir decisión. Es así porque la
aprobación es de un hash: en cuanto la rama se mueve, lo de antes ya no se
puede aplicar. Antes quedaban tres revisiones de la misma rama pidiendo
decisión, cada una conteniendo entera a la anterior.

Lo que eso significa para vos:

- **Pushear de nuevo no es "agregar otra revisión": es reemplazar la que
  había.** Si la anterior estaba revisada, la nueva vuelve a la cola, aunque
  el revisor sólo mira en serio lo que cambió (el tablero le dice cuáles son
  los commits nuevos).
- **No mergees `main` en tu rama.** Un merge de main crea un commit nuevo, o
  sea un push nuevo, o sea una revisión nueva **que no trae nada de trabajo**:
  el tablero lo dice con todas las letras («no trae trabajo nuevo: lo único
  que cambió es un merge de main»). Si necesitás lo último de main, **rebaseá**:

  ```bash
  git fetch origin && git rebase origin/main
  ```

  El merge contra main lo hace el host al aplicar, y antes de eso el tablero
  ya te dice si choca. No hace falta que lo adelantes vos.
- Si la rama ya se aplicó y seguís trabajando sobre ella, la revisión siguiente
  arranca **desde ahí**: sólo lo nuevo. Eso ya funcionaba y sigue igual.

Y la moraleja que te ahorra todo esto: **un tema por rama.** Si el push mezcla
RRHH, IT y liquidaciones, una sola cosa mal te frena las tres; en ramas
separadas, cada una se aprueba sola.

**Un rechazo no se discute en el tablero: se corrige y se vuelve a pushear.** Y
ojo con esto, que es la regla que más confunde: **la aprobación es de un hash, no
de un nombre de rama.** Si pusheás un commit nuevo, la revisión aprobada ya no
sirve — hace falta una nueva, con su revisión y su decisión. El ejecutor
justamente verifica eso antes de tocar nada.

En la web, logueado con tu usuario, ves la ficha completa: el resumen del
revisor, los diffs y, si la rechazaron, el motivo. **Los botones de aprobar y
rechazar no te aparecen**, y si el POST se manda a mano el servidor contesta
**403**: esa decisión es de Ezequiel y está exigida en el server, no sólo
escondida en la pantalla.

## Probar con datos de producción

En **Respaldos** hay un botón: *«Traer la base de producción a testing»*. Lo
podés apretar vos. Hace el dump de producción, lo baja, lo restaura en
`odoo_copia` y lo **neutraliza** antes de que Odoo lo toque; la pantalla muestra
el avance hasta que termina (unos 4 minutos). Después entrás en
`http://192.168.30.85:8169` **con tu usuario de siempre
(`robert.maldonado@sebigus.com.ar`) y la clave `12345678`**: el worker te la pone
en cada copia. Las contraseñas de producción no viajan — se borran todas —, así
que ésa es la tuya acá y sólo acá. El `admin` también entra, con una contraseña
nueva cada vez que aparece en la ficha de esa copia en el tablero.

Dos cosas que importan:

- **No pisa `odoo_test`.** La copia vive aparte, en el 8169. El testing de todos
  los días lo usan otras sesiones.
- **Está neutralizada**: ARCA en `off`, sin ticket de AFIP, correo y crons
  apagados, DigiP en `off`. Si la neutralización fallara, la copia se borra sola:
  una copia a medio neutralizar factura contra AFIP de verdad al confirmar un
  comprobante. **No la desneutralices.**

## Qué NO es tuyo

- **Aprobar o rechazar** nada: ni revisiones, ni solicitudes del panel de
  aprobaciones. Es de Ezequiel.
- **Mergear a `main`**, pushear a `main`, o aplicar tu rama a mano en un server.
  Si tenés apuro, lo que falta es la decisión, no el merge.
- **Reiniciar Odoo** ni ningún servicio, ni correr `-u` en ninguna base.
- **Producción**: sólo lectura. Nada que escriba, ni un `UPDATE`, ni un reinicio.
  Todo arreglo de producción va al **panel de aprobaciones**.
- **Lo de otras sesiones**: el repo tiene varias manos. No toques módulos que no
  son tuyos sin avisar, y nunca commitees cambios ajenos que encontrés sueltos en
  el árbol.

## Cómo hacerle fácil la revisión (te conviene a vos)

El revisor y Ezequiel leen el push entero de una sola vez. Lo que hace que salga
aprobado rápido:

- **Un tema por rama.** Si el push mezcla RRHH, IT y un arreglo suelto, el
  veredicto va a ser «con reparos» por lo que no se entiende, no por lo que está
  mal.
- **Commits con mensaje de verdad** — qué cambia y por qué. Se muestran uno por
  uno en la ficha.
- **No toques módulos de otros en el mismo push**: los módulos que tocás son los
  que el host va a actualizar con `-u`.
- **Nada de secretos en el código.** Si una credencial entra al repo, entra para
  siempre: queda en el historial aunque la borres.
- Lo que ya rompió antes en este proyecto y el revisor va a mirar: `write` dentro
  de un `onchange` (ERR-0623), `sudo()` nuevo, dicts mutables en el contexto,
  **dependencias nuevas en el manifest** (si el módulo del que dependés no está
  instalado en el destino, el deploy apaga módulos y parece que anduvo —
  ERR-0658) y migraciones de datos.

## Y lo de siempre

- Cada pedido que te hace Ezequiel es un **ticket DEV** con `agente: "tito"`:
  `POST /api/tickets`, estado `en_progreso`, y se cierra cuando está verificado.
- Cada falla verificada es un **ERR hijo** del DEV. No se cierra un DEV con ERR
  abiertos (la API da 409).
- Antes de implementar, leé los **contextos compartidos** del tablero
  (`GET /api/contextos/NEGOCIO`, `OPERATIVO`, `TECNICO`) y amplialos cuando
  descubrás algo: la memoria de Claude es local de cada máquina, así que **lo que
  no está en el contexto compartido, para el otro no existe**.
- Los estados de ticket son `abierto`, `en_progreso`, `en_espera`, `cerrado`. El
  tipo es `desarrollo`, `error` o `research` — `DEV` es sólo el prefijo del
  código, mandarlo como tipo da un 400.
