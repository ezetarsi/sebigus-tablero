# Ejecutor de revisiones: cómo se instala

Lo que al aprobar una revisión en el tablero la despliega en el host, actualiza
los módulos y reinicia Odoo. Ver `sebidev-aplicar-revision.py`.

## El modelo (por qué está así)

El tablero **no tiene** llaves del repo ni root en los servidores: sólo dice
"esto está aprobado". El host pollea, se queda con la revisión y ejecuta con sus
propias credenciales. Igual que la sonda, el respaldo nocturno y el vigía.

Cada host declara **qué destinos atiende**. Testing está en la LAN y producción
en Azure, que no llega a la LAN: ningún host puede hacer las dos cosas.
`destinos: []` = este host no aplica nada (a prueba de fallas: instalar el
script no habilita nada).

La toma de una revisión es un `UPDATE` condicional (`POST /{id}/tomar`), no un
read-modify-write: dos hosts que pollean a la vez no pueden quedarse los dos con
la misma. La toma vence a los 40 min para que un host que se murió en medio del
deploy no deje la revisión trabada para siempre.

## Testing prueba EL MERGE, no la rama pelada

A testing entra `origin/main` + la rama, mergeadas ahí mismo en detached HEAD.
Dos razones:

1. La rama sola no es lo que el merge produciría. Si salió de un main viejo, le
   faltan módulos que main ya tiene.
2. La pregunta que hay que contestar es «¿esto es sano para mergear?», y eso se
   contesta mergeando.

Si el merge choca, no se despliega nada y se reporta con los archivos en
conflicto. Ese merge es **local y nunca se pushea**: el merge de verdad a main
viene después, cuando la prueba salió bien.

## Aprobación parcial: mergear y deshacer, no cherry-pick

Si Ezequiel aprueba sólo algunos commits, el host **mergea la rama entera igual**
y después **revierte** los que no entraron, del más nuevo al más viejo.

Se probó primero con `cherry-pick` del subconjunto y se descartó **contra el
repo de verdad**: la rama es larga y `main` se movió, así que el cherry-pick
choca por **contexto** (un `__manifest__.py` que main ya había cambiado) aunque
los commits sean independientes. De 4 pruebas, la que Ezequiel quería hacer
—todo menos un commit— fallaba. Con merge + revert, las mismas 4 salen como
tienen que salir.

Dos cosas que hace el ejecutor y que no son obvias:

- **Un revert puede llevarse puesto un cambio que ya estaba en la base.** Pasó
  en la primera prueba: la rama y main habían subido los dos
  `account_enhancement` de 0.53 a 0.55; el merge dejaba 0.55, pero revertir el
  commit de la rama lo bajaba a **0.53**, deshaciendo también el bump de main.
  Un manifest con versión más baja que la instalada no migra y deja un estado
  que nadie entiende. Por eso `sanear_reverts()`: **si el merge no iba a tocar
  ese archivo, deshacer algo tampoco puede tocarlo** — esos archivos se
  devuelven a como están en la base y queda anotado en la bitácora.
- **El `-u` se recalcula** sobre el árbol final (`modulos_del_arbol`), no sobre
  la lista del revisor: actualizar un módulo que terminó igual que en main es
  reinstalar al aire, y migrar la base de un módulo cuyo código no entró es
  peor.

Que un revert choque es la única señal que importa: significa que algo de lo
aprobado se apoya en lo que no se aprobó. Ahí no se despliega nada.

## El chequeo: qué se puede sacar y qué no

El tablero **no puede contestarlo**: no tiene el repo, y mirar qué archivos
toca cada commit no alcanza (dos que tocan el mismo archivo pueden separarse
igual, y dos que no se tocan pueden chocar por contexto). Lo contesta git, en
el host, y vuelve al tablero.

Cada ciclo del ejecutor, **antes** de aplicar nada, atiende las pruebas
pendientes (`GET /api/revisiones/pruebas`). Todo pasa en una **copia** del repo
(`cp -a` a `/tmp`, que después se borra): probar no puede tocar el repo que
sirve a Odoo ni dejarlo a medio mergear.

Dos preguntas, y la segunda no se deduce de la primera:

1. **Commit por commit**: se mergea la rama y se intenta revertir cada commit
   solo. Si choca, se guarda en qué archivos y qué otros commits los tocan. En
   la ficha sale un ⛓ al lado del hash y el tablero no deja aprobar una
   selección que deja afuera, sola, una pieza atada.
