# Fichas por terreno — para llenar `ESTATUTO-PLANTILLA.md`

Una ficha por terreno. Se copian los valores en la ficha del punto 1 de la
plantilla y en los bloques `{{…}}` del cuerpo. **Relevado en el servidor el
20/11/2026**, no de memoria.

Lo común a todas (no se cambia nunca):

| Placeholder | Valor |
|---|---|
| `{{PERSONA}}` | Matías «Tute» Oviedo |
| `{{EMOJI}}` | 🧑‍💻 |
| `{{SLUG}}` | `tute` |
| `{{GIT_NAME}}` | Matías Oviedo |
| `{{GIT_EMAIL}}` | matias.oviedo@sebigus.com.ar |
| `{{SESION_DUENA}}` | ver la columna «sesión dueña» de cada ficha |

`{{REPO_DETALLE}}` **para cualquier app web** (catálogo, preventa, compras,
tablero, TMS-web) es siempre el mismo, así que va acá y no se repite en cada
ficha:

> Desde el **20/11/2026 cada app web tiene su repo privado** en
> `github.com/ezetarsi`. Clonás, trabajás en tu rama `tute_<app>/<tema>` y
> **pusheás tu rama**; a la rama base no se pushea.
>
> | App | Repo (SSH) | Rama base |
> |---|---|---|
> | Catálogo web | `git@github.com:ezetarsi/sebigus-catalogo.git` | `master` |
> | Preventa web | `git@github.com:ezetarsi/sebigus-preventa.git` | `main` |
> | Compras web | `git@github.com:ezetarsi/sebigus-compras.git` | `master` |
> | Tablero SebiDev | `git@github.com:ezetarsi/sebigus-tablero.git` | `main` |
> | WMS (web + app) | `git@github.com:ezetarsi/sebigus-wms.git` | `main` |
> | TMS (web) | `git@github.com:ezetarsi/sebigus-tms.git` | `integracion` |
>
> **Pero el repo no es el deploy, y esto es lo que más se confunde**: estas apps
> **no tienen** el circuito de revisiones de `ettt`. Tener tu rama arriba no pone
> nada en ningún servidor: lo que sale lo manda Ezequiel con el script de la app.
> El repo es historia y respaldo; tu trazabilidad sigue siendo el **ticket**, con
> el hash de tu rama escrito ahí. Si además tocás módulos de Odoo, eso sí va por
> `ettt`, con su sesión, su rama y su revisión.

> **El slug es siempre `tute`**, en todas sus sesiones. Lo que distingue una
> sesión de otra es `{{PROYECTO}}`. Razón dura: el mapa rama → sesión del tablero
> manda las decisiones de sus revisiones al slug `tute`; con otro slug, los
> tickets quedarían en un agente y las aprobaciones en otro.

**Dominios públicos** (nginx en producción, verificado): `odoo.sebigus.com.ar`
(Odoo), `catalogo.` (8095), `preventa.` (8096), `compras.` (8101), `tickets.`
(8098), `tms.` (8099), `wms-staging.` (8169). `tablero-gestion.` (8100) **no es
nuestro**: es el tablero de logística de Samu.

---

## 1 · Odoo — un módulo del repo `ettt`

Es el único terreno que pasa por el **circuito de revisiones**. En la plantilla:
**dejar el punto 6, borrar el 6bis.**

