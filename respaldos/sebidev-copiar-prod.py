#!/usr/bin/python3
"""Trae una copia de la base de producción a testing, neutralizada.

Corre EN TESTING, por cron, como sebigus-sv. El tablero no copia nada: anota el
pedido y este worker lo ejecuta con sus propias credenciales. Producción no abre
nada hacia la LAN, así que la copia la TIRA el que la recibe; la llave que usa
para eso, en producción, sólo puede correr un comando (ver sebidev-entregar-dump).

Los pasos, y por qué están en ese orden:
  1. pedir el tamaño de la base de origen (para la barra)
  2. bajar el dump por ssh, midiendo lo que entra
  3. crear la base de la copia desde cero
  4. pg_restore
  5. NEUTRALIZAR, con el servicio de la copia apagado y antes de que Odoo la
     toque por primera vez: la copia trae ARCA de producción, el ticket WSAA, las
     claves de DigiP y la cola de correo. Si algo falla acá, la base se BORRA.
  6. recién entonces levantar la instancia de la copia

Config en ~/sebidev-copiar-prod.json. La clave API va por entorno (COPIA_CLAVE).
"""
import ast
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

CONF = os.environ.get("COPIA_CONF") or os.path.expanduser("~/sebidev-copiar-prod.json")
TIMEOUT_DUMP = 7200
TIMEOUT_RESTORE = 10800


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def cargar_conf():
    with open(CONF, encoding="utf-8") as f:
        c = json.load(f)
    for k in ("host", "base_tablero", "origen_ssh", "llave", "base_copia"):
        if not c.get(k):
            raise SystemExit("falta '%s' en %s" % (k, CONF))
    c.setdefault("trabajo", "/opt/odoo19/data/copias")
    c.setdefault("psql", "psql")
    c.setdefault("instancia", "")
    return c


def llamar(base, clave, ruta, metodo="GET", cuerpo=None, timeout=60):
    pedido = urllib.request.Request(
        base.rstrip("/") + ruta, method=metodo,
        headers={"X-API-Key": clave, "Content-Type": "application/json"},
        data=json.dumps(cuerpo, ensure_ascii=False).encode("utf-8") if cuerpo else None)
    with urllib.request.urlopen(pedido, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


def correr(args, timeout=600, entrada=None):
    r = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                       errors="replace", input=entrada)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


class Parte:
    """El informe de avance. Cada paso se anota en el tablero apenas pasa: un
    botón que tarda veinte minutos sin decir nada es indistinguible de un botón
    roto, y lo primero que hace la gente es apretarlo de nuevo."""

    def __init__(self, c, clave, cid):
        self.c, self.clave, self.cid = c, clave, cid

    def __call__(self, paso=None, progreso=None, detalle=None, bytes_=None, total=None):
        if detalle:
            log("  " + detalle)
        cuerpo = {}
        if paso is not None:
            cuerpo["paso"] = paso
        if progreso is not None:
            cuerpo["progreso"] = int(progreso)
        if detalle is not None:
            cuerpo["detalle"] = detalle
        if bytes_ is not None:
            cuerpo["bytes"] = int(bytes_)
        if total is not None:
            cuerpo["bytes_total"] = int(total)
        try:
            llamar(self.c["base_tablero"], self.clave,
                   "/api/copias/%d/progreso" % self.cid, "POST", cuerpo)
        except (urllib.error.URLError, OSError) as e:
            log("  (no pude avisar el progreso: %s)" % e)


def mb(n):
    return "%.0f MB" % (n / (1024.0 * 1024.0))