2. **La selección pedida**: se deshacen exactamente esos y se mira si sale.
   Sacar dos juntos puede salir donde cada uno solo choca, y al revés.

Tarda unos 3 segundos para 9 commits. El resultado se reporta con
`POST /api/revisiones/{id}/prueba` y queda en la ficha, con la salida completa.

## Con qué usuario corre cada cosa (ERR-0678: producción caída 4 minutos)

El primer deploy real a producción, el 03/11, falló y **la vuelta atrás dejó
producción sin arrancar**. Dos cosas, y las dos son de este script:

**El `-u` tiene que correr con el usuario de Odoo.** `odoo-bin` se lanzaba como
root y Postgres lo rechazaba: `FATAL: Peer authentication failed for user
"odoo19"`. El `.conf` dice `db_user = odoo19` y no tiene contraseña, así que la
autenticación es **peer**: Postgres mira el usuario del sistema operativo, no
lo que diga el archivo. Peor todavía: al no poder conectarse, Odoo cree que la
base no existe e intenta **crearla**. Ahora va `sudo -u <corre_como>`, con el
usuario declarado en la config (`odoo.corre_como`) o, si falta, el dueño del
repo.

**El árbol tiene que quedar legible para Odoo.** La unidad traía `UMask=0077` y
este script corre como root: el checkout de la vuelta atrás reescribió los 47
archivos del merge con dueño root y modo 600. Odoo corre como `odoo19` y dejó
de poder leer su propio código — **ni con el código viejo arrancaba**. Un
manifest ilegible encima sale como «not installable» y el módulo desaparece
del grafo, que es la peor forma de fallar porque parece otra cosa.

Tres cosas lo cierran, y ninguna sobra:

1. `UMask=0022` en la unidad **y** `os.umask(0o022)` en el script: lo segundo
   vale aunque alguien lo corra a mano.
2. `acomodar_permisos()` después de **cada** cosa que toca el árbol — el merge,
   los reverts, los `reset --hard`, el `clean` — devuelve el árbol a su dueño.
   Al dueño el modo 600 no lo molesta.
3. `exigir_arbol_legible()`: le pregunta al sistema, corriendo un `find
   ! -readable` **como el usuario de Odoo**, que es la única respuesta que
   vale. Si queda algo ilegible y no lo puede arreglar, **no sigue**.

Un deploy que falla tiene que ser inocuo: vuelve atrás y no pasa nada. Lo que
tiró producción no fue el deploy fallido, fue el ejecutor dejando archivos que
Odoo no podía leer.

**El respaldo se crea en 600 a propósito.** Bajar el umask a 0022 habría dejado
un dump entero de producción —clientes, CUITs, comprobantes— legible para
cualquier usuario del server. Lo que protege un archivo es su modo, no el
umask que había. Como además vive en un directorio 700 de root, `postgres` no
lo puede abrir: para restaurarlo hay que pasárselo por la entrada, y el propio
ejecutor lo deja escrito en la bitácora:

```bash
cat /mnt/datos/respaldos/antes-de-revision-N-....dump | sudo -u postgres pg_restore -d odoo_prod --clean --if-exists --no-owner --no-acl
```

## Un solo deploy a la vez (el choque del 03/11)

El ejecutor y un deploy manual de otra sesión se pisaron en el mismo repo con
**35 segundos de diferencia**: el ejecutor mergeó sobre un `origin/main` que ya
era viejo, pisó el working tree que el otro deploy acababa de dejar, y al
fallar volvió el código a esa base vieja — dejando producción **un commit
atrás** de lo que tenía.

Tres cosas, y las tres hacen falta:

- **Candado compartido.** `flock` exclusivo y **no bloqueante** sobre
  `/var/lock/odoo19-deploy`, el mismo archivo que toman los deploys manuales.
  Se toma antes de mirar siquiera qué hay aprobado y se suelta al final; si
  está tomado, el ciclo no hace nada y vuelve en cinco minutos. El archivo
  queda en 666 a propósito: no guarda nada y lo tiene que poder tomar un
  deploy que no corra como root.
- **La base no se puede mover.** `fetch` al empezar, y antes de mergear y otra
  vez antes de pushear se comprueba que `origin/main` siga donde estaba. Si se
  movió, se aborta sin tocar nada. Y antes de pararse en la base se exige que
  el HEAD del server sea **ancestro** de ella: si no lo es, alguien desplegó
  algo que no está pusheado y `reset --hard origin/main` se lo borraría.
