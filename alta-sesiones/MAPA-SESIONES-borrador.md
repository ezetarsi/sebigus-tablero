# Quién trabaja en qué — BORRADOR para que Ezequiel corrija

> **Esto todavía NO está publicado.** Es el borrador que va a ir al contrato
> general (`INSTRUCCIONES-AGENTES.md`) y al contexto TÉCNICO, para que una
> sesión nueva sepa que no está sola. Armado el 11/11/2026 con los tickets de
> los últimos 30 días del tablero, no de memoria.
>
> **Lo que necesito que corrijas:** cuáles siguen vivas, cuáles están dormidas,
> y si el «qué toca» de cada una está bien. Lo que yo no puedo saber mirando
> tickets es si una sesión sigue abierta o si ya cumplió su propósito.

## Lo que dice el tablero (últimos 30 días)

| sesión | tickets | sin cerrar | de qué habla |
|---|---|---|---|
| **Devi** 💻 | 119 | 8 | el grueso del Odoo de negocio: ventas, contabilidad, cheques, comex |
| **Catálogo web** 🛍️ | 75 | 1 | el catálogo y la gestión: productos, imágenes, pedidos, reemplazos |
| **Diagnóstico** 🩺 | 42 | 16 | errores del centinela, causa raíz, y desde el 02/11 revisor de código |
| **Compras web** 🛒 | 37 | 0 | la app de Compras (`C:/compras`), temporada de COMPRA |
| **Tablero de tickets** 🎫 | 19 | 5 | el tablero, el centinela, respaldos y el circuito de revisiones |
| **Migración v15→v19** 🧬 | 18 | 2 | lo que falta traer de la v15 y los comprobantes del corte |
| **WMS + Android** 📦 | 13 | 9 | el WMS propio y la app del depósito |
| **Centinela del log** 🛰️ | 5 | 4 | levanta los ERR solo; no es una persona |
| **Security** 🛡️ | 2 | 2 | permisos, secretos, endurecimiento |
| **TMS** 🚚 | 1 | 1 | hojas de ruta y reparto |
| **Tito** 🧰 | 0 | 0 | RRHH e IT; trabaja por ramas y revisiones, no por tickets propios |
| **Soporte** 🔧 | 0 | 0 | ejecuta arreglos aprobados; sin movimiento en 30 días |
| **Preventa** 📈 | 0 | 0 | la preventa web; su trabajo aparece bajo Catálogo |

Hay 20 slugs dados de alta en total; los que no figuran acá no tuvieron
movimiento en el último mes (`ui-ux`, `odoo`, `asistente-ia`, `sebifood`,
`notificaciones`, `wms-android`, `tms`…).

## Lo que quiero que lea una sesión nueva

**No estás sola.** Hay varias sesiones trabajando sobre el mismo repo, la misma
base y el mismo servidor. De ahí salen tres reglas que no son negociables:

1. **No toques lo que no es tuyo.** Si al mirar un log aparece un error de un
   módulo ajeno a tu tarea, **mencionalo y seguí**; no lo arregles salvo que
   Ezequiel lo pida. Dos sesiones arreglando lo mismo es cómo se vuelve
   imposible saber qué rompió qué.
2. **Lo que no está en el contexto compartido, para el otro no existe.** Tu
   memoria es local de tu máquina. Si descubrís algo que sirve, va al contexto
   (`PUT /api/contextos/<NOMBRE>`), no a tus notas.
3. **Un solo deploy a la vez.** El repo de producción es uno. El ejecutor de
   revisiones toma un `flock` sobre `/var/lock/odoo19-deploy`; cualquier script
   de deploy manual tiene que tomar **el mismo**. El 03/11 dos deploys se
   pisaron con 35 segundos de diferencia y producción quedó un commit atrás.

Y una que es de convivencia: si tu trabajo va a pisar el de otra sesión
—mismo módulo, misma tabla, mismo archivo—, **avisale**. Las sesiones se
hablan entre sí; no hace falta que Ezequiel haga de cartero.
