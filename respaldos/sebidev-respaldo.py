#!/usr/bin/python3
"""Respaldo nocturno de las plataformas de un host, y el estado para el tablero.

Uso (como root):
    sebidev-respaldo correr            corre los items que tocan hoy
    sebidev-respaldo correr --todos    corre todos, toque o no
    sebidev-respaldo correr --item X   corre solo el item X
    sebidev-respaldo estado            reescribe estado.json (lo llama un timer)

QUE SE RESPALDA lo declara ESTE host en /etc/sebidev-respaldos.json. El tablero no
decide nada: solo lee el estado. Es el mismo modelo de confianza que el reinicio
programado (SONDA_REINICIABLES).

Reglas que no se negocian, porque cada una tapa una falla real:
  1. Nada se escribe con su nombre final hasta estar VERIFICADO. Se escribe a
     .parcial y se renombra al final. Un archivo a medias nunca parece un backup.
  2. La rotacion NUNCA deja menos de `retener` copias buenas de un item. Si los
     backups dejan de salir una semana, los ultimos buenos siguen ahi.
  3. Solo se borra lo que matchea el patron exacto de nuestros nombres, adentro
     del destino. Nunca un rm de una ruta calculada.
  4. Antes de cada item se mira el espacio. Si no entra, el item falla FUERTE en
     el manifiesto en vez de llenar el disco de datos de Produccion.
  5. Todo queda root 700/600: un dump de odoo_prod trae las llaves privadas de
     Odoo. En este mismo server corren tres apps publicadas en internet.
"""
import datetime as dt
import fcntl
import glob
import grp
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time

CONF = "/etc/sebidev-respaldos.json"
ESTADO_DIR = "/var/lib/sebidev-respaldos"
ESTADO = ESTADO_DIR + "/estado.json"
HISTORIAL = ESTADO_DIR + "/historial.json"
CANDADO = ESTADO_DIR + "/.candado"
RUNUSER = "/usr/sbin/runuser"
WAAGENT_GLOB = "/var/lib/waagent/Microsoft.Azure.RecoveryServices.VMSnapshotLinux-*/status"
MARGEN_LIBRE = 2 * 1024 ** 3        # nunca dejar el disco con menos de 2 GB
NOMBRE = re.compile(r"^(?P<clave>[a-z0-9_]+)__(?P<ts>\d{8}T\d{6}Z)\.(?P<ext>dump|db|tar\.zst)$")


def ahora():
    return dt.datetime.now(dt.timezone.utc)


def sello(d):
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def log(msj):
    print(time.strftime("%H:%M:%S") + " " + msj, flush=True)


def cargar_conf():
    with open(CONF, encoding="utf-8") as f:
        c = json.load(f)
    c.setdefault("destino", "/mnt/datos/respaldos")
    c.setdefault("items", [])
    for it in c["items"]:
        if not re.fullmatch(r"[a-z0-9_]+", it.get("clave", "")):
            raise SystemExit("clave invalida en la config: %r" % it.get("clave"))
        it.setdefault("etiqueta", it["clave"])
        it.setdefault("cada_dias", 1)
        it.setdefault("retener", 7)
    return c


def leer_json(ruta, defecto):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return defecto


def escribir_json(ruta, datos, modo=0o600, grupo=None):
    tmp = ruta + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=1)
    os.chmod(tmp, modo)
    if grupo:
        try:
            os.chown(tmp, 0, grp.getgrnam(grupo).gr_gid)
        except KeyError:
            pass
    os.replace(tmp, ruta)


def sha256(ruta):
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(bloque)
    return h.hexdigest()


def libre(ruta):
    return shutil.disk_usage(ruta).free


def copias_de(destino, clave):
    """Copias VERIFICADAS de un item, de la mas nueva a la mas vieja."""
    out = []
    for nombre in os.listdir(destino):
        m = NOMBRE.match(nombre)
        if m and m.group("clave") == clave:
            out.append(os.path.join(destino, nombre))
    return sorted(out, reverse=True)      # el sello UTC ordena bien como texto