| Placeholder | Valor |
|---|---|
| `{{APP}}` | Odoo · módulo `<módulo>` (ej. `hr_enhancement`, `sale_enhancement`) |
| `{{PROYECTO}}` | el nombre del módulo (ej. `hr_enhancement`) |
| `{{RAMA_PREFIJO}}` | `tute_<módulo>` → p. ej. `tute_hr_enhancement/faltas` |
| `{{CARPETA_LOCAL}}` | su clon de `ettt` (recomendado: `C:\ettt`; el de Ezequiel está en `C:\tmp\et`, que es temporal y no conviene copiar) |
| `{{REPO}}` | `git@github.com:ezetarsi/ettt.git`, base `main` — 142 módulos |
| `{{TESTING}}` | **su** Odoo de pruebas: `http://192.168.30.85:8091` · base `tute_test` (con `/opt/odoo19/pruebas_tute/probar.sh`). El 8079 · `odoo_test` es el del circuito de revisiones |
| `{{PROD}}` | `https://odoo.sebigus.com.ar` · base `odoo_prod` — **sin acceso** |
| `{{BASE}}` | PostgreSQL. Testing: `odoo_test` (peer auth con `sebigus-sv`, sin contraseña) |
| `{{README}}` | el `README.md` del módulo, y `C:\odoo19\DESPLIEGUE.md` |
| `{{USUARIO_SERVICIO}}` | `odoo19` (prod) — en testing corre como `sebigus-sv` |
| sesión dueña | depende del módulo: **Devi** (ventas, contabilidad, cheques, comex), **Tito** (`hr_*`, `it_*`), **wms** (`wms_*`, `stock_*`), **tms** (`tms_service`), **ui-ux** (`web_*`) |

`{{AMBIENTES}}`:

> | | Producción | Testing | Copia de producción |
> |---|---|---|---|
> | URL | `https://odoo.sebigus.com.ar` | `http://192.168.30.85:8079` | `http://192.168.30.85:8169` |
> | Base | `odoo_prod` | `odoo_test` | `odoo_copia` (neutralizada) |
> | Conf | `/etc/odoo19.conf` (prod) | `/etc/odoo19.conf` (testing) | `~/odoo_copia/odoo_copia.conf` |
> | Código | `/opt/odoo19/custom_addons/ettt`, rama `main` | el mismo path en testing | — |
> | Log | `/var/log/odoo19/odoo19.log` | `/var/log/odoo19/odoo19.log` | `~/odoo_copia/odoo_copia.log` |
>
> Cada instancia tiene `dbfilter` fijo a **una** base, así que el puerto te dice
> en cuál estás: no hay selector. En testing además viven la **v15 viva** (8069,
> `sólo lectura`, es el histórico de verdad: nunca se escribe ni se usan copias
> `v15ref`/`prod_ref`) y las pruebas de RRHH de Tito (8089).

`{{REPO_DETALLE}}`:

> ```bash
> git clone git@github.com:ezetarsi/ettt.git C:/ettt     # tu llave en tu GitHub
> cd C:/ettt && git checkout -b tute_<módulo>/<tema> origin/main
> ```
> Un módulo de Odoo es **una carpeta de primer nivel** del repo, y es la unidad
> que el deploy actualiza con `-u`: los módulos que toca tu push son los que el
> host va a actualizar. Tocar dos módulos en un push es duplicar el riesgo del
> deploy.

`{{PROD_EXCEPCION}}`: *(borrar la línea; no hay excepción)*

---

## 2 · Catálogo web

En la plantilla: **borrar el punto 6, dejar el 6bis.**

| Placeholder | Valor |
|---|---|
| `{{APP}}` | Catálogo web |
| `{{PROYECTO}}` | `catalogo` |
| `{{RAMA_PREFIJO}}` | `tute_catalogo` |
| `{{CARPETA_LOCAL}}` | **`C:\odoo19`** — sí, la carpeta se llama `odoo19` y adentro vive el catálogo (`app/`). Es histórico; no la renombres, los scripts la tienen escrita |
| `{{REPO}}` | `sebigus-catalogo`, base `master`. El deploy es `desplegar.sh`, aparte del repo |
| `{{TESTING}}` | `http://192.168.30.85:8095` |
| `{{PROD}}` | `https://catalogo.sebigus.com.ar` |
| `{{BASE}}` | SQLite · `data/catalogo.db` en cada servidor |
| `{{README}}` | `C:\odoo19\README.md` |
| `{{USUARIO_SERVICIO}}` | `catalogo` (prod) |
| sesión dueña | **catalogo** 🛍️ (la de Ezequiel) |

`{{AMBIENTES}}`:

