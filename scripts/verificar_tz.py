#!/usr/bin/env python3
"""Testigo de zona horaria del tablero. Solo lee. Imprime OK/FALLA por prueba."""
import sqlite3, sys, argparse, datetime as dt
try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("America/Argentina/Buenos_Aires")
except Exception:
    TZ = dt.timezone(dt.timedelta(hours=-3))
AHORA = dt.datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")
HOY = AHORA[:10]
ap = argparse.ArgumentParser(); ap.add_argument("--db", default="tickets.db")
ap.add_argument("--vivo", action="store_true", help="exige sonda reportando ahora")
a = ap.parse_args()
con = sqlite3.connect(a.db); con.row_factory = sqlite3.Row
fallas = 0
def prueba(nombre, ok, detalle=""):
    global fallas
    print(("  OK   " if ok else "  FALLA") + " " + nombre + ("  " + detalle if detalle else ""))
    if not ok: fallas += 1
print("reloj argentino:", AHORA, " base:", a.db)
# 1. ningun sello en el futuro
for t, c in [("ticket","creado"),("ticket","cerrado"),("evento","ts"),("metrica_host","ts"),
             ("notificacion","creado"),("mensaje","creado"),("incidencia_host","inicio")]:
    n = con.execute(f"SELECT COUNT(*) n FROM {t} WHERE {c} > ?", (AHORA,)).fetchone()["n"]
    prueba(f"sin sellos en el futuro en {t}.{c}", n == 0, f"({n})")
# 2. la marca de la migracion existe y la zona esta declarada
m = con.execute("SELECT valor FROM config WHERE clave='tz_shift_2026_09'").fetchone()
prueba("migracion de zona aplicada (config.tz_shift_2026_09)", m is not None, m["valor"] if m else "")
z = con.execute("SELECT valor FROM config WHERE clave='tz_datos'").fetchone()
prueba("zona de los datos declarada en config.tz_datos",
       bool(z) and z["valor"] == "America/Argentina/Buenos_Aires", z["valor"] if z else "")
# 3. continuidad: el salto de 3 h de la mudanza desaparecio
h = con.execute("SELECT MAX(ts) a FROM metrica_host WHERE ts < '2026-09-01 15:00:00'").fetchone()["a"]
h2 = con.execute("SELECT MIN(ts) b FROM metrica_host WHERE ts > ?", (h,)).fetchone()["b"]
salto = (dt.datetime.strptime(h2,"%Y-%m-%d %H:%M:%S") - dt.datetime.strptime(h,"%Y-%m-%d %H:%M:%S")).total_seconds()
prueba("hueco de la mudanza < 40 min (era 3 h 22)", salto < 2400, f"{h} -> {h2} = {int(salto/60)} min")
# 4. coherencia interna de cada fila
for t, x, y in [("ticket","creado","cerrado"),("ticket","creado","iniciado"),
                ("mensaje","creado","leido"),("notificacion","creado","leida"),
                ("incidencia_host","inicio","fin"),("aprobacion","creado","decidido"),
                ("sesion","creado","expira")]:
    n = con.execute(f"SELECT COUNT(*) n FROM {t} WHERE {y} IS NOT NULL AND {y} < {x}").fetchone()["n"]
    prueba(f"{t}: {y} nunca antes que {x}", n == 0, f"({n})")
# 5. duracion_seg coherente con las puntas (tolerancia 2 s), sin los sembrados
n = con.execute("""SELECT COUNT(*) n FROM ticket WHERE estado='cerrado' AND cerrado IS NOT NULL
  AND duracion_seg IS NOT NULL AND creado != cerrado AND COALESCE(trabajo_metodo,'') != 'reportado'
  AND ABS(duracion_seg - CAST(ROUND((julianday(cerrado)-julianday(creado))*86400) AS INTEGER)) > 2""").fetchone()["n"]
prueba("ninguna duracion_seg desalineada de sus puntas", n == 0, f"({n})")
# 6. telemetria.fecha derivada de ts
n = con.execute("SELECT COUNT(*) n FROM telemetria WHERE fecha != substr(ts,1,10)").fetchone()["n"]
prueba("telemetria.fecha == substr(ts,1,10)", n == 0, f"({n})")
# 7. el ultimo movimiento del tablero es de HOY (calendario argentino)
u = con.execute("SELECT MAX(ts) m FROM evento").fetchone()["m"]
prueba("el ultimo evento no esta adelantado", u <= AHORA, u)
# 8. sonda viva (solo con --vivo, contra la base de produccion)
if a.vivo:
    for r in con.execute("SELECT host, ts FROM host_estado"):
        edad = (dt.datetime.strptime(AHORA,"%Y-%m-%d %H:%M:%S") - dt.datetime.strptime(r["ts"],"%Y-%m-%d %H:%M:%S")).total_seconds()
        prueba(f"sonda de {r['host']} reportando hace < 90 s", 0 <= edad < 90, f"{int(edad)} s")
print(("TODO OK" if not fallas else str(fallas) + " FALLAS"))
sys.exit(1 if fallas else 0)