# ------------------------------------------------------------------ respaldar
def respaldar_postgres(it, tmp):
    base = it["base"]
    with open(tmp, "wb") as salida:
        r = subprocess.run([RUNUSER, "-u", "postgres", "--", "pg_dump", "-Fc", base],
                           stdout=salida, stderr=subprocess.PIPE, timeout=4 * 3600)
    if r.returncode != 0:
        raise RuntimeError("pg_dump salio %d: %s" % (r.returncode,
                           r.stderr.decode("utf-8", "replace")[-600:]))
    # Verificacion: que pg_restore pueda leer el indice entero del archivo.
    v = subprocess.run(["pg_restore", "-l", tmp], stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, timeout=600)
    if v.returncode != 0:
        raise RuntimeError("pg_restore -l no puede leer el dump: " +
                           v.stderr.decode("utf-8", "replace")[-400:])
    tablas = sum(1 for ln in v.stdout.decode("utf-8", "replace").splitlines()
                 if " TABLE DATA " in ln)
    return {"tablas": tablas}


def respaldar_sqlite(it, tmp):
    # La API de backup de SQLite es la unica forma correcta con la base en WAL y
    # la app escribiendo: copiar el archivo con cp puede dejar una base rota.
    origen = sqlite3.connect("file:" + it["ruta"] + "?mode=ro", uri=True, timeout=60)
    destino = sqlite3.connect(tmp)
    try:
        origen.backup(destino)
    finally:
        origen.close()
    chequeo = destino.execute("PRAGMA integrity_check").fetchone()[0]
    tablas = destino.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
    destino.close()
    if chequeo != "ok":
        raise RuntimeError("integrity_check de la copia: " + str(chequeo)[:300])
    return {"tablas": tablas}