- **Volver atrás es volver a lo que había.** Al HEAD que el server tenía al
  arrancar, no a `origin/main`. Volver a la base fue lo que dejó producción
  atrasada.

Pendiente, de diagnóstico: cuando el `-u` falla, la salida dice «el -u no
escribió nada» porque Odoo escribe en su `logfile`, no en stdout. El error de
verdad hay que ir a buscarlo a `/var/log/odoo19/odoo19.log`. El ejecutor
debería adjuntar esa cola cuando el `-u` devuelve distinto de cero.

## Qué cuenta como "salió bien"

Tres cosas, en orden, y las tres tienen que dar:

1. el `-u` de los módulos devuelve 0 (salida vacía con código 0 **es** éxito en
   este proyecto: el `-u` casi no escribe cuando sale bien);
2. Odoo contesta en su puerto;
3. el log **no** dice `Some modules are not loaded`.

La tercera no es de adorno. Un módulo que no carga no tira el servidor:
`/web/login` contesta 200 igual y la pantalla del módulo simplemente no está.
Es el peor modo de falla porque parece éxito. Si falla cualquiera de las tres,
el ejecutor vuelve el código, reinicia y reporta FALLO.

Dos trampas que mordieron al probarlo y que están resueltas en el código:

- **El puerto.** La config decía 8069 (el default de Odoo) y odoo19 en testing
  está en el 8079; en el 8069 hay otra instancia, de otra sesión. El chequeo le
  preguntaba al vecino. Ahora el puerto se lee del `.conf` de Odoo
  (`puerto_de()`): un puerto escrito a mano en dos lugares se desfasa.
- **La hora del log.** Odoo loguea en **UTC** y el sistema está en ART, así que
  filtrar el log por hora local dejaba pasar tres horas de historia vieja. Se
  anota dónde **termina** el archivo antes de reiniciar y se lee sólo lo que se
  agregó (`fin_del_log()`).

## Testing (192.168.30.85) — INSTALADO

Testing está endurecido: **no hay sudo sin clave**, así que el ejecutor corre
como `sebigus-sv`, el mismo usuario del servicio y del repo. Por eso vive en el
home y no en `/usr/local/sbin`, y el disparador es cron y no un timer de systemd.

    ~/sebidev-aplicar-revision.py        el ejecutor
    ~/sebidev-aplicar-revision.json      config (600)
    ~/.sebidev-aplicar.env               la clave API (600, fuera del crontab)
    ~/correr-aplicar-revision.sh         lo que llama el cron (700)
    ~/aplicar-revision.log               log, rota solo a los 2 MB
    crontab: */5 * * * *

La clave va en el `.env` y no en el crontab porque el crontab se lista con
`crontab -l`.

Reinicio: `~/reiniciar_odoo.sh`, que hace `kill -9` y deja que systemd lo
levante (`Restart=on-failure` no agarra una salida limpia, pero sí un kill).
Es lo que permite reiniciar sin sudo.

## Qué revisa ANTES de tocar la base

Con el árbol ya mergeado y **antes** del `-u` —el último momento en que abortar
sale gratis— se comprueba que ningún módulo instalado se quede sin sus
dependencias. Si falta una y el módulo **no** está en la lista del `-u`, frena:
ése se apagaría en silencio. Si el módulo **sí** está en la lista, sólo avisa,
porque Odoo instala esa dependencia sola.

Existe porque el 03/11 el merge estaba limpio, el `-u` devolvió 0 y Odoo
contestó 200, pero `comex` y `pedidos_internos` no cargaron: en main sus
manifests habían ganado dependencias que esa base no tenía (ERR-0658). Para
cuando el chequeo del log lo detectó, el `-u` ya había migrado la base — y eso
**no vuelve atrás**. De ahí la regla: lo que se puede detectar antes del `-u`,
se detecta antes del `-u`.

## La vuelta atrás devuelve el CÓDIGO, no la base

Dicho explícito porque la primera versión decía "el servidor quedó como estaba"
y era falso. Lo que vuelve: el árbol (`reset --hard` + `clean -fdX`, que borra
los `__pycache__` que si no dejan directorios de módulo sin manifest). Lo que
**no** vuelve: las migraciones que el `-u` ya aplicó. En producción, por eso,
hay un `pg_dump -Fc` obligatorio antes del `-u` y la ruta queda en el informe.