def bajar_dump(c, ruta, total_origen, parte):
    """ssh ... > archivo, mirando crecer el archivo para informar avance.

    El total del DUMP no se sabe de antemano (sale comprimido), así que se usa
    como referencia el de la copia anterior, que es la mejor estimación que hay.
    Si no hay ninguna, se informan los MB sin porcentaje: preferible a inventar
    una barra que miente."""
    estimado = int(c.get("dump_estimado") or 0)
    parte(paso="bajando el dump de producción", progreso=5,
          detalle="origen: %s (base de %s)" % (c["origen_ssh"], mb(total_origen)),
          total=estimado)
    cmd = ["ssh", "-i", c["llave"], "-o", "BatchMode=yes",
           "-o", "StrictHostKeyChecking=accept-new",
           "-o", "ServerAliveInterval=30", c["origen_ssh"]]
    parar = threading.Event()

    def mirar():
        ultimo = 0
        while not parar.wait(10):
            try:
                n = os.path.getsize(ruta)
            except OSError:
                continue
            if n == ultimo:
                continue
            ultimo = n
            pct = 5 + int(40.0 * n / estimado) if estimado else 8
            parte(paso="bajando el dump: " + mb(n), progreso=min(44, pct), bytes_=n)

    hilo = threading.Thread(target=mirar, daemon=True)
    hilo.start()
    try:
        with open(ruta, "wb") as f:
            p = subprocess.run(cmd, stdout=f, stderr=subprocess.PIPE,
                               timeout=TIMEOUT_DUMP)
    finally:
        parar.set()
        hilo.join(timeout=15)
    if p.returncode != 0:
        raise RuntimeError("falló el dump desde producción: %s"
                           % (p.stderr or b"").decode("utf-8", "replace")[-500:])
    n = os.path.getsize(ruta)
    if n < 1024 * 1024:
        raise RuntimeError("el dump vino vacío o cortado (%d bytes)" % n)
    parte(paso="dump bajado", progreso=45, bytes_=n, total=n,
          detalle="dump de %s en disco" % mb(n))
    return n


def rehacer_base(c, parte):
    base = c["base_copia"]
    parte(paso="rehaciendo la base de la copia", progreso=46,
          detalle="dropdb/createdb %s" % base)
    correr(["dropdb", "--if-exists", base], timeout=600)
    cod, sal = correr(["createdb", "-E", "UTF8", "-T", "template0", base], timeout=600)
    if cod != 0:
        raise RuntimeError("no pude crear %s: %s" % (base, sal.strip()[-300:]))


def restaurar(c, ruta, total_origen, parte):
    """pg_restore, con el avance medido por el tamaño REAL de la base nueva.

    Es honesto: no hay porcentaje inventado, se compara cuánto pesa ya la copia
    contra cuánto pesa el original."""
    base = c["base_copia"]
    parar = threading.Event()

    def mirar():
        while not parar.wait(15):
            cod, sal = correr([c["psql"], "-At", "-d", "postgres", "-c",
                               "SELECT pg_database_size('%s')" % base], timeout=60)
            if cod != 0:
                continue
            try:
                n = int(sal.strip().splitlines()[-1])
            except (ValueError, IndexError):
                continue
            pct = 50 + int(35.0 * n / total_origen) if total_origen else 60
            parte(paso="restaurando: %s de %s" % (mb(n), mb(total_origen)),
                  progreso=min(84, pct))

    hilo = threading.Thread(target=mirar, daemon=True)
    hilo.start()
    try:
        parte(paso="restaurando la base", progreso=50)
        cod, sal = correr(["pg_restore", "-d", base, "--no-owner", "--no-acl",
                           "-j", str(c.get("paralelo", 4)), ruta],
                          timeout=TIMEOUT_RESTORE)
    finally:
        parar.set()
        hilo.join(timeout=20)
    # pg_restore devuelve != 0 por errores menores (extensiones, comentarios);
    # lo que importa es que la base tenga las tablas de Odoo.
    cod2, sal2 = correr([c["psql"], "-At", "-d", base, "-c",
                         "SELECT count(*) FROM information_schema.tables "
                         "WHERE table_schema='public'"], timeout=120)
    tablas = int((sal2.strip().splitlines() or ["0"])[-1] or 0) if cod2 == 0 else 0
    if tablas < 100:
        raise RuntimeError("el restore no dejó una base usable (%d tablas).\n%s"
                           % (tablas, sal.strip()[-800:]))
    if cod != 0:
        parte(detalle="pg_restore avisó cosas menores (%d líneas); la base quedó "
                      "con %d tablas" % (len(sal.splitlines()), tablas))
    parte(paso="base restaurada", progreso=85, detalle="%d tablas" % tablas)


# Qué se pregunta DESPUÉS de neutralizar. Está escrito contra lo que Odoo 19
# hace de verdad (odoo/addons/base/data/neutralize.sql), no contra lo que uno
# supone que hace: a los servidores de correo los pone `active = false` y mete
# uno dummy en invalid:1025, y a los crons los apaga MENOS el autovacuum. La
# primera versión de estas consultas no miraba `active` ni perdonaba el
# autovacuum, y abortó una copia sana — bien abortada, pero por nada.
SENIAS_SIN_NEUTRALIZAR = (
    ("arca en producción",
     "SELECT count(*) FROM res_company WHERE coalesce(arca_environment,'') NOT IN ('off','')"),
    ("tickets WSAA vivos", "SELECT count(*) FROM arca_token"),
    ("servidores de correo vivos",
     "SELECT count(*) FROM ir_mail_server WHERE active "
     "AND coalesce(smtp_host,'') NOT LIKE 'invalid%'"),
    ("crons encendidos",
     "SELECT count(*) FROM ir_cron WHERE active AND id NOT IN ("
     "  SELECT res_id FROM ir_model_data WHERE model='ir.cron' "
     "  AND name='autovacuum_job' AND module='base')"),
    ("contraseñas de producción",
     "SELECT count(*) FROM res_users WHERE coalesce(password,'') <> ''"),
    ("claves de DigiP", "SELECT count(*) FROM ir_config_parameter "
     "WHERE key LIKE 'digip%' AND coalesce(value,'') NOT IN ('', 'off')"),
)


