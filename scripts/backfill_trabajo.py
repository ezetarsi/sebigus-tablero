#!/usr/bin/env python3
"""Backfill / recálculo de trabajo_estimado_seg desde la tabla evento.

Uso:  python3 backfill_trabajo.py [--dry-run] [--recalcular]

Sin flags rellena SOLO los cerrados con trabajo_estimado_seg NULL (idempotente:
correrlo dos veces no toca nada la segunda). --recalcular pisa TODO lo estimado
(no lo 'reportado'): es la herramienta para recalibrar parámetros — si cambiás
umbral/margen/piso en main.py, versioná TRABAJO_METODO y corré esto de nuevo;
mezclar métodos sin re-versionar deja promedios incomparables en silencio.

No toca duracion_seg ni duracion_activa_seg: son el legado congelado y el testigo.
"""
import argparse
import os
import sys

# main.py usa imports relativos: hay que importarlo como paquete app.*
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from app import db  # noqa: E402
from app.main import TRABAJO_METODO, estimar_trabajo_seg  # noqa: E402


def checksum(con):
    return dict(con.execute(
        "SELECT COUNT(*) tickets, COALESCE(SUM(duracion_seg),0) dur, "
        "COALESCE(SUM(duracion_activa_seg),0) act, COALESCE(SUM(tokens),0) tok, "
        "(SELECT COUNT(*) FROM evento) eventos FROM ticket"
    ).fetchone())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--recalcular", action="store_true",
                    help="pisa lo ya estimado (no lo reportado); para recalibrar")
    args = ap.parse_args()

    con = db.conectar()
    antes = checksum(con)
    if args.recalcular:
        filtro = "estado = 'cerrado' AND COALESCE(trabajo_metodo,'') != 'reportado'"
    else:
        filtro = "estado = 'cerrado' AND trabajo_estimado_seg IS NULL"
    filas = con.execute(f"SELECT id, codigo, tokens FROM ticket WHERE {filtro}").fetchall()
    print(f"a procesar: {len(filas)} tickets  (metodo {TRABAJO_METODO})")

    hechos, nulos = 0, 0
    for f in filas:
        est = estimar_trabajo_seg(con, f["id"], f["tokens"])
        if est is None:  # sin eventos: no se inventa
            nulos += 1
            continue
        if not args.dry_run:
            con.execute(
                "UPDATE ticket SET trabajo_estimado_seg = ?, trabajo_metodo = ? "
                "WHERE id = ?",
                (est, TRABAJO_METODO + " (backfill)", f["id"]),
            )
        hechos += 1
    if not args.dry_run:
        con.commit()

    despues = checksum(con)
    print(f"estimados: {hechos}   sin eventos (quedan NULL): {nulos}")
    print(f"checksum antes : {antes}")
    print(f"checksum despues: {despues}")
    if antes != despues:
        print("!! EL CHECKSUM CAMBIO: el backfill toco columnas que no debia !!")
        sys.exit(1)
    resto = con.execute(
        "SELECT COUNT(*) FROM ticket WHERE estado='cerrado' AND trabajo_estimado_seg IS NULL"
    ).fetchone()[0]
    print(f"cerrados sin estimacion tras la corrida: {resto}")
    stats = con.execute(
        "SELECT ROUND(AVG(trabajo_estimado_seg)/60.0,1), COUNT(*) FROM ticket "
        "WHERE estado='cerrado' AND cerrado >= date('now','-30 days') "
        "AND trabajo_estimado_seg IS NOT NULL"
    ).fetchone()
    print(f"promedio 30 dias resultante: {stats[0]} min sobre {stats[1]} tickets")
    con.close()


if __name__ == "__main__":
    main()