Y la vuelta atrás se verifica igual de fuerte que el deploy (reinicio + HTTP +
log): reportar como sana una vuelta que dejó el server roto es peor que fallar.

## Producción (Azure) — INSTALADO, falta la llave de escritura

    /usr/local/sbin/sebidev-aplicar-revision        el ejecutor (root)
    /etc/sebidev-aplicar-revision.json              config (640)
    /etc/sebidev-aplicar-revision.env               la clave API (600)
    /usr/local/sbin/sebidev-reiniciar-odoo19.sh     systemctl restart odoo19
    sebidev-aplicar-revision.timer                  cada 5 min

En producción corre como **root** por timer de systemd (igual que el vigía), no
por cron: acá sí hay sudo. Por eso `psql_como: postgres` en la config — root no
tiene rol en postgres (`FATAL: role "root" does not exist`), y eso apareció
probando el camino en seco, antes de que hubiera algo que desplegar.

El orden del deploy a producción, y cada paso está donde está por una razón:

1. `main` al día y **merge local**. Si choca, no se sube nada.
2. Chequeo de dependencias (lo de arriba).
3. `git push --dry-run`: comprueba la credencial **antes** de tocar la base. Sin
   esto, el primer aviso de que la llave no sirve llegaría con producción ya
   migrada.
4. `pg_dump -Fc` de `odoo_prod` a `/mnt/datos/respaldos`.
5. `-u`, reinicio y las tres pruebas.
6. **Recién ahí** el push de verdad. Si el deploy sale mal, `main` queda limpio:
   no hay nada que revertir en el repo, porque nunca se subió.

Si el push falla después de un deploy sano, se vuelve el código y se reinicia:
antes producción como estaba que producción corriendo algo que no está en main.

### Lo único que falta: la llave de escritura

Está generada en el server (`/root/.ssh/github_ettt_push`, la privada no sale de
ahí). Falta pegar la pública en GitHub → repo `ettt` → Settings → Deploy keys →
Add deploy key, **con "Allow write access" tildado**. Después: verificar con
`git push --dry-run` y poner `permite_push: true` en la config.

## Producción — el porqué del bloqueo anterior

Falta una credencial de escritura en el repo. La llave de los servidores es de
sólo lectura; GitHub lo dice textual:

    ERROR: The key you are authenticating with has been marked as read only.

Sin eso el ejecutor **no mergea y no finge**: un merge local sin push dejaría
`main` atrasado respecto de lo que corre en producción, que es exactamente la
trampa de «desplegado ≠ implementado». El script lo reporta como fallo con ese
texto y no toca nada.

Para habilitarlo hay que elegir entre un PAT de alcance fino con
`contents:write` sólo en `ettt` (revocable, y no es una llave de máquina) o una
deploy key con escritura. Las dos le dan al server poder de reescribir el repo,
así que es decisión de Ezequiel. Después: `permite_push: true` y completar el
merge con push.

## Probado el 02/11/2026 contra la rama real de Tito

Con la revisión 1 real (`hr_tito` 50339fd7), aprobada en forma temporal y sin
módulos para que no hubiera migración de base, devuelta exacto a su estado
anterior al terminar.

| caso | resultado |
|---|---|
| rama fuera de la lista blanca | frenó |
| head aprobado que ya no está en origin | frenó (la aprobación es de un **hash**, no de un nombre de rama) |
| `destinos: []` | no aplicó nada |
| sin clave API | no arrancó |
| repo sucio | no pisa nada |
| merge limpio + reinicio + HTTP | 17 segundos |
| módulos sin cargar | FALLO y vuelta atrás sola, verificada |

El merge de `hr_tito` en `main` sale **limpio**: 43 archivos, +1812 −629.

## Pendiente que descubrió esa prueba (ver ERR-0658)

Testing no se puede poner al día con main sólo haciendo checkout del código:
está clavado en `31d488c` y con `7ea0c92` se apagan `comex`, `hr_enhancement` y
`pedidos_internos`, porque sus dependencias nuevas (`ventas_por_cartera`,
`reloj_horas`, `sales_dashboard`) no están instaladas en `odoo_test`. Eso alcanza
a cualquier deploy automático que mergee con main, no sólo al de Tito.