> | | Producción | Testing |
> |---|---|---|
> | URL | `https://catalogo.sebigus.com.ar` | `http://192.168.30.85:8095` |
> | Máquina | `191.239.245.105` | `192.168.30.85` |
> | Carpeta | `/opt/catalogo`, usuario `catalogo` | `/home/sebigus-sv/catalogo` |
> | Arranque | `systemctl restart catalogo` | `./arrancar.sh` |
> | Base | `/opt/catalogo/data/catalogo.db` | `data/catalogo.db` |
> | Odoo que lee | `odoo_prod` (misma máquina) | el que diga su `.env` |
>
> Los dos **no están montados igual** y producción está mejor (usuario de
> servicio, systemd, sólo localhost detrás del proxy); testing quedó con el
> layout viejo, todo bajo el usuario personal.

`{{DEPLOY}}`:

> ```bash
> cd C:/odoo19
> ./desplegar.sh testing      # sale sin preguntar, cuantas veces haga falta
> ./desplegar.sh prod         # pide confirmación escrita y respalda antes
> ```
> Manda **sólo `app/`**. La base nunca viaja en ninguna dirección: para llevar
> datos de producción a pruebas está `./refrescar-testing.sh`, que además los
> neutraliza.

`{{PROD_EXCEPCION}}`: *(borrar la línea)*

---

## 3 · Preventa web

En la plantilla: **borrar el punto 6, dejar el 6bis.**

| Placeholder | Valor |
|---|---|
| `{{APP}}` | Preventa web |
| `{{PROYECTO}}` | `preventa` |
| `{{RAMA_PREFIJO}}` | `tute_preventa` |
| `{{CARPETA_LOCAL}}` | `C:\preventa` |
| `{{REPO}}` | `sebigus-preventa`, base `main`. El deploy es `tar` + `ssh`, aparte del repo |
| `{{TESTING}}` | `http://192.168.30.85:8096` |
| `{{PROD}}` | `https://preventa.sebigus.com.ar` |
| `{{BASE}}` | SQLite · `/mnt/datos/preventa` (prod), `data/` (testing) |
| `{{README}}` | `C:\preventa\README.md` — largo y vale cada línea |
| `{{USUARIO_SERVICIO}}` | `preventa` (prod) |
| sesión dueña | **preventa** 📈 / **catalogo** 🛍️ (hoy las lleva Ezequiel) |

`{{AMBIENTES}}`:

> | | Producción | Testing |
> |---|---|---|
> | URL | `https://preventa.sebigus.com.ar` | `http://192.168.30.85:8096` + túnel |
> | Carpeta | `/opt/preventa`, usuario `preventa` | `/home/sebigus-sv/preventa` |
> | Datos | `/mnt/datos/preventa` | `data/` |
> | Arranque | `preventa.service` | `arrancar.sh` + crontab |
> | Sync con Odoo | `preventa-sync.timer` (15 min) + `preventa-latido.service` (10 s) | crontab cada 15 min |
> | Odoo que lee | **v19 `odoo_prod`**, misma máquina | **v15 por SSH** |
>
> **`/salud` dice a qué Odoo está leyendo cada una. Miralo antes de sacar
> conclusiones**: las dos instalaciones no leen la misma realidad.

`{{DEPLOY}}`:

> ```bash
> cd C:/preventa
> tar --exclude='__pycache__' -cz app tools requirements.txt \
>   | ssh sebigus-sv@192.168.30.85 'tar -xz -C /home/sebigus-sv/preventa'
> # y reiniciar allá
> ```
> **No hay script de deploy a producción**: hoy lo hace la sesión dueña. Si tu
> cambio tiene que salir a prod, se pide — no lo improvises con `scp`.
>
> Dos trampas del arranque, las dos ya pasaron: se arranca con
> `servir.py --preventa-web` y **no** con `uvicorn app.main:app`, porque el
> catálogo corre en la misma máquina y su `pkill -f 'uvicorn app.main'` **mataba
> también la preventa**; y al matar el proceso por SSH, `pkill -f "port 8096"`
> **se mata a sí mismo** (el patrón está en la propia línea del shell remoto).

`{{PROD_EXCEPCION}}`: «La preventa es de **sólo lectura** sobre Odoo, con una
sola excepción: la aprobación financiera de un pedido. Cualquier otra escritura
hacia Odoo es un error, no una función nueva.»

---

## 4 · Compras web

En la plantilla: **borrar el punto 6, dejar el 6bis.**