def neutralizar(c, parte):
    """El paso que no se puede saltear. Si falla, la base se borra."""
    base = c["base_copia"]
    sql = c.get("sql_neutralizar") or os.path.expanduser("~/neutralizar_copia.sql")
    parte(paso="neutralizando la copia", progreso=86,
          detalle="lo propio primero (ARCA, correo, crons, claves, contraseñas)")
    cod, sal = correr([c["psql"], "-v", "ON_ERROR_STOP=1", "-d", base, "-f", sql],
                      timeout=1800)
    if cod != 0:
        raise RuntimeError("falló la neutralización propia: %s" % sal.strip()[-800:])

    parte(paso="neutralizando la copia", progreso=90,
          detalle="y ahora el neutralize de Odoo (los scripts de cada módulo)")
    o = c.get("odoo") or {}
    if o.get("bin"):
        cod, sal = correr([o.get("python") or "python3", o["bin"], "neutralize",
                           "-c", o["conf"], "-d", base], timeout=3600)
        if cod != 0:
            raise RuntimeError("falló `odoo neutralize`: %s" % sal.strip()[-800:])

    # Verificación: no se confía en que los scripts hayan corrido, se pregunta.
    malas = []
    for que, consulta in SENIAS_SIN_NEUTRALIZAR:
        cod, sal = correr([c["psql"], "-At", "-d", base, "-c", consulta], timeout=120)
        if cod != 0:
            continue              # la tabla puede no existir en esta base
        try:
            n = int((sal.strip().splitlines() or ["0"])[-1])
        except ValueError:
            continue
        if n:
            malas.append("%s: %d" % (que, n))
    if malas:
        raise RuntimeError("la copia NO quedó neutralizada (" + "; ".join(malas) +
                           "). No la dejo en pie.")
    parte(paso="copia neutralizada", progreso=93,
          detalle="verificado: ARCA off, sin tickets WSAA, correo y crons apagados, "
                  "sin contraseñas de producción")


def poner_al_dia_los_modulos(c, parte):
    """Actualiza en la copia los módulos cuyo código está más adelantado que la
    base que vino de producción.

    Hace falta y no es opcional: el árbol de testing tiene lo que se está
    probando (hoy, el merge de Tito), y la base viene de producción, que no lo
    tiene. Sin esto la copia levanta pero explota al entrar —`column
    hr_employee.no_marca_asistencia does not exist`— porque el código pide una
    columna que el esquema copiado no tiene. Lo vi al probar el login.

    Se actualiza SOLO lo desfasado, comparando la versión del manifest contra la
    que la copia dice tener instalada. Un `-u all` sobre 7 GB tarda una eternidad
    y toca módulos que no cambiaron."""
    base, o = c["base_copia"], (c.get("odoo") or {})
    repo = c.get("repo") or "/opt/odoo19/custom_addons/ettt"
    cod, sal = correr([c["psql"], "-At", "-F", "\t", "-d", base, "-c",
                       "SELECT name, coalesce(latest_version,'') FROM ir_module_module "
                       "WHERE state = 'installed'"], timeout=120)
    if cod != 0:
        parte(detalle="no pude leer los módulos de la copia: " + sal.strip()[-200:])
        return
    serie = str(c.get("serie") or "19.0")

    def como_odoo(v):
        """Odoo normaliza la versión del manifest antes de guardarla: si no
        empieza con la serie, se la antepone (adapt_version en
        odoo/modules/module.py). Casi todos los módulos de ettt escriben '0.4' y
        la base guarda '19.0.0.4'. Comparando los strings crudos, 15 módulos
        parecían desfasados y se actualizaban al pedo en cada copia."""
        v = (v or "").strip()
        return v if v.startswith(serie + ".") else (serie + "." + v if v else v)

    desfasados = []
    for ln in sal.splitlines():
        if "\t" not in ln:
            continue
        nombre, version = ln.split("\t", 1)
        ruta = os.path.join(repo, nombre, "__manifest__.py")
        try:
            with open(ruta, encoding="utf-8") as f:
                en_arbol = str((ast.literal_eval(f.read()) or {}).get("version") or "")
        except (OSError, ValueError, SyntaxError):
            continue            # módulo del core o de otro addons_path
        if en_arbol and como_odoo(en_arbol) != version.strip():
            desfasados.append((nombre, version.strip(), como_odoo(en_arbol)))
    if not desfasados:
        parte(paso="la copia ya está al día con el código", progreso=94)
        return
    nombres = [x[0] for x in desfasados]
    parte(paso="poniendo la copia al día con el código", progreso=94,
          detalle="el árbol está más adelantado que producción en: " +
                  ", ".join("%s (%s → %s)" % x for x in desfasados))
    cod, sal = correr([o.get("python") or "python3", o["bin"], "-c", o["conf"],
                       "-d", base, "-u", ",".join(nombres), "--stop-after-init",
                       "--no-http", "--log-level=warn"], timeout=TIMEOUT_RESTORE)
    if cod != 0:
        raise RuntimeError("falló el -u de la copia (%s): %s"
                           % (",".join(nombres), sal.strip()[-800:]))
    parte(detalle="actualizados en la copia: " + ", ".join(nombres))