def respaldar_carpeta(it, tmp):
    ruta = it["ruta"].rstrip("/")
    padre, hoja = os.path.dirname(ruta), os.path.basename(ruta)
    with open(tmp, "wb") as salida:
        tar = subprocess.Popen(["tar", "-C", padre, "-cf", "-", hoja],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        zst = subprocess.Popen(["zstd", "-T0", "-3", "-q", "-c"],
                               stdin=tar.stdout, stdout=salida, stderr=subprocess.PIPE)
        tar.stdout.close()
        _, err_zst = zst.communicate(timeout=6 * 3600)
        err_tar = tar.stderr.read()
        rc_tar = tar.wait()
    # tar sale 1 si un archivo cambio mientras lo leia: en el filestore entran
    # adjuntos nuevos todo el tiempo, eso no invalida la copia. 2 si es fatal.
    if rc_tar not in (0, 1) or zst.returncode != 0:
        raise RuntimeError("tar=%d zstd=%d %s %s" % (
            rc_tar, zst.returncode, err_tar.decode("utf-8", "replace")[-300:],
            err_zst.decode("utf-8", "replace")[-200:]))
    v = subprocess.run(["zstd", "-t", "-q", tmp], stderr=subprocess.PIPE, timeout=3600)
    if v.returncode != 0:
        raise RuntimeError("zstd -t fallo: " + v.stderr.decode("utf-8", "replace")[-300:])
    return {"aviso": "tar vio archivos que cambiaron durante la copia"} if rc_tar == 1 else {}


EXT = {"postgres": "dump", "sqlite": "db", "carpeta": "tar.zst"}
HACER = {"postgres": respaldar_postgres, "sqlite": respaldar_sqlite,
         "carpeta": respaldar_carpeta}


def toca_hoy(it, hist):
    ult = (hist.get(it["clave"]) or {}).get("ultimo_ok")
    if not ult:
        return True
    edad = ahora() - dt.datetime.strptime(ult, "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=dt.timezone.utc)
    # Margen de 12 h: el timer corre una vez por dia, y una corrida a mano a la
    # tarde no puede hacer que se saltee la de esa noche (con 2 h de margen se
    # salteaba, y al dia siguiente saltaba la alarma de "atrasado").
    return edad >= dt.timedelta(days=it["cada_dias"]) - dt.timedelta(hours=12)


def respaldar_item(it, destino, hist):
    clave, tipo = it["clave"], it["tipo"]
    if tipo not in HACER:
        raise RuntimeError("tipo desconocido: " + tipo)
    inicio = ahora()
    final = os.path.join(destino, "%s__%s.%s" % (clave, inicio.strftime("%Y%m%dT%H%M%SZ"), EXT[tipo]))
    tmp = final + ".parcial"
    previo = (hist.get(clave) or {}).get("tamano") or 0
    necesita = int(previo * 1.5) + MARGEN_LIBRE
    if libre(destino) < necesita:
        raise RuntimeError("no hay espacio: libres %.1f GB, hacen falta %.1f GB" % (
            libre(destino) / 1024 ** 3, necesita / 1024 ** 3))
    try:
        extra = HACER[tipo](it, tmp)
        os.chmod(tmp, 0o600)
        tamano = os.path.getsize(tmp)
        if tamano == 0:
            raise RuntimeError("la copia quedo vacia")
        firma = sha256(tmp)
        os.replace(tmp, final)          # recien aca existe con su nombre
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    fin = ahora()
    registro = {"ok": True, "archivo": os.path.basename(final), "tamano": tamano,
                "sha256": firma, "inicio": sello(inicio), "fin": sello(fin),
                "duracion_seg": int((fin - inicio).total_seconds())}
    registro.update(extra or {})
    if previo and tamano < previo * 0.5:
        registro["aviso"] = ("la copia pesa %d%% de la anterior" % (100 * tamano // previo))
    return registro


def rotar(it, destino):
    """Deja las `retener` copias verificadas mas nuevas. Nunca menos."""
    copias = copias_de(destino, it["clave"])
    borradas = []
    for ruta in copias[it["retener"]:]:
        real = os.path.realpath(ruta)
        if os.path.dirname(real) != os.path.realpath(destino) or not NOMBRE.match(os.path.basename(real)):
            continue                    # jamas se borra nada que no sea nuestro
        os.remove(real)
        borradas.append(os.path.basename(real))
    # restos .parcial de corridas que murieron a la mitad (mas de un dia)
    for resto in glob.glob(os.path.join(destino, it["clave"] + "__*.parcial")):
        if time.time() - os.path.getmtime(resto) > 86400:
            os.remove(resto)
    return borradas


def correr(argv):
    c = cargar_conf()
    destino = c["destino"]
    os.makedirs(destino, mode=0o700, exist_ok=True)
    os.chmod(destino, 0o700)
    os.makedirs(ESTADO_DIR, mode=0o750, exist_ok=True)
    candado = open(CANDADO, "w")
    try:
        fcntl.flock(candado, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log("ya hay un respaldo corriendo: no arranco otro")
        return 1
    hist = leer_json(HISTORIAL, {})
    solo = argv[argv.index("--item") + 1] if "--item" in argv else None
    todos = "--todos" in argv
    fallos = 0
    for it in c["items"]:
        clave = it["clave"]
        if solo and clave != solo:
            continue
        if not solo and not todos and not toca_hoy(it, hist):
            continue
        h = hist.setdefault(clave, {})
        h["ultimo_intento"] = sello(ahora())
        log("respaldando " + clave)
        try:
            reg = respaldar_item(it, destino, hist)
            reg["borradas"] = rotar(it, destino)
            h.update({"ultimo_ok": reg["fin"], "tamano_previo": h.get("tamano"),
                      "tamano": reg["tamano"], "duracion_seg": reg["duracion_seg"],
                      "archivo": reg["archivo"], "sha256": reg["sha256"],
                      "aviso": reg.get("aviso"), "error": None})
            log("  ok %s %.1f MB en %ds" % (reg["archivo"], reg["tamano"] / 1024 ** 2,
                                            reg["duracion_seg"]))
        except Exception as e:
            fallos += 1
            h["error"] = str(e)[:800]
            h["error_ts"] = sello(ahora())
            log("  FALLO " + clave + ": " + str(e)[:400])
        escribir_json(HISTORIAL, hist)      # despues de cada item: si muere, queda lo hecho
    escribir_estado(c, hist)
    return 1 if fallos else 0


# ---------------------------------------------------------------- estado
def estado_azure():
    """Ultimo snapshot de Azure Backup visto desde adentro de la VM."""
    dirs = glob.glob(WAAGENT_GLOB)
    if not dirs:
        return None
    archivos = [os.path.join(d, x) for d in dirs for x in os.listdir(d)]
    if not archivos:
        return None
    archivos.sort(key=os.path.getmtime, reverse=True)
    corridas = []                       # (mtime, dict) juntos: nunca desalineados
    for ruta in archivos[:12]:
        try:
            with open(ruta, encoding="utf-8") as f:
                d = json.load(f)[0]
            corridas.append((os.path.getmtime(ruta),
                             {"ts": d.get("timestampUTC"),
                              "ok": (d.get("status") or {}).get("status") == "success"}))
        except (OSError, ValueError, IndexError, KeyError, TypeError):
            continue
    if not corridas:
        return None
    hace24 = time.time() - 86400
    return {"ultimo": corridas[0][1]["ts"], "ultimo_ok": corridas[0][1]["ok"],
            "ok_24h": sum(1 for mt, r in corridas if r["ok"] and mt >= hace24)}


def escribir_estado(c, hist=None):
    hist = hist if hist is not None else leer_json(HISTORIAL, {})
    destino = c["destino"]
    items = []
    for it in c["items"]:
        h = hist.get(it["clave"]) or {}
        copias = copias_de(destino, it["clave"]) if os.path.isdir(destino) else []
        items.append({
            "clave": it["clave"], "etiqueta": it["etiqueta"], "tipo": it["tipo"],
            "cada_dias": it["cada_dias"], "retener": it["retener"],
            "ultimo_ok": h.get("ultimo_ok"), "ultimo_intento": h.get("ultimo_intento"),
            "tamano": h.get("tamano"), "tamano_previo": h.get("tamano_previo"),
            "duracion_seg": h.get("duracion_seg"), "copias": len(copias),
            "error": h.get("error"), "error_ts": h.get("error_ts"),
            "aviso": h.get("aviso"),
            # Todo lo de este script queda en el MISMO disco que los datos. Se
            # declara asi, sin maquillaje, hasta que exista la copia afuera.
            "fuera_de_maquina": False,
        })
    uso = shutil.disk_usage(destino) if os.path.isdir(destino) else None
    ocupado = sum(os.path.getsize(os.path.join(destino, n)) for n in os.listdir(destino)
                  if NOMBRE.match(n)) if os.path.isdir(destino) else 0
    datos = {"generado": sello(ahora()), "items": items, "azure": estado_azure(),
             "disco": {"libre": uso.free if uso else None,
                       "total": uso.total if uso else None,
                       "respaldos": ocupado}}
    # root:admin 640 -> la sonda (que corre como admin) lo lee; nadie mas.
    escribir_json(ESTADO, datos, modo=0o640, grupo=c.get("grupo_lector", "admin"))


def main():
    if os.geteuid() != 0:
        raise SystemExit("correr como root")
    if len(sys.argv) < 2 or sys.argv[1] not in ("correr", "estado"):
        raise SystemExit(__doc__)
    if sys.argv[1] == "estado":
        os.makedirs(ESTADO_DIR, mode=0o750, exist_ok=True)
        escribir_estado(cargar_conf())
        return 0
    return correr(sys.argv[2:])


if __name__ == "__main__":
    sys.exit(main())
