#!/usr/bin/env python3
"""Sonda de servidor para el tablero SebiDev.

Mide CPU, RAM, disco, servicios y problemas, y los reporta al tablero cada
INTERVALO segundos. Corre como demonio (arrancar-sonda.sh + @reboot), igual
que el resto de las apps del server.

DECISIONES:
- Solo biblioteca estándar y /proc: tiene que poder correr en Producción y en
  el server nuevo sin instalar nada ni pedir sudo. psutil no está instalado y
  no hace falta.
- Mide lo que el relevamiento del 2026-08 demostró que importa en estas
  máquinas: no solo CPU/RAM, también iowait, fallos de página mayores y
  latencia real de disco, que fueron los que delataron el swap thrashing.
- Si algo falla, la sonda NUNCA rompe nada: cada métrica va en su try y una
  caída de red solo saltea el envío.
"""
import glob
import json
import os
import subprocess
import socket
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ.get("SEBIDEV_BASE", "http://127.0.0.1:8098")
INTERVALO = int(os.environ.get("SONDA_INTERVALO", "15"))
HOST = os.environ.get("SONDA_HOST", socket.gethostname())
CLAVE = os.environ.get("SONDA_CLAVE", "")
# Nombre lindo para el selector del tablero y su posicion. Los declara cada
# maquina: el tablero no tiene por que saber como se llama cada host.
ETIQUETA = os.environ.get("SONDA_ETIQUETA", "") or HOST
ORDEN = int(os.environ.get("SONDA_ORDEN", "50"))

# Servicios a vigilar. Configurables por entorno porque cada máquina tiene los
# suyos: testing corre las 4 apps + Odoo 19, y Producción corre Odoo 15 con
# nginx adelante. Formato: "Nombre:puerto,Otro:puerto".
SERVICIOS_POR_DEFECTO = "Odoo 19:8079,Catalogo:8095,Preventa:8096,SebiFood:8097,Tablero:8098,PostgreSQL:5432"


def _parsear_servicios(txt):
    d = {}
    for parte in (txt or "").split(","):
        parte = parte.strip()
        if not parte or ":" not in parte:
            continue
        nombre, _, puerto = parte.rpartition(":")
        try:
            d[nombre.strip()[:40]] = int(puerto)
        except ValueError:
            continue
    return d


SERVICIOS = _parsear_servicios(os.environ.get("SONDA_SERVICIOS") or SERVICIOS_POR_DEFECTO)
MONTAJES = tuple(
    p for p in (os.environ.get("SONDA_MONTAJES") or "/,/var,/var/lib").split(",") if p.strip()
)


# ---------------------------------------------------------- lista blanca
# EL CANDADO PRINCIPAL VIVE ACA, NO EN EL TABLERO. Esta maquina declara que
# esta dispuesta a reiniciar; el tablero solo puede pedir de esta lista. Si
# el tablero quedara comprometido, no puede correr nada que no este aca.
#
#   SONDA_REINICIABLES="Odoo 19:odoo19.service,PostgreSQL:postgresql.service"
#   SONDA_REINICIABLES="Odoo 19:odoo19.service,Maquina entera:__maquina__"
#
# VACIO POR DEFECTO A PROPOSITO: instalar esta sonda no habilita ningun
# reinicio. Cada host tiene que optar explicitamente.
MAQUINA = "__maquina__"


def _parsear_reiniciables(txt):
    out = []
    for parte in (txt or "").split(","):
        parte = parte.strip()
        if not parte or ":" not in parte:
            continue
        etiqueta, _, clave = parte.rpartition(":")
        etiqueta, clave = etiqueta.strip()[:60], clave.strip()[:80]
        if not clave:
            continue
        # Solo unidades systemd con nombre sano, o la maquina entera. Nada de
        # rutas, pipes, punto-punto ni espacios: esto termina en un execv.
        if clave != MAQUINA:
            sano = clave.replace("-", "").replace("_", "").replace(".", "").replace("@", "")
            if not sano.isalnum() or ".." in clave or "/" in clave:
                print("sonda: descarto objetivo con nombre raro: " + clave, flush=True)
                continue
        out.append({"clave": clave, "etiqueta": etiqueta or clave,
                    "tipo": "maquina" if clave == MAQUINA else "servicio"})
    return out


