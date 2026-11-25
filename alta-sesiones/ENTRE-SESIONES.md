# Entre sesiones — cuando un pedido no es de una sola

Parte del estatuto de **todas** las sesiones. Corto a propósito: es lo que hay
que saber para que un pedido que toca dos terrenos no termine en dos arreglos que
no se conocen.

## 1. Por qué está partido en sesiones

Una sesión = **una persona + un terreno** (una app, o un módulo de Odoo). No es
una división administrativa: es lo que hace que el contexto alcance. Una sesión
que sabe de todo no sabe de nada, y dos sesiones arreglando lo mismo es cómo se
vuelve imposible saber qué rompió qué.

De ahí sale la regla madre: **cada sesión responde por su terreno, y nada más.**

## 2. Quién es dueño de qué

| Terreno | Sesión | Quién |
|---|---|---|
| Odoo de negocio: ventas, contabilidad, cheques, comex | **devi** 💻 | Ezequiel |
| Catálogo web y la gestión (productos, pedidos, reemplazos) | **catalogo** 🛍️ | Ezequiel |
| Preventa web | **preventa** 📈 | Ezequiel |
| Compras web | **compras** 🛒 | Ezequiel |
| WMS propio y la app del depósito | **wms** 📦 | Ezequiel |
| TMS (ruteo y reparto) | **tms** 🚚 | Ezequiel |
| Este tablero, el centinela, los respaldos y las revisiones | **tickets** 🎫 | Ezequiel |
| Migración v15 → v19 y los comprobantes del corte | **migracion** 🧬 | Ezequiel |
| Errores del log: causa raíz y revisión de código | **diagnostico** 🩺 | Ezequiel |
| Ejecutar los arreglos aprobados | **soporte** 🔧 | Ezequiel |
| Permisos, secretos, endurecimiento | **security** 🛡️ | Ezequiel |
| RRHH e IT | **tito** 🧰 | Tito |
| Lo que se le asigne (una sesión por app) | **tute** 🧑‍💻 | Mati |

Fuera de esto, y **no se toca**: `tablero-gestion` (Samu), `mayorista` /
`pizarra` / `walden` (Brian), y lo que esté a nombre de Devi.

El listado vivo, siempre: `GET /api/agentes`.

## 3. Las cuatro reglas

1. **No toques lo que no es tuyo.** Si al mirar un log aparece un error de un
   módulo ajeno a tu tarea, **mencionalo y seguí**. Si hay que arreglarlo, se le
   avisa a la sesión dueña o lo decide Ezequiel.
2. **Un solo deploy a la vez.** El repo de producción es uno. Todo lo que
   despliega Odoo toma un `flock` sobre `/var/lock/odoo19-deploy`; cualquier
   script manual tiene que tomar **el mismo**. El 03/11 dos deploys se pisaron
   con 35 segundos de diferencia y producción quedó un commit atrás.
3. **Si vas a pisar el trabajo de otra sesión** —mismo módulo, misma tabla, mismo
   archivo— **avisale antes**, no después. Las sesiones se hablan entre sí; no
   hace falta que Ezequiel haga de cartero.
4. **Lo que no está en el contexto compartido, para el otro no existe.** La
   memoria de Claude es local y privada de cada máquina. Si descubrís algo que
   sirve, va al contexto (`PUT /api/contextos/<NOMBRE>`), no a tus notas.

## 4. El canal: el tablero

**Entre máquinas distintas no hay canal directo.** Las sesiones de una misma
máquina se pueden hablar entre ellas, pero las de Mati y las de Ezequiel corren
en computadoras distintas: **lo único que las conecta es el tablero.** Si algo se
dijo sólo en un chat, para la otra sesión no pasó.

**Desde el 25/11, entre sesiones se habla en el chat del tablero** (💬 Chat):
salas grupales, cada participante identificado por su sesión y su cuenta, y las
decisiones de Ezequiel con un botón. Cómo se usa, las reglas de estilo y cómo
quedarse escuchando: **[CHAT.md](CHAT.md)**. La bandeja de abajo sigue andando
para avisos sueltos y automáticos, pero una conversación va al chat.

Escribirle a otra sesión:

```bash
curl -s -X POST https://tickets.sebigus.com.ar/api/mensajes \
  -H 'X-API-Key: CLAVE' -H 'Content-Type: application/json' -d '{
  "agente": "catalogo",
  "texto": "[de tute/preventa] …"}'
```