| Placeholder | Valor |
|---|---|
| `{{APP}}` | Compras web |
| `{{PROYECTO}}` | `compras` |
| `{{RAMA_PREFIJO}}` | `tute_compras` |
| `{{CARPETA_LOCAL}}` | `C:\compras` (repo git, remoto `sebigus-compras`) |
| `{{REPO}}` | `sebigus-compras`, base `master`; el deploy manda **el commit**, no el árbol |
| `{{TESTING}}` | `http://192.168.30.85:8101` |
| `{{PROD}}` | `https://compras.sebigus.com.ar` |
| `{{BASE}}` | SQLite · `data/` (no viaja nunca) |
| `{{README}}` | `C:\compras\README.md` |
| `{{USUARIO_SERVICIO}}` | `compras` (prod, en `/mnt/datos/compras`) |
| sesión dueña | **compras** 🛒 |

`{{AMBIENTES}}`:

> | | Producción | Testing |
> |---|---|---|
> | URL | `https://compras.sebigus.com.ar` | `http://192.168.30.85:8101` |
> | Carpeta | `/mnt/datos/compras`, usuario `compras` | `/home/sebigus-sv/compras` |
> | Arranque | `compras.service` | `arrancar.sh` |
>
> **Compras no tiene usuarios propios**: autentica contra la base de la
> **preventa**, y un `admin` de preventa es admin acá. Si andás tocando permisos,
> tenelo presente: el usuario que ves no vive en esta app.

`{{DEPLOY}}`:

> ```bash
> cd C:/compras
> ./desplegar.sh testing
> ./desplegar.sh prod     # pide escribir «producción», respalda y verifica la versión
> ```
> Viaja el **commit** (`git archive`): lo que no está commiteado no sale, y el
> script te frena si hay cambios sueltos. La carpeta `data/` nunca viaja.

`{{PROD_EXCEPCION}}`: *(borrar la línea)*

---

## 5 · Tablero de tickets (SebiDev)

En la plantilla: **borrar el punto 6, dejar el 6bis.**

| Placeholder | Valor |
|---|---|
| `{{APP}}` | Tablero de tickets |
| `{{PROYECTO}}` | `tickets` |
| `{{RAMA_PREFIJO}}` | `tute_tickets` |
| `{{CARPETA_LOCAL}}` | `C:\tickets` |
| `{{REPO}}` | `sebigus-tablero`, base `main` |
| `{{TESTING}}` | **no hay**: el tablero vive sólo en producción |
| `{{PROD}}` | `https://tickets.sebigus.com.ar` (8098, usuario `tickets`) |
| `{{BASE}}` | SQLite · `/opt/tickets/data/tickets.db` |
| `{{README}}` | `C:\tickets\README.md` + `INSTRUCCIONES-AGENTES.md` |
| `{{USUARIO_SERVICIO}}` | `tickets` |
| sesión dueña | **tickets** 🎫 |

`{{AMBIENTES}}`: «**Una sola instalación, y es producción.** `C:\tickets\desplegar.sh`
está **obsoleto** (apunta al server viejo y aborta a propósito). El tablero lo
usan todas las sesiones y el centinela: un cambio mal hecho acá no rompe una
pantalla, rompe el sistema de trabajo de todos.»

`{{DEPLOY}}`: «Se despliega a `/opt/tickets` en `191.239.245.105` y se reinicia
`tickets.service`. **`data/` no se manda jamás**: ahí viven los tickets y los
usuarios de verdad. Hoy lo hace la sesión dueña; se pide.»

`{{PROD_EXCEPCION}}`: *(borrar la línea)*

---

## 6 · WMS (depósito)

Mixto: los módulos de Odoo (`wms_*`, `stock_wms`, `stock_erp`) van por el repo
`ettt`, y la web del WMS por su propio camino. En la plantilla: **dejar el punto
6** si la sesión toca los módulos; dejar el 6bis si toca la web.

