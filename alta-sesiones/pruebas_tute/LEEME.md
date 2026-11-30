# Odoo de pruebas de Tute — 8091 · base `tute_test`

Para las sesiones de Claude Code de Tute (Matías Oviedo) que tocan **módulos de Odoo** (`ettt`).
Copiado del molde de Tito (`pruebas_hr_tito`, 8089). Lo armó la sesión Tablero el 27/11/2026.

- **URL:** http://192.168.30.85:8091 — entrás con tu usuario de siempre.
- **Base:** `tute_test`, copia de `odoo_test` del 27/11, **neutralizada**: sin clave de DigiP, ARCA
  en `off`, correo y crons apagados, sin claves de Anthropic, Sheets ni catálogo. No la desneutralices.
- **Código:** `/opt/odoo19/pruebas_tute/ettt`, un clon de GitHub. **No se edita a mano**: la rama se
  pushea y se baja con `probar.sh`.
- **Los módulos del WMS** (`wms_core`, `wms_web`, `wms_erp`) se leen de `/opt/odoo19/custom_addons`,
  los mismos de testing. No los edites ahí.
- **Es uno solo para todas tus sesiones.** `probar.sh --estado` dice qué rama está puesta; si es de
  otra sesión tuya, avisá en el chat antes de pisarla.

## El ciclo

```bash
# 1. en tu máquina: commit y push de tu rama (tute_<módulo>/<tema>)
git push origin tute_hr_enhancement/faltas

# 2. ponerla en el 8091: baja la rama, corre el -u, reinicia y te dice si quedó sano
ssh sebigus-sv@192.168.30.85 /opt/odoo19/pruebas_tute/probar.sh tute_hr_enhancement/faltas
ssh sebigus-sv@192.168.30.85 /opt/odoo19/pruebas_tute/probar.sh tute_hr_enhancement/faltas --tests
ssh sebigus-sv@192.168.30.85 /opt/odoo19/pruebas_tute/probar.sh tute_x/y --instalar modulo_nuevo

# 3. probar en http://192.168.30.85:8091
# 4. si hay error: corregir, commit, push y volver al 2
# 5. si quedó sano: el push ya armó la revisión en el tablero, y probar.sh le deja el resultado
```

Sin módulos, `probar.sh` actualiza los que la rama cambia contra `main`. Frena si un módulo no está
instalado (un `-u` sobre uno sin instalar no hace nada y no avisa) y si otra sesión está probando.
Si la base quedó atrás de `main` en algún módulo instalado, lo actualiza también y lo dice aparte.
Cada corrida se publica en la revisión de la rama en el tablero (SANO / CON ERRORES y qué commit),
con la clave del ejecutor de este host (`~/.sebidev-aplicar.env`): no la copies a otro lado.

## Otros comandos

| | |
|---|---|
| `arrancar.sh` / `parar.sh` / `reiniciar.sh` | el Odoo del 8091 y nada más; sin sudo |
| `probar.sh --estado` | qué rama está puesta y cómo salió la última vuelta |
| `logs/<fecha>.log` | el log de cada `-u`; `odoo.log` es el del servicio |

Si la máquina se reinicia, este Odoo no vuelve solo: `arrancar.sh`.
