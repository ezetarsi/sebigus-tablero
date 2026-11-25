#!/usr/bin/python3
"""Atiende el botón «Traer ahora» del panel de respaldos del tablero.

Corre en TESTING, por cron, una vez por minuto. No hace el trabajo él: lo hace
`sebidev-traer-respaldo-prod.sh`, que ya existía y ya corre solo a las 7:10. Esto
es nada más el puente entre el botón y ese script, para que la copia de afuera se
pueda pedir cuando hace falta y no sólo cuando toca el cron.

Por qué existe (25/11, pedido de Ezequiel): la única copia de la v19 que no vive
en el mismo disco que los datos es ésta. Depender de acordarse de esperar al cron
es depender de la memoria de alguien.

Config: la clave API por entorno (COPIA_CLAVE, el mismo .env del worker de
copias). La URL del tablero en TABLERO_BASE, con el default de siempre.

Lo que no hace, a propósito:
  - No toca ninguna base. Esto deja un archivo, no restaura nada.
  - No borra copias: la retención es del script de abajo, que ya la tiene.
  - No corre dos veces a la vez: un flock, porque dos pg_dump de producción
    simultáneos es justo lo que no queremos de un botón que cualquiera aprieta.
"""
import fcntl
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

BASE = (os.environ.get("TABLERO_BASE") or "https://tickets.sebigus.com.ar").rstrip("/")
CLAVE = os.environ.get("COPIA_CLAVE") or ""
GUION = os.environ.get("TRAER_RESPALDO_SH") or "/home/sebigus-sv/sebidev-traer-respaldo-prod.sh"
CANDADO = "/home/sebigus-sv/.traer-respaldo.candado"
HOST = os.environ.get("SONDA_HOST") or socket.gethostname()
LIMITE_SEG = 60 * 50          # medio giga por la red interna; más que esto es que se colgó


def ahora():
    return time.strftime("%F %T")


def decir(txt):
    print("%s %s" % (ahora(), txt), flush=True)


def llamar(ruta, cuerpo=None, metodo=None):
    pedido = urllib.request.Request(
        BASE + ruta, method=metodo or ("POST" if cuerpo is not None else "GET"),
        headers={"X-API-Key": CLAVE, "Content-Type": "application/json"},
        data=json.dumps(cuerpo or {}).encode("utf-8") if cuerpo is not None else None)
    with urllib.request.urlopen(pedido, timeout=30) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


def avisar(rid, paso=None, detalle=None, byts=None):
    """El progreso nunca frena el trabajo: si el tablero no contesta, seguimos."""
    try:
        llamar("/api/respaldos/pedidos/%d/progreso" % rid,
               {"paso": paso, "detalle": detalle, "bytes": byts})
    except (urllib.error.URLError, OSError, ValueError) as e:
        decir("   (no pude reportar el progreso: %s)" % e)


def main():
    if not CLAVE:
        decir("sin COPIA_CLAVE en el entorno: no puedo hablar con el tablero")
        return 2

    try:
        d = llamar("/api/respaldos/pedidos")
    except urllib.error.HTTPError as e:
        decir("el tablero contestó %s" % e.code)
        return 1
    except (urllib.error.URLError, OSError, ValueError) as e:
        decir("no pude preguntarle al tablero: %s" % e)
        return 1

    pendientes = [p for p in d.get("pedidos", []) if p.get("estado") == "pedido"]
    if not pendientes:
        return 0
    pedido = sorted(pendientes, key=lambda p: p["id"])[0]
    rid = pedido["id"]

    # Dos pg_dump de producción a la vez, no.
    try:
        cand = open(CANDADO, "w")
        fcntl.flock(cand, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (OSError, IOError):
        decir("ya hay otro trayendo el respaldo: no arranco el %d" % rid)
        return 0

    try:
        llamar("/api/respaldos/pedidos/%d/tomar" % rid, {"host": HOST})
    except urllib.error.HTTPError as e:
        # 409 = lo tomó otro primero. No es un error nuestro.
        decir("no pude tomar el pedido %d (%s)" % (rid, e.code))
        return 0
    except (urllib.error.URLError, OSError, ValueError) as e:
        decir("no pude tomar el pedido %d: %s" % (rid, e))
        return 1

    decir("tomé el pedido %d, lo pidió %s" % (rid, pedido.get("pedido_por") or "?"))
    avisar(rid, paso="pidiéndole el dump a producción")

    archivo, lineas, arranque = "", [], time.time()
    try:
        proc = subprocess.Popen(["/bin/bash", GUION], stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, errors="replace")
    except OSError as e:
        llamar("/api/respaldos/pedidos/%d/resultado" % rid,
               {"ok": False, "detalle": "no pude arrancar %s: %s" % (GUION, e)})
        return 1

    for linea in proc.stdout:
        linea = linea.rstrip()
        if not linea:
            continue
        lineas.append(linea)
        decir("   " + linea)
        m = re.search(r"listo:\s*(\S+)", linea)
        if m:
            archivo = m.group(1)
        # el paso que se ve en la pantalla: la última línea con contenido
        avisar(rid, paso=linea.strip()[:120], detalle=linea)
        if time.time() - arranque > LIMITE_SEG:
            proc.kill()
            lineas.append("FRENADO: pasó de %d minutos" % (LIMITE_SEG // 60))
            break

    proc.wait()
    byts = None
    if archivo:
        try:
            byts = os.path.getsize(archivo)
        except OSError:
            byts = None
    ok = proc.returncode == 0 and bool(archivo)
    detalle = ("Quedó en %s (%s)" % (archivo, _tam(byts)) if ok else
               (lineas[-1] if lineas else "el script salió %d sin decir nada" % proc.returncode))
    try:
        llamar("/api/respaldos/pedidos/%d/resultado" % rid,
               {"ok": ok, "detalle": detalle, "archivo": archivo, "bytes": byts})
    except (urllib.error.URLError, urllib.error.HTTPError, OSError, ValueError) as e:
        decir("TERMINÉ pero no pude avisarle al tablero: %s" % e)
        return 1
    decir("pedido %d: %s" % (rid, "ok" if ok else "FALLÓ"))
    return 0 if ok else 1


def _tam(n):
    if not n:
        return "?"
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return "%.0f %s" % (n, u)
        n /= 1024.0
    return "%.0f GB" % n


if __name__ == "__main__":
    sys.exit(main())