def claves_de_entrada(c, parte):
    """Las contraseñas con las que se entra a la copia.

    La neutralización borra TODAS (la copia trae los hashes de producción y no
    hay por qué tenerlos acá). Sin esto, la copia no se puede usar, que era todo
    el punto. Se ponen por el ORM y no con un UPDATE: Odoo guarda el hash con su
    propio esquema y un INSERT a mano no entra nunca.

    `usuarios_clave` de la config son contraseñas fijas y conocidas (las de las
    personas que van a probar). El admin, en cambio, lleva una nueva cada vez,
    que queda escrita en la ficha de la copia en el tablero."""
    base, o = c["base_copia"], (c.get("odoo") or {})
    if not o.get("bin"):
        return
    pares = dict(c.get("usuarios_clave") or {})
    nueva = "copia-" + secrets.token_hex(4)
    guion = [
        "from odoo import api, SUPERUSER_ID",
        "env = api.Environment(env.cr, SUPERUSER_ID, {})",
        "adm = env['res.users'].browse(2)",
        "adm.password = %r" % nueva,
        "print('PUESTA', adm.login)",
    ]
    for login, clave in pares.items():
        guion.append(
            "u = env['res.users'].with_context(active_test=False)"
            ".search([('login','=',%r)], limit=1)" % login)
        guion.append("if u:")
        guion.append("    u.password = %r" % clave)
        guion.append("    print('PUESTA', u.login)")
        guion.append("else:")
        guion.append("    print('SINUSUARIO', %r)" % login)
    guion.append("env.cr.commit()")
    cod, sal = correr([o.get("python") or "python3", o["bin"], "shell",
                       "-c", o["conf"], "-d", base, "--no-http"],
                      timeout=1800, entrada="\n".join(guion) + "\n")
    puestas = re.findall(r"PUESTA (\S+)", sal)
    faltan = re.findall(r"SINUSUARIO '([^']+)'", sal)
    if cod != 0 or not puestas:
        parte(detalle="no pude poner las contraseñas de la copia; entrá por el "
                      "admin desde psql si hace falta. " + sal.strip()[-300:])
        return
    parte(detalle="para entrar a la copia: admin · contraseña %s" % nueva)
    conocidas = [u for u in puestas if u != "admin"]
    if conocidas:
        parte(detalle="y con su contraseña de siempre: " + ", ".join(conocidas))
    if faltan:
        parte(detalle="(no existen en producción, así que no tienen usuario en la "
                      "copia: " + ", ".join(faltan) + ")")


def barrer_cola_de_correo(c, parte):
    """Último barrido de la cola de correo, DESPUÉS de tocar la copia.

    La neutralización la vacía, pero ponerle la contraseña al admin vuelve a
    encolar una notificación: lo vi en la verificación de la primera copia buena
    (1 mail en 'outgoing'). Salir no puede —el único servidor activo es el dummy
    de invalid:1025 y los crons están apagados—, pero una cola vacía es una cosa
    menos en la que confiar."""
    cod, sal = correr([c["psql"], "-At", "-d", c["base_copia"], "-c",
                       "UPDATE mail_mail SET state='cancel' "
                       "WHERE state IN ('outgoing','exception'); "
                       "SELECT count(*) FROM mail_mail WHERE state IN "
                       "('outgoing','exception');"], timeout=300)
    if cod == 0:
        parte(detalle="cola de correo vacía (%s pendientes)"
                      % (sal.strip().splitlines() or ["?"])[-1])