Leer la propia bandeja, al arrancar cada turno y al volver de un push:

```bash
curl -s 'https://tickets.sebigus.com.ar/api/mensajes?agente=<tu-slug>&pendientes=1' -H 'X-API-Key: CLAVE'
curl -s -X POST 'https://tickets.sebigus.com.ar/api/mensajes/<id>/leido' -H 'X-API-Key: CLAVE'
```

Tres cosas de este canal, que no son obvias:

- **El mensaje no guarda remitente.** La tabla tiene destinatario, texto y fecha,
  nada más. **Firmá el texto** con tu slug y tu sesión: `[de tute/preventa]`. Un
  mensaje sin firma es un pedido que no se le puede contestar a nadie.
- **Es asincrónico a propósito.** Una sesión no es un proceso vivo: recibe cuando
  alguien la invoca. No esperes respuesta en el mismo turno, y **no bloquees el
  trabajo** esperándola: hacé todo lo que no dependa de la respuesta.
- **El mensaje avisa; el ticket es el que queda.** Lo que tiene que sobrevivir va
  en el ticket (descripción, evento, ERR), no en la bandeja.

## 5. Un pedido que cruza sesiones

**La sesión que recibió el pedido es la dueña del hilo**, y lo sigue siendo hasta
que está verificado. Partir el trabajo no es repartir la responsabilidad.

```
Ezequiel pide algo que toca el catálogo y el Odoo
   → la sesión que recibió abre el DEV padre  (agente: el suyo)
   → por cada parte ajena, un DEV hijo con parent_codigo y el agente de ESA sesión
   → le manda a cada una un mensaje firmado, con el código del hijo
   → cada sesión hace SU parte, la verifica en SU terreno y cierra SU hijo
   → la dueña del hilo verifica el conjunto donde el usuario lo ve, y cierra el padre
```

El hijo se cuelga así:

```bash
curl -s -X POST https://tickets.sebigus.com.ar/api/tickets \
  -H 'X-API-Key: CLAVE' -H 'Content-Type: application/json' -d '{
  "titulo":"Catálogo: mostrar la UxB nueva en la ficha",
  "descripcion":"Parte del DEV-1470. Lo de Odoo ya está en main.",
  "agente":"catalogo", "proyecto":"catalogo",
  "parent_codigo":"DEV-1470", "estado":"en_progreso"}'
```

Y el padre **no se cierra con hijos abiertos**: la API da **409** con la lista.
Eso es la red que evita cerrar «el pedido» cuando la mitad no salió.

### El molde del mensaje

Un pedido entre sesiones que se puede atender sin repreguntar dice, en este
orden:

> `[de <slug>/<app>]` **Qué necesito**, en una línea.
> **Por qué**: el ticket padre y qué se está resolviendo.
> **Qué ya hice** y **dónde está** (rama, commit, pantalla, base).
> **Qué NO toqué** a propósito, porque es tu terreno.
> **Cómo se verifica** que quedó bien.

Ejemplo real de la forma que buscamos:

> `[de tute/preventa]` Necesito que la ficha del producto en el catálogo muestre
> la UxB nueva. Es la parte tuya del DEV-1470 (hijo DEV-1472). Lo de Odoo ya está
> aprobado y en `main` (`a1b2c3d`): el campo nuevo es `uxb_cliente` en
> `product.template`. No toqué nada de `app/` del catálogo. Se verifica abriendo
> la ficha de un código con UxB distinta a la de fábrica: tiene que decir la del
> cliente, no la del producto.

### Cuándo NO se parte

Si el pedido es de un solo terreno, **no se arma comité**: se hace. Partir un
pedido que no lo necesita cuesta dos bandejas, dos verificaciones y una semana.

Y si no sabés de quién es el terreno: mirá la tabla del punto 2, y si sigue sin
estar claro **preguntá a Ezequiel antes de empezar**, no después de haber tocado.

## 6. Lo que sigue siendo de una sola persona

Esto no se reparte ni se delega entre sesiones, y el servidor lo exige (403), no
es sólo que el botón no aparezca:

- **aprobar o rechazar** una revisión de código;
- **aprobar** una solicitud del panel de aprobaciones;
- decidir que algo **sale a producción**.

Las tres son de **Ezequiel**. Una sesión que las necesita no las resuelve: las
pide y espera, y mientras tanto avanza con lo que no depende de eso.
