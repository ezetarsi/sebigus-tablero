# Para mandarle a Mati

> Texto listo para copiar y pegar (mail o WhatsApp). Lo único que no va acá es
> **su clave del tablero**: ésa se la pasás por un canal aparte, nunca junto con
> el resto ni por el mismo medio.

---

Mati, ya está todo armado para que arranques. Leelo entero una vez, son 5
minutos, y después queda de referencia.

## Cómo trabajamos

Todo pedido es un **ticket** en el tablero SebiDev: https://tickets.sebigus.com.ar
Ahí viven los tickets, los tres contextos (negocio, operativo, técnico) y los
mensajes entre sesiones. Un ticket se cierra **cuando está verificado donde el
usuario lo ve**, no cuando compila.

Vas a tener **dos sesiones de Claude Code**, una por terreno: **WMS** (depósito)
y **TMS** (reparto y ruteo). Son dos sesiones separadas a propósito: cada una
sabe de lo suyo y no se mete en lo ajeno.

## Lo que tenés que hacer una vez

1. **Subí tu llave pública a tu cuenta de GitHub** (`TutteOviedo`): es la misma
   que ya nos pasaste (`SHA256:hia5JQLo34auUEy3ccsdjt7xXN91j/TBSCBngbQlAuA`), y
   va en GitHub → Settings → SSH and GPG keys. En los servidores ya está puesta;
   lo único que falta es eso, que es de tu cuenta y lo hacés vos.
2. **Aceptá las invitaciones** a los repos (te llegan por mail).
3. **Guardá tu clave del tablero** (te la paso aparte). Es tuya, ámbito sesión:
   no la pegues en ningún archivo del repo ni la compartas.
4. **Volvé a poner tus contraseñas** de catálogo y preventa de producción: yo las
   sobreescribí cuando configuraba los accesos, así que las que elegiste ya no
   valen. Cambialas vos y no me las digas.
5. **Configurá tu identidad de git** en cada carpeta:
   ```
   git config user.name  "Matías Oviedo"
   git config user.email "matias.oviedo@sebigus.com.ar"
   ```

## Tus accesos a los servidores

Ya están hechos, con la llave que pasaste. No hace falta contraseña.

| Dónde | Cómo entrás | Qué tenés |
|---|---|---|
| Producción | `ssh tute@191.239.245.105` | usuario propio, **sin sudo**, home `/mnt/datos/tute` |
| Testing | `ssh sebigus-sv@192.168.30.85` | cuenta compartida del equipo, con tu llave propia |
| Odoo v15 (el que la empresa usa hoy) | **no tenés, y es a propósito** | si necesitás un dato de ahí, pedilo |

**Producción se mira, no se toca.** Tu usuario no puede leer las bases de las
apps ni sus `.env`, y eso está así a propósito: no es desconfianza, es que un
error ahí lo paga la empresa facturando. Si para resolver algo necesitás leer
algo que no alcanzás, pedilo y se evalúa; no hay que forzar nada.

## Cómo se crea cada sesión

Son tres pasos, y el único que hacés a mano es el tercero.

**1 · Cloná el repo**

```
git clone git@github.com:ezetarsi/sebigus-wms.git C:/wms
git clone git@github.com:ezetarsi/sebigus-tms.git C:/tms
```

**2 · Abrí Claude Code en esa carpeta.** Ahí hay un `CLAUDE.md` que la sesión lee
sola: es el **estatuto del terreno** (qué es la app, qué leer primero, dónde
corre, cómo se despliega, qué no se toca). No lo escribas vos ni lo cambies sin
avisar: lo comparten tus sesiones y las mías.

**3 · Pegá el bloque de abajo como primer mensaje.** Eso le da la **identidad**
(quién es, su slug, sus ramas), que no puede vivir en el repo justamente porque
el repo es compartido. Reemplazá `<TU CLAVE>` por la que te paso aparte.

### Bloque del WMS