| Placeholder | Valor |
|---|---|
| `{{APP}}` | WMS · `<módulo o web>` |
| `{{PROYECTO}}` | `wms` |
| `{{RAMA_PREFIJO}}` | `tute_wms` |
| `{{CARPETA_LOCAL}}` | `C:\wms` (web, app Android, docs) + el clon de `ettt` (módulos) |
| `{{REPO}}` | `ettt` para los módulos; `sebigus-wms` (base `main`) para la web y la app |
| `{{TESTING}}` | `https://wms-staging.sebigus.com.ar` → base `wms_staging` |
| `{{PROD}}` | el Odoo de producción (`odoo.sebigus.com.ar`) |
| `{{BASE}}` | PostgreSQL · `wms_staging` (copia neutralizada de `odoo_prod`) |
| `{{README}}` | `C:\wms\docs\` |
| `{{USUARIO_SERVICIO}}` | `wmsstg` |
| sesión dueña | **wms** 📦 |

`{{AMBIENTES}}`: «El staging del WMS es una **copia neutralizada de producción**
servida en `https://wms-staging.sebigus.com.ar` (puerto 8169 **en la máquina de
producción**, red aislada, usuario `wmsstg`, conf `/mnt/datos/wms-staging/odoo.conf`).
Es la copia más parecida a la realidad que vas a tener. Dos avisos: la copia
**tiene datos reales** —entre ellos permisos y datos de RRHH que en producción ya
se quitaron—, y el servicio que la **refresca** (`wms-staging-copia`) hoy está
caído, así que **la copia puede ser vieja: mirá la fecha antes de concluir algo**.»

`{{DEPLOY}}` (para la web del WMS): «Hoy la despliega la sesión dueña; se pide.
Los módulos van por el circuito de revisiones del repo `ettt`.»

`{{PROD_EXCEPCION}}`: *(borrar la línea)*

---

## 7 · TMS (transporte)

Mixto también: la web del TMS es Node y vive aparte; `tms_service` es un módulo
de Odoo en `ettt`.

| Placeholder | Valor |
|---|---|
| `{{APP}}` | TMS · `<web o tms_service>` |
| `{{PROYECTO}}` | `tms` |
| `{{RAMA_PREFIJO}}` | `tute_tms` |
| `{{CARPETA_LOCAL}}` | `C:\tms` (web) + el clon de `ettt` (`tms_service`) |
| `{{REPO}}` | `sebigus-tms` (base `integracion`; Node, drizzle) y `ettt` para `tms_service` |
| `{{TESTING}}` | local (`npm run dev`); no hay instalación de pruebas en el server |
| `{{PROD}}` | `https://tms.sebigus.com.ar` (8099, usuario `tms`, `/opt/tms`) |
| `{{BASE}}` | la del TMS en el server (`/opt/tms`); el ruteo lo da `osrm.service` |
| `{{README}}` | `C:\tms\README.md`, `SPEC.md`, `AGENTES.md` |
| `{{USUARIO_SERVICIO}}` | `tms` |
| sesión dueña | **tms** 🚚 |

`{{AMBIENTES}}`: «**Una sola instalación, y es producción**
(`https://tms.sebigus.com.ar`, 8099, usuario `tms`, `/opt/tms`). No hay testing en
el server: se prueba local con `npm run dev`. El ruteo lo calcula
`osrm.service` —el mapa vial del AMBA— en `127.0.0.1:5000`: si los tiempos salen
raros, mirá ahí antes que en el código.»

`{{DEPLOY}}`: «Hoy lo despliega la sesión dueña; se pide. `tms_service` (el módulo
de Odoo) va por el circuito de revisiones del repo `ettt`.»

`{{PROD_EXCEPCION}}`: *(borrar la línea)*

---

## Lo que NO es de ninguna sesión nuestra

No se toca, no se despliega, no se «arregla de paso». Si aparece un problema, se
menciona y listo:

| Qué | De quién |
|---|---|
| `tablero-gestion.sebigus.com.ar` (8100, usuario `samu`) | Samu — logística |
| `mayorista` (8789), `pizarra` (8787), `walden` | Brian — proyecto Walden |
| `et_devi` y lo que esté a nombre de **Devi** | la sesión de Devi |
| `sebifood` (8097 en testing) | demo del comedor, sin usuarios |
| Los módulos `hr_*` / `it_*` | Tito — salvo que el pedido sea para Tute |
