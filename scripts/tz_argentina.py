#!/usr/bin/env python3
"""Corre UNA vez: pasa a hora argentina los sellos escritos por el tablero
mientras corrio en la VM de Azure (Etc/UTC). Restar 3 h exactas.

Uso:  python3 tz_argentina.py --dry-run   (no escribe, informa)
      python3 tz_argentina.py --aplicar   (escribe, en una sola transaccion)
"""
import argparse, os, sqlite3, sys, datetime as dt

CORTE = "2026-09-01 15:00:00"   # ventana muerta 13:45:57..16:48:13: CERO filas
DESPL = "-3 hours"
MARCA = "tz_shift_2026_09"

COLUMNAS = [
    ("agente", "creado"), ("aprobacion", "creado"), ("aprobacion", "decidido"),
    ("contexto", "actualizado"), ("contexto_version", "guardado"),
    ("evento", "ts"), ("host_estado", "ts"),
    ("incidencia_host", "inicio"), ("incidencia_host", "fin"), ("incidencia_host", "visto"),
    ("mensaje", "creado"), ("mensaje", "leido"), ("metrica_host", "ts"),
    ("notificacion", "creado"), ("notificacion", "leida"),
    ("telemetria", "ts"),
    ("ticket", "creado"), ("ticket", "iniciado"), ("ticket", "cerrado"), ("ticket", "activo_desde"),
    ("usuario", "creado"),
]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="tickets.db")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--aplicar", action="store_true")
    a = ap.parse_args()
    if a.dry_run == a.aplicar:
        sys.exit("elegi --dry-run o --aplicar")
    con = sqlite3.connect(a.db); con.row_factory = sqlite3.Row
    ya = con.execute("SELECT valor FROM config WHERE clave=?", (MARCA,)).fetchone()
    if ya:
        sys.exit("YA APLICADO el " + ya["valor"] + " -- correrlo de nuevo restaria otras 3 h")
    con.execute("BEGIN IMMEDIATE")
    # Los tickets "a caballo" se identifican ANTES de mover nada: despues del
    # desplazamiento las dos puntas quedan del mismo lado y no se distinguen.
    caballo = [dict(r) for r in con.execute(
        "SELECT id, codigo, creado, cerrado, duracion_seg, duracion_activa_seg FROM ticket "
        "WHERE creado < ? AND cerrado >= ?", (CORTE, CORTE))]
    total = filas_caballo = 0
    for t, c in COLUMNAS:
        n = con.execute(f"SELECT COUNT(*) n FROM {t} WHERE {c} >= ?", (CORTE,)).fetchone()["n"]
        if n:
            print(f"  {t}.{c:14s} {n:6d}")
            con.execute(f"UPDATE {t} SET {c} = datetime({c}, '{DESPL}') WHERE {c} >= ?", (CORTE,))
        total += n
    # sesion: se desplaza por CREADO. 'expira' = creado + 30 dias, o sea que su
    # VALOR cae del lado nuevo aunque el reloj que la escribio fuera el viejo.
    n = con.execute("SELECT COUNT(*) n FROM sesion WHERE creado >= ?", (CORTE,)).fetchone()["n"]
    print(f"  sesion.creado+expira {n:6d} filas ({n*2} valores)")
    con.execute("UPDATE sesion SET creado = datetime(creado,?), expira = datetime(expira,?) "
                "WHERE creado >= ?", (DESPL, DESPL, CORTE))
    total += n * 2
    # telemetria.fecha se DERIVA de ts: se recalcula, no se desplaza
    con.execute("UPDATE telemetria SET fecha = substr(ts,1,10) WHERE fecha != substr(ts,1,10)")
    # tickets 'a caballo': creado en la era vieja, cerrado en la de Azure.
    # Su duracion_seg quedo inflada 10800 s exactos. Se recalcula.
    for t in caballo:
        print(f"  a caballo: {t['codigo']} duracion_seg {t['duracion_seg']} -> recalculada")
    con.execute("""
        UPDATE ticket
           SET duracion_activa_seg = CASE WHEN duracion_activa_seg = duracion_seg
                    THEN CAST(ROUND((julianday(cerrado)-julianday(creado))*86400) AS INTEGER)
                    ELSE duracion_activa_seg END,
               duracion_seg = CAST(ROUND((julianday(cerrado)-julianday(creado))*86400) AS INTEGER)
         WHERE id IN ({}) AND duracion_seg IS NOT NULL
    """.format(",".join(str(t["id"]) for t in caballo) or "NULL"))
    filas_caballo = len(caballo)
    print(f"TOTAL valores desplazados: {total}   tickets a caballo recalculados: {filas_caballo}")
    if a.aplicar:
        con.execute("INSERT INTO config (clave,valor) VALUES (?,?)",
                    (MARCA, dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        con.execute("INSERT OR REPLACE INTO config (clave,valor) VALUES "
                    "('tz_datos','America/Argentina/Buenos_Aires')")
        con.commit(); print("APLICADO")
    else:
        con.rollback(); print("DRY-RUN: nada escrito")


if __name__ == "__main__":
    main()