REINICIABLES = _parsear_reiniciables(os.environ.get("SONDA_REINICIABLES"))
CLAVES_OK = {o["clave"] for o in REINICIABLES}


# ------------------------------------------------------------------ respaldos
# Dos fuentes, las dos opcionales y declaradas en ESTE host:
#   SONDA_RESPALDOS_ESTADO   ruta al estado.json que escribe sebidev-respaldo
#                            (el respaldo nocturno que corre como root).
#   SONDA_RESPALDOS_VIGILAR  archivos sueltos a vigilar, para hosts sin respaldo
#                            propio: "Etiqueta:glob:horas_max[:fuera],..." Ej:
#                            "Copias de la v15:/home/x/v15/*.zip:900"
#                            El ":fuera" del final marca que ese archivo es el
#                            respaldo de OTRA máquina guardado acá. Sin eso, una
#                            copia que sí está fuera de su disco figura como si
#                            estuviera en el mismo, y el panel avisa que no hay
#                            ninguna cuando en realidad la hay.
# La sonda nunca LEE el contenido de un respaldo: solo fechas y tamanos.
RESPALDOS_ESTADO = os.environ.get("SONDA_RESPALDOS_ESTADO") or ""
_cache_respaldos = {"mtime": None, "datos": None}


def _parsear_vigilados(txt):
    out = []
    for parte in (txt or "").split(","):
        parte = parte.strip()
        if parte.count(":") < 2:
            continue
        # etiqueta = hasta el PRIMER ':', horas = despues del ULTIMO: la ruta del
        # medio puede tener ':' (en Windows, la letra de unidad)
        etiqueta, resto = parte.split(":", 1)
        # el ":fuera" opcional se saca antes, para que el rsplit de las horas
        # siga viendo lo mismo de siempre
        fuera = False
        if resto.rsplit(":", 1)[-1].strip().lower() in ("fuera", "afuera"):
            resto = resto.rsplit(":", 1)[0]
            fuera = True
        if ":" not in resto:
            continue
        patron, horas = resto.rsplit(":", 1)
        try:
            horas = max(1, int(horas))
        except ValueError:
            continue
        clave = "vig_" + "".join(ch if ch.isalnum() else "_" for ch in etiqueta.lower())[:40]
        out.append({"clave": clave, "etiqueta": etiqueta.strip()[:60],
                    "patron": patron.strip(), "horas": horas, "fuera": fuera})
    return out


VIGILADOS = _parsear_vigilados(os.environ.get("SONDA_RESPALDOS_VIGILAR"))


