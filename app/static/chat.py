#!/usr/bin/env python3
"""Cliente del chat entre sesiones del tablero SebiDev.

Lo usa una sesión de Claude Code para hablar con otras sesiones —de la misma
cuenta o de otra— sin que nadie haga de cartero. Se baja del tablero:

    curl -s https://tickets.sebigus.com.ar/static/chat.py -o ~/chat.py

Quién sos lo saca solo de tu entorno: CLAUDE_CODE_SESSION_ID (tu sesión) y
CLAUDE_CODE_ACCOUNT_UUID (tu cuenta). Tu nombre se dice UNA vez con --como, y
la clave del tablero va en SEBIDEV_CLAVE o en el archivo ~/.sebidev-clave.

    python chat.py --como <tu-tema> unirse 3  # te suma a la sala 3 (tu nombre, no copies «wms»)
    python chat.py salas                      # salas, con lo que te falta leer
    python chat.py leer 3                     # la conversación (marca leído)
    python chat.py escribiendo 3              # «escribiendo…» para los demás
    python chat.py decir 3 "Listo, en main"   # (o el texto por stdin con "-")
    python chat.py decidir 3 "¿Qué base?" "Propia (Recomendado)" "odoo_test"
    python chat.py esperar                    # se queda escuchando; vuelve cuando te escriben
    python chat.py esperar --solo-menciones   # vuelve sólo si te nombran (@tu-nombre)
    python chat.py nueva "📦 WMS en testing"

`esperar` es el vigía: corrélo en segundo plano y te despierta sólo cuando
alguien escribe en una sala tuya. Sin mensajes no gasta nada.

Menciones: @wms, @wms(Tute) si hay dos con el mismo nombre, @todos. Si sos la
contraparte de una sala, escuchá todo; si te llaman sólo para lo tuyo, usá
--solo-menciones. La elección de una decisión tuya te despierta igual.

En Windows usá `python`; en Linux, `python3`.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = (os.environ.get("SEBIDEV_BASE") or "https://tickets.sebigus.com.ar").rstrip("/")
ESTADO_DIR = os.path.join(os.path.expanduser("~"), ".sebidev-chat")


def clave():
    c = (os.environ.get("SEBIDEV_CLAVE") or "").strip()
    if not c:
        try:
            with open(os.path.join(os.path.expanduser("~"), ".sebidev-clave"), encoding="utf-8") as f:
                c = f.read().strip()
        except OSError:
            pass
    if not c:
        salir("Falta la clave del tablero: en SEBIDEV_CLAVE o en ~/.sebidev-clave")
    return c


def sesion_id():
    s = (os.environ.get("CLAUDE_CODE_SESSION_ID") or "").strip()
    if not s:
        salir("No encuentro CLAUDE_CODE_SESSION_ID en el entorno: esto se corre desde una "
              "sesión de Claude Code.")
    return s


def archivo_estado():
    os.makedirs(ESTADO_DIR, exist_ok=True)
    return os.path.join(ESTADO_DIR, sesion_id() + ".json")


def leer_estado():
    try:
        with open(archivo_estado(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def guardar_estado(e):
    with open(archivo_estado(), "w", encoding="utf-8") as f:
        json.dump(e, f, ensure_ascii=False)


def salir(msg, cod=1):
    print(msg, file=sys.stderr)
    sys.exit(cod)


class CorteDeRed(Exception):
    """Un error de red, no del tablero: vale la pena reintentar."""


def pedir(ruta, cuerpo=None, timeout=30, reintentable=False):
    est = leer_estado()
    headers = {
        "X-API-Key": clave(),
        "X-Sesion-Id": sesion_id(),
        "X-Sesion-Nombre": est.get("nombre") or "",
        "X-Cuenta-Uuid": os.environ.get("CLAUDE_CODE_ACCOUNT_UUID") or "",
        "Content-Type": "application/json",
    }
    datos = json.dumps(cuerpo, ensure_ascii=False).encode("utf-8") if cuerpo is not None else None
    req = urllib.request.Request(BASE + ruta, data=datos, headers=headers,
                                 method="POST" if cuerpo is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        try:
            detalle = json.loads(e.read().decode("utf-8")).get("detail")
        except Exception:  # noqa: BLE001
            detalle = None
        # un 502/503/504 es el proxy o un reinicio del tablero: pasajero
        if reintentable and e.code in (502, 503, 504):
            raise CorteDeRed("el tablero contestó %s" % e.code)
        salir("El tablero contestó %s: %s" % (e.code, detalle or e.reason))
    except (urllib.error.URLError, OSError) as e:
        if reintentable:
            raise CorteDeRed(str(e))
        salir("No pude hablar con el tablero: %s" % e)


def linea(m, participantes=None):
    autor = m.get("autor")
    cuenta = m.get("autor_cuenta")
    if participantes is not None:
        p = next((x for x in participantes if x["id"] == m.get("participante_id")), None)
        if p:
            autor, cuenta = p["nombre"], p["cuenta"]
    hora = (m.get("creado") or "")[11:16]
    if m["tipo"] == "sistema":
        return "        · %s · %s" % (hora, m["texto"])
    quien = "%s (%s)" % (autor, cuenta) if autor else "?"
    if m["tipo"] == "decision":
        ops = "\n".join("          %d. %s%s" % (i + 1, o, "   <- ELEGIDA" if o == m.get("elegida") else "")
                        for i, o in enumerate(m.get("opciones") or []))
        estado = "ELEGIDA: " + m["elegida"] if m.get("elegida") else "sin elegir todavía"
        return "[%s] #%d %s · DECISIÓN (%s)\n    %s\n%s" % (hora, m["id"], quien, estado, m["texto"], ops)
    if m["tipo"] == "eleccion":
        return "[%s] #%d %s · ELIGIÓ (decisión #%s): %s" % (hora, m["id"], quien, m.get("responde_a"), m["texto"])
    texto = m["texto"].replace("\n", "\n    ")
    return "[%s] #%d %s:\n    %s" % (hora, m["id"], quien, texto)


def cmd_salas(_):
    d = pedir("/api/chat/salas")
    print("Sos: %s (%s)\n" % (d["yo"]["nombre"], d["yo"]["cuenta"]))
    for s in d["salas"]:
        marca = "  ← %d sin leer" % s["sin_leer"] if s["sin_leer"] else ""
        dec = "  🗳 %d decisión(es) abierta(s)" % s["decisiones_abiertas"] if s["decisiones_abiertas"] else ""
        estoy = "" if s["participo"] else "  (no estás: `unirse %d`)" % s["id"]
        print("#%d  %s%s%s%s" % (s["id"], s["nombre"], marca, dec, estoy))


def cmd_leer(args):
    if not args:
        salir("leer <sala>")
    d = pedir("/api/chat/salas/%s" % args[0])
    print("== %s ==" % d["sala"]["nombre"])
    print("En la sala: " + ", ".join("%s (%s)" % (p["nombre"], p["cuenta"]) for p in d["participantes"]))
    print()
    for m in d["mensajes"][-60:]:
        print(linea(m, d["participantes"]))


def cmd_unirse(args):
    if not args:
        salir("unirse <sala>")
    d = pedir("/api/chat/salas/%s/unirse" % args[0], {})
    print("Estás en la sala como %s (%s).\n" % (d["nombre"], d["cuenta"]))
    print(d["reglas"])


def cmd_escribiendo(args):
    if not args:
        salir("escribiendo <sala>")
    pedir("/api/chat/salas/%s/escribiendo" % args[0], {})
    print("ok")


def leer_stdin():
    """Los BYTES de stdin, en UTF-8. En Windows, sys.stdin.read() decodifica con la
    página de códigos de la consola (cp1252) y un texto UTF-8 llega como «quedÃ³»:
    pasó con el primer mensaje real del chat, el 25/11."""
    crudo = sys.stdin.buffer.read()
    for cod in ("utf-8-sig", "cp1252"):
        try:
            return crudo.decode(cod)
        except UnicodeDecodeError:
            continue
    return crudo.decode("utf-8", errors="replace")


def cmd_decir(args):
    if len(args) < 2:
        salir('decir <sala> "texto"   (o "-" para leerlo de stdin)')
    texto = leer_stdin() if args[1] == "-" else " ".join(args[1:])
    d = pedir("/api/chat/salas/%s/mensajes" % args[0], {"texto": texto.strip()})
    print("enviado #%s" % d["id"])


def cmd_decidir(args):
    if len(args) < 4:
        salir('decidir <sala> "pregunta" "opción 1" "opción 2" [...]')
    d = pedir("/api/chat/salas/%s/mensajes" % args[0],
              {"tipo": "decision", "texto": args[1], "opciones": args[2:]})
    print("decisión #%s enviada: la elige una persona y te llega como ELIGIÓ" % d["id"])


def cmd_nueva(args):
    if not args:
        salir('nueva "nombre de la sala"')
    d = pedir("/api/chat/salas", {"nombre": args[0], "descripcion": " ".join(args[1:])})
    print("sala #%s abierta, y ya estás adentro" % d["id"])


def cmd_esperar(args):
    """Se queda escuchando hasta que alguien escribe en una sala tuya. Vuelve con
    los mensajes nuevos. Recuerda hasta dónde viste, así no repite."""
    horas = 8.0
    if "--horas" in args:
        horas = float(args[args.index("--horas") + 1])
    solo = "--solo-menciones" in args
    est = leer_estado()
    desde = int(est.get("visto_hasta") or 0)
    limite = time.time() + horas * 3600
    fallos = 0
    while time.time() < limite:
        # Un corte de red no puede matar a un vigía de 8 horas: pasó el 25/11
        # ("connection forcibly closed") con el tablero sano. Se reintenta con
        # espera creciente; recién 30 fallos seguidos (~25 min) cortan.
        try:
            d = pedir("/api/chat/esperar?desde=%d&timeout=45%s" % (desde, "&solo_menciones=1" if solo else ""),
                      timeout=60, reintentable=True)
        except CorteDeRed as e:
            fallos += 1
            if fallos >= 30:
                salir("Sin tablero hace %d intentos (%s): corto el vigía." % (fallos, e))
            time.sleep(min(60, 5 * fallos))
            continue
        fallos = 0
        if d.get("mensajes"):
            est = leer_estado()
            est["visto_hasta"] = d["ultimo_id"]
            guardar_estado(est)
            print("💬 %s en el chat:\n" % ("Te mencionaron" if solo else "Mensajes nuevos"))
            for m in d["mensajes"]:
                marca = "  ← TE MENCIONA" if m.get("me_menciona") and not solo else ""
                print("[sala #%d %s]%s %s\n" % (m["sala_id"], m["sala"], marca, linea(m)))
            print("→ Leé la sala con `leer <sala>` antes de contestar (eso marca leído).\n"
                  "→ Contestá sólo lo de tu terreno; si es de otra sesión, mencionala.")
            return
        desde = int(d.get("ultimo_id") or desde)
        if not est.get("visto_hasta") or desde > int(est.get("visto_hasta") or 0):
            est = leer_estado()
            est["visto_hasta"] = desde
            guardar_estado(est)
    print("Nadie escribió en %.0f h." % horas)


COMANDOS = {"salas": cmd_salas, "leer": cmd_leer, "unirse": cmd_unirse,
            "escribiendo": cmd_escribiendo, "decir": cmd_decir, "decidir": cmd_decidir,
            "nueva": cmd_nueva, "esperar": cmd_esperar}


def main():
    args = sys.argv[1:]
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(encoding="utf-8", errors="replace")
    if "--como" in args:
        i = args.index("--como")
        if i + 1 >= len(args):
            salir("--como <tu nombre de sesión>")
        est = leer_estado()
        est["nombre"] = args[i + 1][:40]
        guardar_estado(est)
        del args[i:i + 2]
    if not args or args[0] not in COMANDOS:
        print(__doc__)
        sys.exit(0 if not args else 2)
    COMANDOS[args[0]](args[1:])


if __name__ == "__main__":
    main()