```
Sos mi sesión de WMS. Trabajás en eso y nada más.

Tablero SebiDev: https://tickets.sebigus.com.ar · header X-API-Key: <TU CLAVE>
  slug/agente: tute   ·   proyecto: wms   ·   ramas: tute_wms/<tema>

Antes de hacer nada, en este orden:
1. Leé el CLAUDE.md de esta carpeta: es el estatuto del terreno (qué leer
   primero, dónde corre, ambientes, bases, deploy y qué no se toca). Si no
   está, pedímelo.
2. Leé los tres contextos del tablero: GET /api/contextos/NEGOCIO, /OPERATIVO y
   /TECNICO. El OPERATIVO es el que más te va a servir: es la operación del
   depósito.
3. Mirá tu bandeja: GET /api/mensajes?agente=tute&pendientes=1, y marcá leído lo
   que leas (POST /api/mensajes/<id>/leido).
4. Abrí el ticket del pedido: POST /api/tickets con agente tute, proyecto wms,
   estado en_progreso. Se cierra cuando está verificado, no cuando compila.

Lo que no se negocia: no toco nada fuera del WMS —lo menciono y sigo—; no
mergeo ni pusheo a main; en TESTING instalo, actualizo (-u) y reinicio lo que
haga falta, sin pedir permiso; en PRODUCCIÓN nada de eso y no entro: ni -u, ni
reinicios, ni instalaciones —eso lo aprueba Ezequiel y lo aplica el host solo—;
nada de secretos en el repo; y si un pedido toca otra app, no lo agarro: abro
un ticket hijo para esa sesión y le aviso por el tablero.
```

### Bloque del TMS

```
Sos mi sesión de TMS. Trabajás en eso y nada más.

Tablero SebiDev: https://tickets.sebigus.com.ar · header X-API-Key: <TU CLAVE>
  slug/agente: tute   ·   proyecto: tms   ·   ramas: tute_tms/<tema>

Antes de hacer nada, en este orden:
1. Leé el CLAUDE.md de esta carpeta: es el estatuto del terreno (qué leer
   primero, dónde corre, ambientes, bases, deploy y qué no se toca). Si no
   está, pedímelo.
2. Leé los tres contextos del tablero: GET /api/contextos/NEGOCIO, /OPERATIVO y
   /TECNICO.
3. Mirá tu bandeja: GET /api/mensajes?agente=tute&pendientes=1, y marcá leído lo
   que leas (POST /api/mensajes/<id>/leido).
4. Abrí el ticket del pedido: POST /api/tickets con agente tute, proyecto tms,
   estado en_progreso. Se cierra cuando está verificado, no cuando compila.

Lo que no se negocia: no toco nada fuera del TMS —lo menciono y sigo—; no
mergeo ni pusheo a main; en TESTING instalo, actualizo (-u) y reinicio lo que
haga falta, sin pedir permiso; en PRODUCCIÓN nada de eso y no entro: ni -u, ni
reinicios, ni instalaciones —eso lo aprueba Ezequiel y lo aplica el host solo—;
nada de secretos en el repo; y si un pedido toca otra app, no lo agarro: abro
un ticket hijo para esa sesión y le aviso por el tablero.
```

## Tus ramas

Siempre `tute_<app>/<tema>`: `tute_wms/calles`, `tute_tms/ruteo`. El prefijo no
es cosmético: el tablero manda las revisiones de una rama a su dueño leyendo ese
prefijo, así que una rama con otro nombre queda huérfana. Y **nunca pushees a la
rama base** (`main` en WMS, `integracion` en TMS): subís tu rama y listo.

Ojo con una confusión típica: **tener tu rama arriba no despliega nada.** Las
apps web no tienen circuito automático; lo que sale a los servidores lo mando yo.
Para los módulos de Odoo (repo `ettt`) sí hay circuito: pusheás tu rama, se
publica una revisión, se revisa, **la apruebo yo** y recién entonces el servidor
mergea y actualiza solo. Vos no mergeás, no corrés `-u`, no reiniciás servicios.

## Lo que no se toca

- **Producción es de sólo lectura.** No se entra a escribir, ni "para probar".
- **Nada de secretos en el repo.** Si una credencial entra, queda en el historial
  aunque la borres y hay que rotarla.
- **Lo que no es de tu terreno no se toca**: si te cruzás un error de otra app,
  lo mencionás y seguís. Si el pedido necesita otra app, no lo agarrás vos: abrís
  un ticket hijo para esa sesión y le avisás por el tablero.
- Los módulos de Odoo del WMS (`wms_*`, `stock_*`) y el `tms_service` **no viven**
  en los repos de las apps: viven en `ettt`.

Cualquier cosa que no esté acá, preguntame antes de inventar.