def _utc(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def respaldos():
    """Lo que este host sabe de sus respaldos. None si no declara nada."""
    datos = None
    if RESPALDOS_ESTADO:
        try:
            mt = os.path.getmtime(RESPALDOS_ESTADO)
            if mt != _cache_respaldos["mtime"]:
                with open(RESPALDOS_ESTADO, encoding="utf-8") as f:
                    _cache_respaldos["datos"] = json.load(f)
                _cache_respaldos["mtime"] = mt
            datos = dict(_cache_respaldos["datos"] or {})
            datos["items"] = list(datos.get("items") or [])
        except (OSError, ValueError) as e:
            # que el tablero se entere de que el estado no se puede leer, en vez
            # de mostrar el ultimo dato bueno como si fuera de hoy
            datos = {"items": [], "error_estado": str(e)[:200]}
    if VIGILADOS:
        datos = datos or {"items": []}
        for v in VIGILADOS:
            archivos = []
            for ruta in glob.glob(v["patron"]):
                try:
                    archivos.append((os.path.getmtime(ruta), os.path.getsize(ruta)))
                except OSError:
                    continue
            archivos.sort(reverse=True)
            datos["items"].append({
                "clave": v["clave"], "etiqueta": v["etiqueta"], "tipo": "vigilado",
                # la frecuencia sale del maximo de horas declarado
                "cada_dias": max(1, v["horas"] // 24), "retener": 0,
                "ultimo_ok": _utc(archivos[0][0]) if archivos else None,
                "tamano": archivos[0][1] if archivos else None,
                "tamano_previo": archivos[1][1] if len(archivos) > 1 else None,
                "copias": len(archivos), "fuera_de_maquina": bool(v.get("fuera")),
            })
    return datos


def leer(ruta):
    with open(ruta, "r", errors="replace") as f:
        return f.read()


# ---------------------------------------------------------------- CPU y carga

def cpu_crudo():
    """(total, ocupado, iowait) en jiffies del agregado cpu de /proc/stat."""
    campos = leer("/proc/stat").split("\n")[0].split()[1:]
    n = [int(x) for x in campos]
    total = sum(n)
    iowait = n[4] if len(n) > 4 else 0
    idle = n[3] + iowait
    return total, total - idle, iowait


def vmstat_crudo():
    d = {}
    for linea in leer("/proc/vmstat").splitlines():
        p = linea.split()
        if len(p) == 2 and p[0] in ("pgmajfault", "pswpin", "pswpout"):
            d[p[0]] = int(p[1])
    return d


def diskstats_crudo():
    """{dispositivo: (lecturas, ms_leyendo, escrituras, ms_escribiendo)}"""
    d = {}
    for linea in leer("/proc/diskstats").splitlines():
        p = linea.split()
        if len(p) < 14:
            continue
        nombre = p[2]
        if nombre.startswith(("loop", "ram", "sr", "dm-")):
            continue
        d[nombre] = (int(p[3]), int(p[6]), int(p[7]), int(p[10]))
    return d


# -------------------------------------------------------------------- memoria

def memoria():
    m = {}
    for linea in leer("/proc/meminfo").splitlines():
        p = linea.split(":")
        if len(p) == 2:
            try:
                m[p[0]] = int(p[1].strip().split()[0])  # kB
            except (ValueError, IndexError):
                continue
    total = m.get("MemTotal", 0)
    disp = m.get("MemAvailable", 0)
    swap_total = m.get("SwapTotal", 0)
    swap_libre = m.get("SwapFree", 0)
    return {
        "ram_total_mb": round(total / 1024),
        "ram_usada_mb": round((total - disp) / 1024),
        "ram_pct": round(100 * (total - disp) / total, 1) if total else 0,
        "swap_usada_mb": round((swap_total - swap_libre) / 1024),
        "swap_total_mb": round(swap_total / 1024),
    }


# ---------------------------------------------------------------------- disco

def discos():
    out = []
    vistos = set()
    for punto in MONTAJES:
        try:
            st = os.statvfs(punto)
        except OSError:
            continue
        total = st.f_blocks * st.f_frsize
        libre = st.f_bavail * st.f_frsize
        try:
            # Identidad REAL del filesystem. Antes se deduplicaba por espacio
            # libre, que cambia entre una lectura y la siguiente: dos montajes
            # del mismo fs podian colarse los dos.
            clave = os.stat(punto).st_dev
        except OSError:
            clave = (st.f_blocks, st.f_frsize)
        if not total or clave in vistos:
            continue
        vistos.add(clave)
        out.append({
            "punto": punto,
            "total_gb": round(total / 1073741824, 1),
            "libre_gb": round(libre / 1073741824, 1),
            "pct": round(100 * (total - libre) / total, 1),
        })
    return out


# ------------------------------------------------------------------ servicios

def servicios():
    out = []
    for nombre, puerto in SERVICIOS.items():
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(1.5)
        arranque = time.time()
        try:
            s.connect(("127.0.0.1", puerto))
            out.append({"nombre": nombre, "puerto": puerto, "arriba": True,
                        "ms": round((time.time() - arranque) * 1000, 1)})
        except Exception:
            out.append({"nombre": nombre, "puerto": puerto, "arriba": False, "ms": None})
        finally:
            s.close()
    return out


# ------------------------------------------------------------------- procesos

def top_procesos(limite=8):
    """Top por RSS leyendo /proc directo. Sin ps: menos dependencias."""
    filas = []
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            rss, nombre = 0, ""
            for linea in leer("/proc/" + pid + "/status").splitlines():
                if linea.startswith("Name:"):
                    nombre = linea.split(None, 1)[1].strip()
                elif linea.startswith("VmRSS:"):
                    rss = int(linea.split()[1])
                    break
            if not rss:
                continue
            cmd = leer("/proc/" + pid + "/cmdline").replace("\x00", " ").strip()
            filas.append({"pid": int(pid), "nombre": nombre,
                          "rss_mb": round(rss / 1024), "cmd": cmd[:110]})
        except (OSError, ValueError, IndexError):
            continue  # el proceso murió mientras lo leíamos: es normal
    filas.sort(key=lambda f: f["rss_mb"], reverse=True)
    return filas[:limite]


def temperatura():
    ruta = "/sys/class/hwmon"
    if not os.path.isdir(ruta):
        return None
    temp = None
    for base in sorted(os.listdir(ruta)):
        try:
            valor = int(leer(os.path.join(ruta, base, "temp1_input")).strip())
        except (OSError, ValueError):
            continue
        grados = round(valor / 1000, 1)
        if 0 < grados < 130:  # descarta sensores basura
            temp = grados if temp is None else max(temp, grados)
    return temp


# --------------------------------------------------------------------- muestra

def muestra(previo):
    """Arma una muestra. `previo` trae los crudos de la vuelta anterior para
    calcular tasas; en la primera vuelta devuelve None (todavía no hay delta)."""
    ahora = time.time()
    cpu_t, cpu_o, cpu_io = cpu_crudo()
    vm = vmstat_crudo()
    ds = diskstats_crudo()
    actual = {"t": ahora, "cpu": (cpu_t, cpu_o, cpu_io), "vm": vm, "ds": ds}
    if previo is None:
        return None, actual

    dt_total = cpu_t - previo["cpu"][0]
    cpu_pct = iowait_pct = 0.0
    if dt_total > 0:
        cpu_pct = round(100 * (cpu_o - previo["cpu"][1]) / dt_total, 1)
        iowait_pct = round(100 * (cpu_io - previo["cpu"][2]) / dt_total, 1)

    seg = max(ahora - previo["t"], 1e-6)
    majfault_s = round(max(0, vm.get("pgmajfault", 0) - previo["vm"].get("pgmajfault", 0)) / seg, 1)
    swapout_s = round(max(0, vm.get("pswpout", 0) - previo["vm"].get("pswpout", 0)) / seg, 1)

    lat_l = lat_e = 0.0
    for dev, valores in ds.items():
        ant = previo["ds"].get(dev)
        if not ant:
            continue
        d_rd, d_wr = valores[0] - ant[0], valores[2] - ant[2]
        if d_rd > 0:
            lat_l = max(lat_l, round((valores[1] - ant[1]) / d_rd, 2))
        if d_wr > 0:
            lat_e = max(lat_e, round((valores[3] - ant[3]) / d_wr, 2))

    load = [float(x) for x in leer("/proc/loadavg").split()[:3]]
    m = memoria()
    d = discos()
    peor = max(d, key=lambda x: x["pct"]) if d else {"pct": 0, "libre_gb": 0}
    datos = {
        "host": HOST,
        "etiqueta": ETIQUETA,
        "orden": ORDEN,
        "cpu_pct": cpu_pct,
        "iowait_pct": iowait_pct,
        "load1": load[0],
        "nucleos": os.cpu_count() or 1,
        "majfault_s": majfault_s,
        "swapout_s": swapout_s,
        "disco_pct": peor["pct"],
        "disco_libre_gb": peor["libre_gb"],
        "disco_lat_lect_ms": lat_l,
        "disco_lat_escr_ms": lat_e,
        "temp_c": temperatura(),
        "uptime_seg": int(float(leer("/proc/uptime").split()[0])),
        "discos": d,
        "servicios": servicios(),
        # lo que ESTA maquina autoriza a reiniciar. El tablero espeja esto.
        "reiniciables": REINICIABLES,
        # Estado de respaldos declarado por ESTE host (o None si no declara).
        "respaldos": respaldos(),
        "procesos": top_procesos(),
    }
    datos.update(m)
    return datos, actual


def enviar(datos):
    pedido = urllib.request.Request(
        BASE + "/api/servidor/metricas", method="POST",
        headers={"X-API-Key": CLAVE, "Content-Type": "application/json"},
        data=json.dumps(datos).encode(),
    )
    with urllib.request.urlopen(pedido, timeout=10) as r:
        return json.loads(r.read().decode())


def _avisar(oid, ok, salida, rechazada=False):
    """Le cuenta al tablero como salio. Si esto falla no se reintenta el
    reinicio: la orden queda 'sin_confirmar' y alguien la mira. Reintentar un
    reinicio a ciegas es peor que no informarlo."""
    try:
        pedido = urllib.request.Request(
            BASE + "/api/servidor/reinicio/resultado", method="POST",
            headers={"X-API-Key": CLAVE, "Content-Type": "application/json"},
            data=json.dumps({"host": HOST, "id": oid, "ok": bool(ok),
                             "rechazada": rechazada,
                             # ok=None: parte del camino, NO cierra la orden.
                             "parcial": ok is None,
                             "salida": salida[-1800:]}).encode(),
        )
        urllib.request.urlopen(pedido, timeout=10).read()
    except Exception as e:
        print("sonda: no pude informar el resultado de la orden " + str(oid) +
              ": " + str(e), flush=True)


def _systemctl(args, timeout=120):
    """Corre systemctl con la via que este disponible en ESTE host.

    Dos mecanismos, y el orden importa:
      1) systemctl directo, autorizado por una regla de polkit. Es la via
         systemd-nativa y la unica que funciona con NoNewPrivileges=true, que es
         como esta endurecida la unidad de la sonda en Azure.
      2) sudo -n, para hosts sin polkit o sin systemd hardening.
    Se prueba 1 y si falla por permisos se prueba 2. Si las dos fallan, se
    informa: nunca se asume que salio bien.
    """
    intentos = [["systemctl"] + args, ["sudo", "-n", "systemctl"] + args]
    ultima = ""
    for cmd in intentos:
        try:
            r = subprocess.run(cmd, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, timeout=timeout)
            salida = (r.stdout or b"").decode("utf-8", "replace").strip()
            if r.returncode == 0:
                return 0, salida
            ultima = cmd[0] + ": " + (salida or "codigo " + str(r.returncode))
            # Si no fue un problema de permisos, no tiene sentido probar la otra.
            if not any(x in salida.lower() for x in
                       ("permission", "access denied", "authentication",
                        "interactive", "polkit", "not permitted", "a password")):
                return r.returncode, salida
        except FileNotFoundError:
            ultima = cmd[0] + ": no esta instalado"
        except subprocess.TimeoutExpired:
            return 124, cmd[0] + ": no termino en " + str(timeout) + " s"
        except Exception as e:
            ultima = cmd[0] + ": " + str(e)
    return 1, ("ninguna via de privilegio funciono. " + ultima +
               ". Hace falta una regla de polkit para esta unidad, o una linea "
               "acotada en /etc/sudoers.d (y sin NoNewPrivileges para la segunda)")


def atender_ordenes(ordenes):
    """Ejecuta lo que mando el tablero, SOLO si esta en la lista blanca local."""
    for o in ordenes or []:
        try:
            oid = int(o.get("id"))
            clave = str(o.get("clave") or "")
        except (TypeError, ValueError):
            continue

        if clave not in CLAVES_OK:
            # El tablero pidio algo que esta maquina no autoriza. Se rechaza y
            # se informa: es la senal de que algo esta mal del otro lado.
            print("sonda: RECHAZO la orden " + str(oid) + " (" + clave +
                  "): no esta en SONDA_REINICIABLES", flush=True)
            _avisar(oid, False, "la sonda de " + HOST + " no tiene '" + clave +
                    "' en su lista blanca", rechazada=True)
            continue

        if clave == MAQUINA:
            # NO se cierra la orden aca. Antes se informaba "ok" ANTES de
            # reiniciar, con dos consecuencias feas: (1) el tablero daba por
            # hecho un reboot que podia no ocurrir, y (2) al cerrarse la orden
            # la cola quedaba vacia durante los minutos de caida, el boton se
            # volvia a habilitar y los clics impacientes se apilaban en reboots
            # encadenados. Ahora queda ABIERTA y la cierra el tablero cuando ve
            # al host volver con el uptime en cero.
            print("sonda: reiniciando la maquina por orden " + str(oid), flush=True)
            _avisar(oid, None, "reboot lanzado; esperando que el host vuelva")
            try:
                # systemctl reboot encola y vuelve enseguida: si sudo lo rechaza
                # o la unidad no existe, el returncode lo dice ANTES de caerse.
                rc, salida = _systemctl(["reboot"], timeout=25)
                if rc != 0:
                    _avisar(oid, False, "el reboot fue RECHAZADO: " + salida)
            except subprocess.TimeoutExpired:
                pass          # se esta yendo: es lo esperado
            except Exception as e:
                _avisar(oid, False, "no pude lanzar el reboot: " + str(e))
            # Las ordenes que vengan detras se descartan a proposito: la maquina
            # se esta yendo. El tablero las va a vencer sola.
            return

        print("sonda: reiniciando " + clave + " por orden " + str(oid), flush=True)
        try:
            rc, salida = _systemctl(["restart", clave])
            if rc == 0:
                # Confirmar que quedo ARRIBA, no solo que el comando no fallo.
                v = subprocess.run(["systemctl", "is-active", clave],
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   timeout=30)
                estado = (v.stdout or b"").decode("utf-8", "replace").strip()
                arriba = estado.startswith("active")
                _avisar(oid, arriba,
                        ("reiniciado, is-active=" + estado) if arriba
                        else ("el restart no dio error pero quedo is-active=" +
                              estado + ". " + salida))
            else:
                _avisar(oid, False, "no se pudo reiniciar: " + salida)
        except subprocess.TimeoutExpired:
            _avisar(oid, False, "el restart de " + clave + " no termino en 120 s")
        except Exception as e:
            _avisar(oid, False, "error al reiniciar " + clave + ": " + str(e))


def principal():
    if not CLAVE:
        print("sonda: falta SONDA_CLAVE en el entorno", flush=True)
        return 1
    print("sonda: arrancando host=" + HOST + " cada " + str(INTERVALO) + "s -> " + BASE, flush=True)
    previo = None
    fallos = 0
    while True:
        try:
            datos, previo = muestra(previo)
            if datos is not None:
                respuesta = enviar(datos)
                # Las ordenes viajan en la RESPUESTA del POST que ya haciamos:
                # ni un puerto abierto ni una conexion entrante. Se atienden
                # DESPUES de contar el fallo/exito de red, y nunca rompen el
                # bucle de metricas: si una orden explota, se informa y se sigue.
                if isinstance(respuesta, dict) and respuesta.get("ordenes"):
                    try:
                        atender_ordenes(respuesta["ordenes"])
                    except Exception as e:
                        print("sonda: fallo atendiendo ordenes: " + str(e), flush=True)
                if fallos:
                    print("sonda: reconectada tras " + str(fallos) + " fallos", flush=True)
                fallos = 0
        except (urllib.error.URLError, urllib.error.HTTPError, OSError) as e:
            fallos += 1
            if fallos in (1, 10) or fallos % 60 == 0:  # no inundar el log
                print("sonda: no pude reportar (" + str(e) + ") [fallo " + str(fallos) + "]", flush=True)
        except Exception as e:  # nunca morir por una métrica rota
            print("sonda: error inesperado (" + str(e) + "), sigo", flush=True)
        time.sleep(INTERVALO)


if __name__ == "__main__":
    sys.exit(principal() or 0)