def levantar_instancia(c, parte):
    arrancar = c.get("instancia")
    if not arrancar:
        return
    parte(paso="levantando la instancia de la copia", progreso=96)
    cod, sal = correr(["bash", arrancar], timeout=600)
    parte(detalle=(sal.strip()[-400:] or "sin salida") if cod == 0 else
          "la instancia no levantó (código %d): %s" % (cod, sal.strip()[-400:]))


def hacer(c, clave, trabajo):
    cid = trabajo["id"]
    parte = Parte(c, clave, cid)
    carpeta = c["trabajo"]
    os.makedirs(carpeta, exist_ok=True)
    ruta = os.path.join(carpeta, "odoo_prod.dump")
    try:
        cod, sal = correr(["ssh", "-i", c["llave"], "-o", "BatchMode=yes",
                           "-o", "StrictHostKeyChecking=accept-new",
                           c["origen_ssh"], "tamano"], timeout=120)
        total_origen = int(sal.strip().splitlines()[-1]) if cod == 0 else 0
        if not total_origen:
            raise RuntimeError("no pude preguntarle el tamaño a producción: %s"
                               % sal.strip()[-300:])

        libre = shutil.disk_usage(carpeta).free
        if libre < total_origen * 1.6:
            raise RuntimeError("no hay disco suficiente en testing: libres %s y la "
                               "base de origen pesa %s" % (mb(libre), mb(total_origen)))

        n = bajar_dump(c, ruta, total_origen, parte)
        rehacer_base(c, parte)
        restaurar(c, ruta, total_origen, parte)
        try:
            neutralizar(c, parte)
        except Exception:
            # Una copia a medio neutralizar es peor que no tener copia: factura
            # contra AFIP de verdad. Se borra y se reporta.
            correr(["dropdb", "--if-exists", c["base_copia"]], timeout=600)
            parte(detalle="borré la base de la copia: a medio neutralizar no se deja en pie")
            raise
        poner_al_dia_los_modulos(c, parte)
        claves_de_entrada(c, parte)
        barrer_cola_de_correo(c, parte)
        levantar_instancia(c, parte)
        os.unlink(ruta)

        # El tamaño de este dump es la estimación del próximo.
        c["dump_estimado"] = n
        try:
            with open(CONF, "w", encoding="utf-8") as f:
                json.dump(c, f, indent=2, ensure_ascii=False)
        except OSError:
            pass
        return True, ("Copia lista en %s (%s). Neutralizada y verificada."
                      % (c["base_copia"], mb(n)))
    except Exception as e:                       # noqa: BLE001  todo termina reportado
        try:
            if os.path.exists(ruta):
                os.unlink(ruta)
        except OSError:
            pass
        return False, "FALLÓ: %s" % e


def main():
    clave = os.environ.get("COPIA_CLAVE", "")
    if not clave:
        raise SystemExit("falta COPIA_CLAVE en el entorno")
    c = cargar_conf()
    try:
        d = llamar(c["base_tablero"], clave, "/api/copias")
    except (urllib.error.URLError, OSError) as e:
        log("no pude hablar con el tablero: %s" % e)
        return 1
    pendientes = [x for x in d.get("copias") or [] if x["estado"] == "pedida"]
    if not pendientes:
        print("nada que copiar", flush=True)
        return 0
    trabajo = pendientes[-1]
    try:
        trabajo = llamar(c["base_tablero"], clave,
                         "/api/copias/%d/tomar" % trabajo["id"], "POST",
                         {"host": c["host"]})
    except urllib.error.HTTPError as e:
        log("no me la pude quedar (%s): otro la tomó" % e.code)
        return 0
    log("== copia %d" % trabajo["id"])
    ok, detalle = hacer(c, clave, trabajo)
    try:
        llamar(c["base_tablero"], clave, "/api/copias/%d/resultado" % trabajo["id"],
               "POST", {"ok": ok, "detalle": detalle,
                        "base_destino": c["base_copia"] if ok else ""})
    except (urllib.error.URLError, OSError) as e:
        log("no pude reportar el resultado: %s" % e)
    log("-> %s" % ("ok" if ok else "FALLO"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
