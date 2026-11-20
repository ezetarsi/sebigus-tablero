# Alta de una persona nueva en el sistema de sesiones

Cómo dejar una máquina trabajando igual que la de Ezequiel. Escrito para el alta
de Tito (2026-09-15) y repasado con la de Tute (2026-11-18).

El orden importa: cada paso depende del anterior.

---

## 0. Lo que tiene que traer la persona

Sin esto no se arranca:

| Qué | Cómo lo saca |
|---|---|
| Su llave pública SSH | `ssh-keygen -t ed25519 -C "su.mail@sebigus.com.ar"`, con passphrase. Se manda **sólo** `~/.ssh/id_ed25519.pub` |
| Desde dónde va a trabajar | Oficina, casa, o las dos. Define si hace falta VPN |
| Nombre del equipo y usuario de Windows | Define si le sirven las rutas tal cual |
| Su usuario de GitHub | Para invitarlo al repo |
| Nombre y mail para firmar commits | Sin esto git aborta el commit |
| Qué slug y emoji quiere para sus sesiones | Hay que darlos de alta antes del primer ticket |

---

## 1. Software de base

Medido sobre lo que usan los scripts del proyecto, no sobre lo que se suele pedir:

- **Git Bash** (los scripts son `bash`, y en Windows es lo único que los corre).
- **Python 3.12**. Ojo con una trampa: en Git Bash, `python3` suele ser el *stub*
  de Microsoft Store, que no ejecuta nada y **devuelve 0**, así que un script
  parece andar y no hizo nada. Verificar con `python --version` y usar `python`,
  no `python3`.
- **OpenSSH** (viene con Git Bash) y **curl**.
- **Claude Code** con la cuenta propia de la persona.

No hacen falta Node ni `gh`.

---

## 2. Configuración de Claude Code

### 2.1 Global

Copiar `settings.json.plantilla` a `~/.claude/settings.json` y reemplazar
`PEGAR_LA_CLAVE_DEL_TABLERO` por la clave API.

Lo que hay que entender de esa plantilla, no copiarla a ciegas:

- **`crossSessionInbound: "accept"` es imprescindible.** Sin eso no le llegan
  los mensajes de otras sesiones, y el circuito Diagnóstico → Soporte no
  funciona. Es la línea que más silenciosamente rompe todo si falta.
- **`permissions.defaultMode: "dontAsk"` + `Bash(*)`** es lo que hace que las
  sesiones no pregunten nada. Es una decisión de riesgo, no una configuración
  técnica: si la persona nueva todavía no conoce el terreno, conviene arrancar
  en el modo que pregunta y aflojarlo después.
- **`effortLevel: "xhigh"`** consume rápido. Con cuenta propia no afecta a
  nadie más, pero conviene saberlo.
- La plantilla **no trae** `autoMode`: ese bloque describe la red, los hosts
  confiables y qué es producción **en la máquina de Ezequiel**. Hay que
  escribirlo de nuevo para la máquina nueva, no copiarlo.

### 2.2 Por proyecto

En cada carpeta de trabajo, `.claude/settings.json` con
`proyecto.settings.json.plantilla` y **el slug de esa sesión**. Es lo único que
separa la telemetría por agente: sin esto, todo el consumo aparece junto.

---

## 3. El hook de arranque

El hook (`hooks/sesion-inicio.sh`) le da a cada sesión el estado de su bandeja
al arrancar, y le recuerda re-armar el vigía.

1. Copiar `hooks/entorno.conf` con la BASE y la clave de esa persona.
2. Copiar `hooks/sesiones.conf.ejemplo` a `hooks/sesiones.conf`.
3. Registrarlo en el `.claude/settings.json` del proyecto, como `SessionStart`.
4. **Abrir cada sesión una vez**, mirar la última línea de
   `hooks/sesion-inicio.log` y pegar ese `session_id` en `sesiones.conf` con su
   slug. Recién después de reiniciar la sesión, el hook le habla.

> El paso 4 no se puede saltear ni adelantar: el `session_id` lo genera Claude
> Code al crear la sesión, así que no existe antes. Y si falta, **el hook sale
> en silencio, sin un solo error** — es exactamente la falla que tuvo la versión
> vieja, que tenía un `session_id` clavado en el fuente.

---

## 4. Accesos

- **SSH**: agregar su `.pub` a `~/.ssh/authorized_keys` de los servidores que
  vaya a tocar. Nunca compartir una llave entre dos personas: se pierde el
  rastro de quién entró, y revocarle a uno se la revoca a los dos.
- **Repo**: invitarlo como colaborador y que configure su identidad de git
  **en cada clon**:
  ```
  git config user.name  "Nombre Apellido"
  git config user.email "su.mail@sebigus.com.ar"
  ```
- **Tablero**: tres cosas, y las tres antes del primer ticket:
  - **usuario propio** de la web (rol `soporte`: ve todo, no decide nada);
  - **clave API propia**, ámbito **sesión** (desde el 03/11/2026 no hay clave
    compartida). Se revoca de a una, el tablero registra su último uso, y con
    una de sesión los endpoints de host dan 401 — eso es correcto, no es tu
    trabajo. **Ninguna clave aprueba nada**;
  - **slug propio** dado de alta. Un slug inventado no da error: crea un agente
    nuevo en silencio y parte las métricas en dos.
- **Ramas vigiladas**: si va a tocar el repo, hay que agregar su patrón de ramas
  en **tres lugares**, o sus pushes no se publican como revisión y nadie se
  entera: `patrones` en `/etc/sebidev-vigia-ramas.json`, `ramas` en
  `/etc/sebidev-aplicar-revision.json`, y el mapa `revision_agentes` del tablero
  (rama → slug, que es a quién se le avisa la decisión).
- **Red**: el testing (`192.168.30.85`) está en la LAN de la empresa, que tiene
  salida a Internet pero **no entrada**. Hoy **no hay VPN**:
  - **desde la oficina**: todo — SSH con su llave, `http://192.168.30.85:8079`
    (y `:8169` la copia de producción);
  - **desde afuera**: sólo HTTP, y sólo por el **túnel Cloudflare**, que hoy es
    *efímero*: la URL `*.trycloudflare.com` cambia en cada arranque y no tiene
    autenticación propia. **SSH desde afuera no hay.**

  Para el trabajo diario eso alcanza más de lo que parece —su estatuto no lo
  manda a reiniciar nada ni a correr `-u`, y la copia de producción se trae con
  un botón del tablero—, pero si va a trabajar de casa en serio **hay que
  decidir una VPN** (ver el ticket del alta).

---

## 4bis. Su estatuto

Cada persona tiene el suyo, al lado de éste: `TITO.md`, `TUTE.md`. Y **cada
sesión de esa persona tiene el suyo**, porque lo que cambia entre una sesión y
otra son los datos duros del terreno (servidores, ambientes, base, deploy, a
quién avisarle), que es justo donde una sesión se equivoca sola:

| Archivo | Qué es |
|---|---|
| `ESTATUTO-PLANTILLA.md` | el molde de un estatuto de sesión: se copia y se completa su ficha. **Control final: `grep -n "{{"` no tiene que devolver nada** — un placeholder sin llenar no da error, la sesión lee «producción» donde debería haber una ruta y actúa |
| `FICHAS-APPS.md` | los valores ya verificados de cada terreno (Odoo-módulo, catálogo, preventa, compras, tablero, WMS, TMS), listos para pegar en el molde |
| `ENTRE-SESIONES.md` | el mapa de quién es dueño de qué y cómo se trabaja un pedido que cruza sesiones. Es parte del estatuto de **todas** |
| `ARRANQUE-SESIONES.md` | el bloque de ~10 líneas que se **pega** al crear cada sesión: le da la identidad, que no puede vivir en el repo porque el repo es compartido. El terreno lo pone el `CLAUDE.md` de cada app |
| `PARA-MATI.md` | el mensaje listo para mandarle a él: qué hacer una vez, cómo clona, qué pega y qué no se toca. La clave va por un canal aparte |
| `../TUTE-preventa.md` | el ejemplo armado de punta a punta |

Lo que no puede faltar en el estatuto de una persona, porque es lo que no se
deduce leyendo código:

- su slug, su clave y sus ramas;
- **que no está solo**: hay otras sesiones sobre el mismo repo y la misma base,
  y las tres reglas que salen de eso (no tocar lo ajeno, un solo deploy a la
  vez, avisar si vas a pisar a otro);
- **que su código no se mergea a mano**: pasa por las revisiones del tablero y
  lo aprueba Ezequiel;
- **dónde probar con datos de verdad** (el botón de copia a testing) y por qué
  no hay que desneutralizar esa copia;
- qué NO es suyo.

## 5. Lo que tiene que leer antes de tocar nada

1. `INSTRUCCIONES-AGENTES.md` — el contrato: cada pedido es un ticket DEV, cada
   falla un ERR hijo, y nada llega a Producción sin pasar por el panel de
   aprobaciones.
2. El estatuto de sus sesiones (`DIAGNOSTICO.md`, `SOPORTE.md`, el suyo — el de
   Tito es `TITO.md`, e incluye el circuito de revisiones de código: cómo lee las
   decisiones de Ezequiel y qué corregir cuando le rechazan un merge), **más el
   estatuto de la sesión en la que esté trabajando**, armado con el molde del
   punto 4bis.
2bis. `ENTRE-SESIONES.md`, que es corto y es lo único que explica qué hacer
   cuando el pedido no es de una sola sesión.
3. Los **contextos compartidos** del tablero: `NEGOCIO`, `OPERATIVO`, `TECNICO`.
   Se leen por API y se amplían por API. Esta es la pieza que hace que el
   sistema escale a más de una persona: **la memoria de Claude es local y
   privada de cada máquina, así que lo que no está en el contexto compartido,
   para el otro no existe.**

---

## 6. Lo que NO hay que copiar de la máquina de Ezequiel

Medido, no supuesto:

- Las **67 entradas** de `permissions.allow` con rutas de scratchpad de sesiones
  muertas. Están tapadas por `Bash(*)` y no hacen nada.
- Los dos `launch.json` que apuntan a una carpeta temporal de agosto.
- `settings.local.json` de los proyectos: rutas muertas.
- El bloque `autoMode`: describe otra máquina y otra red.
- **Cualquier archivo con la clave API adentro.** Cada persona lleva la suya.
