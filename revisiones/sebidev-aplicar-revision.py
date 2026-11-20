#!/usr/bin/env python3
"""Ejecutor de revisiones aprobadas: despliega en ESTE host lo que ya se aprobó
en el tablero, actualiza los módulos y reinicia Odoo.

Corre EN EL HOST, con las credenciales del host. El tablero no tiene llaves del
repo ni root acá: sólo dice "esto está aprobado". Mismo modelo que la sonda, el
respaldo nocturno y el vigía de ramas: el permiso vive en el host.

QUÉ HOST SIRVE QUÉ
    Cada host declara en su config los `destinos` que atiende. Testing está en
    la LAN (192.168.30.85) y producción en Azure, que NO llega a la LAN: no hay
    un host que pueda hacer las dos cosas. Lista vacía = este host no aplica
    nada (a prueba de fallas: instalar el script no habilita nada).

TESTING PRUEBA EL MERGE, SIN PUSHEARLO
    A testing no entra la rama pelada: entra `origin/main` + la rama, mergeadas
    acá mismo en detached HEAD. La rama sola no es lo que el merge produciría —
    si salió de un main viejo le faltan módulos que main ya tiene. Y la pregunta
    que hay que contestar es "¿esto es sano para mergear?", que se contesta
    mergeando. Si el merge choca, no se despliega nada y se reporta con los
    archivos en conflicto. Ese merge es local y nunca se pushea: el merge de
    verdad a main viene después, cuando la prueba salió bien.

PRODUCCIÓN SÍ MERGEA, Y HOY NO PUEDE
    La llave del repo en los servidores es de sólo lectura; GitHub lo dice
    textual: "The key you are authenticating with has been marked as read only".
    Sin credencial de escritura este script NO mergea: reporta el fallo y no
    toca nada. Un merge local sin push dejaría main atrasado respecto de lo que
    corre en producción, que es justo la trampa de "desplegado ≠ implementado".

Uso:
    sebidev-aplicar-revision            aplica lo que haya aprobado
    sebidev-aplicar-revision --seco     dice qué haría, sin tocar nada
    sebidev-aplicar-revision --id 7     sólo esa revisión

Config en /etc/sebidev-aplicar-revision.json:
    {
      "host": "testing",
      "destinos": ["testing"],
      "repo": "/opt/odoo19/custom_addons/ettt",
      "ramas": ["hr_tito", "tito_*", "it_*", "rrhh_*"],
      "base_tablero": "https://tickets.sebigus.com.ar",
      "odoo": {
        "python": "/opt/odoo19/venv/bin/python",
        "bin": "/opt/odoo19/odoo/odoo-bin",
        "conf": "/etc/odoo19.conf",
        "db": "odoo_test",
        "puerto": 8069,
        "reiniciar": "/home/sebigus-sv/reiniciar_odoo.sh"
      }
    }
La clave API va en la variable de entorno APLICAR_CLAVE (EnvironmentFile),
nunca en el JSON ni en la línea de comandos.
"""
import ast
import fcntl
import fnmatch
import getpass
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

# /etc es lo normal, pero testing esta endurecido y ahi no hay sudo sin clave:
# el ejecutor corre como sebigus-sv (el mismo usuario del servicio y del
# repo) y su config vive en su home. APLICAR_CONF deja elegir cual.
CONF = os.environ.get("APLICAR_CONF") or "/etc/sebidev-aplicar-revision.json"
# El -u de varios módulos puede tardar. Más que esto es que algo se colgó.
# El MISMO archivo que usan los deploys a mano (deploy_devi_prod_v2). Sin esto
# dos deploys se pisan en el mismo repo: paso el 03/11 a las 21:06, con 35
# segundos de diferencia, y produccion quedo un commit atras.
CANDADO = "/var/lock/odoo19-deploy"

TIMEOUT_UPDATE = 1800
TIMEOUT_REINICIO = 300
# Lo que se manda al tablero como "salida". El endpoint recorta a 8000 igual;
# se recorta acá también para no mandar megabytes por la red.
MAX_SALIDA = 7000


def log(*a):
    print(*a, flush=True)


# --------------------------------------------------------------------- config
def cargar_conf():
    with open(CONF, encoding="utf-8") as f:
        c = json.load(f)
    c.setdefault("host", socket.gethostname())
    c.setdefault("destinos", [])          # vacio = este host no aplica nada
    c.setdefault("ramas", [])             # vacio = ninguna rama habilitada
    c.setdefault("base_tablero", "https://tickets.sebigus.com.ar")
    c.setdefault("permite_push", False)   # escritura en el repo: apagado
    o = c.setdefault("odoo", {})
    for k in ("python", "bin", "conf", "db", "reiniciar", "log"):
        o.setdefault(k, "")
    # Con quién corre Odoo. Importa para DOS cosas y las dos tumbaron
    # producción el 03/11 (ERR-0678): el -u tiene que correr con ESE usuario
    # (la base usa autenticación peer: root no entra) y el árbol tiene que
    # quedar legible para ÉL. Si no está declarado, se deduce del dueño del
    # repo, que es quien Odoo necesita ser para leerlo.
    o.setdefault("corre_como", "")
    o.setdefault("puerto", 8069)
    if not c.get("repo"):
        raise SystemExit("falta 'repo' en " + CONF)
    return c


# ------------------------------------------------------------------- utilidad
def correr(args, timeout=120, cwd=None, entorno=None):
    """Devuelve (codigo, salida). Nunca levanta: el que decide es quien llama,
    porque casi todos los errores de acá hay que REPORTARLOS al tablero, no
    morirse en silencio."""
    env = dict(os.environ)
    if entorno:
        env.update(entorno)
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                           cwd=cwd, env=env, errors="replace")
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, "se pasó de %d segundos y se lo cortó" % timeout
    except OSError as e:
        return 127, str(e)


class Candado:
    """Candado compartido con los deploys manuales, sobre el repo de prod.

    No bloquea: si hay otro deploy corriendo, este ciclo no hace nada y vuelve
    en el proximo. Preferimos esperar cinco minutos antes que dos procesos
    reescribiendo el mismo working tree."""

    def __init__(self, ruta=CANDADO):
        self.ruta = ruta
        self.fd = None

    def __enter__(self):
        self.fd = os.open(self.ruta, os.O_CREAT | os.O_RDWR, 0o666)
        try:
            # 666 explicito: el umask lo deja en 644 y entonces un deploy que
            # no corra como root no puede ni abrirlo para tomarlo. El archivo
            # no guarda nada: solo sirve de candado.
            os.fchmod(self.fd, 0o666)
        except OSError:
            pass
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(self.fd)
            self.fd = None
            return None
        os.truncate(self.fd, 0)
        os.write(self.fd, ("sebidev-aplicar-revision pid %d\n" % os.getpid()).encode())
        return self

    def __exit__(self, *a):
        if self.fd is not None:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
            os.close(self.fd)
            self.fd = None


def duenio_de(ruta):
    """Usuario y grupo de un archivo, por nombre."""
    st = os.stat(ruta)
    try:
        import grp
        import pwd
        return pwd.getpwuid(st.st_uid).pw_name, grp.getgrgid(st.st_gid).gr_name
    except (ImportError, KeyError):
        return str(st.st_uid), str(st.st_gid)


def usuario_de_odoo(c):
    """Con qué usuario corre Odoo: el de la config o el dueño del repo."""
    declarado = (c.get("odoo") or {}).get("corre_como") or ""
    if declarado:
        return declarado
    return duenio_de(c["repo"])[0]


def como(usuario, args):
    """El comando, corriendo como ese usuario si no somos ya él."""
    if not usuario or usuario == getpass.getuser():
        return list(args)
    return ["sudo", "-n", "-u", usuario, *args]


def acomodar_permisos(repo, usuario, anotar=None):
    """Devuelve el árbol a su dueño. Se llama DESPUÉS de cada cosa que lo toca.

    Por qué existe (ERR-0678, producción caída 4 minutos el 03/11): este script
    corre como root y el servicio traía UMask=0077, así que el checkout de la
    vuelta atrás reescribió los 47 archivos del merge con dueño root y modo
    600. Odoo corre como otro usuario y dejó de poder LEER SU PROPIO CÓDIGO:
    ni con el código viejo arrancaba, y un manifest ilegible encima sale como
    "not installable" y el módulo desaparece del grafo.

    Un deploy que falla tiene que ser inocuo. Con el dueño correcto lo es,
    porque al dueño el modo 600 no lo molesta."""
    if not usuario:
        return 0
    duenio, grupo = duenio_de(repo)
    cod, sal = correr(["chown", "-R", "%s:%s" % (usuario, grupo or usuario), repo],
                      timeout=300)
    if cod != 0 and anotar:
        anotar("no pude devolver el árbol a %s: %s" % (usuario, sal.strip()[-200:]))
    return cod


def ilegibles_para(repo, usuario):
    """Archivos que ESE usuario no puede leer. Se lo pregunta al sistema
    corriendo el find como él, que es la única respuesta que vale."""
    if not usuario:
        return []
    cod, sal = correr(como(usuario, ["find", repo, "-name", ".git", "-prune",
                                     "-o", "-type", "f", "!", "-readable",
                                     "-print"]), timeout=300)
    return [x for x in (sal or "").splitlines() if x.strip().startswith("/")][:20]


def exigir_arbol_legible(repo, usuario, anotar):
    """Red de seguridad: si Odoo no puede leer algo, se arregla y se vuelve a
    mirar. Si sigue sin poder, es un fallo duro: arrancar así deja el server
    peor que antes."""
    # Primero se devuelve el arbol a su dueño SIEMPRE, no solo si ya se rompio:
    # un archivo de root en 644 hoy se lee, pero el proximo checkout con otro
    # umask lo deja en 600 y ahi es tarde.
    acomodar_permisos(repo, usuario, anotar)
    malos = ilegibles_para(repo, usuario)
    if not malos:
        return
    anotar("%d archivo(s) que %s no puede leer: los devuelvo a su dueño"
           % (len(malos), usuario))
    acomodar_permisos(repo, usuario, anotar)
    malos = ilegibles_para(repo, usuario)
    if malos:
        raise RuntimeError(
            "el árbol quedó con %d archivo(s) que %s NO puede leer y no lo pude "
            "arreglar:\n  %s\nNo sigo: Odoo no podría cargar sus módulos."
            % (len(malos), usuario, "\n  ".join(malos[:6])))


def git(repo, *args, timeout=120):
    # safe.directory por invocacion: el repo puede ser de otro usuario y git lo
    # rechaza por "dubious ownership". No se toca el gitconfig global.
    return correr(["git", "-c", "safe.directory=" + repo, "-C", repo, *args],
                  timeout=timeout)


def git_ok(repo, *args, timeout=120):
    c, s = git(repo, *args, timeout=timeout)
    if c != 0:
        raise RuntimeError("git " + " ".join(args) + " -> " + s.strip()[-400:])
    return s.strip()


# -------------------------------------------------------------------- tablero
def llamar(base, clave, ruta, metodo="GET", cuerpo=None, timeout=60):
    pedido = urllib.request.Request(
        base.rstrip("/") + ruta, method=metodo,
        headers={"X-API-Key": clave, "Content-Type": "application/json"},
        data=json.dumps(cuerpo, ensure_ascii=False).encode("utf-8") if cuerpo else None)
    with urllib.request.urlopen(pedido, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


def contar_avance(c, clave, rid, texto):
    """Le dice al tablero en qué paso va. Best effort y sin reintentos.

    Es informativo: si se pierde un aviso no cambia nada de lo que este script
    hace. Lo que NO puede pasar es que un tablero lento o caído frene un deploy
    en la mitad, así que el timeout es corto y cualquier error se traga."""
    if not rid:
        return
    try:
        llamar(c["base_tablero"], clave, "/api/revisiones/%s/avance" % rid,
               "POST", {"texto": texto[:300]}, timeout=10)
    except Exception:                                      # noqa: BLE001
        pass


PENDIENTES = "/var/lib/sebidev-aplicar/pendientes"


def _guardar_pendiente(rid, cuerpo):
    """Deja el resultado en disco para mandarlo en el proximo ciclo."""
    try:
        os.makedirs(PENDIENTES, exist_ok=True)
        with open(os.path.join(PENDIENTES, "%d.json" % rid), "w",
                  encoding="utf-8") as f:
            json.dump(cuerpo, f, ensure_ascii=False)
        log("   el resultado quedo guardado en %s/%d.json: se reintenta solo"
            % (PENDIENTES, rid))
    except OSError as e:
        log("   !! y tampoco lo pude guardar en disco: %s" % e)


def mandar_pendientes(c, clave):
    """Reintenta los resultados que no se pudieron reportar antes."""
    try:
        sueltos = sorted(os.listdir(PENDIENTES))
    except OSError:
        return
    for nombre in sueltos:
        if not nombre.endswith(".json"):
            continue
        ruta = os.path.join(PENDIENTES, nombre)
        try:
            with open(ruta, encoding="utf-8") as f:
                cuerpo = json.load(f)
            rid = int(nombre[:-5])
        except (OSError, ValueError):
            continue
        try:
            llamar(c["base_tablero"], clave,
                   "/api/revisiones/%d/resultado" % rid, "POST", cuerpo)
            os.unlink(ruta)
            log("reporte atrasado de la revision %d: mandado" % rid)
        except urllib.error.HTTPError as e:
            if e.code == 409:
                # El tablero ya no la espera (alguien la movio a mano): no
                # tiene sentido seguir intentando.
                os.unlink(ruta)
                log("reporte atrasado de la revision %d: ya no aplica (409)" % rid)
        except (urllib.error.URLError, OSError) as e:
            log("reporte atrasado de la revision %d: sigue sin poder (%s)"
                % (rid, e))


def reportar(c, clave, rid, ok, salida):
    """El resultado SE TIENE QUE reportar: si no, la revision queda colgada en
    'aplicando' y nadie sabe si el deploy corrio. Se reintenta unas veces y,
    si aun asi no sale, queda en disco para el proximo ciclo."""
    cuerpo = {"ok": bool(ok), "salida": salida[-MAX_SALIDA:]}
    ultimo = None
    for espera in (0, 5, 15, 30):
        if espera:
            time.sleep(espera)
        try:
            llamar(c["base_tablero"], clave,
                   "/api/revisiones/%d/resultado" % rid, "POST", cuerpo)
            log("   -> reportado al tablero: %s" % ("ok" if ok else "FALLO"))
            return
        except (urllib.error.URLError, urllib.error.HTTPError, OSError) as e:
            ultimo = e
            log("   .. no pude reportar (%s); reintento" % e)
    log("   !! no pude reportar el resultado: %s" % ultimo)
    _guardar_pendiente(rid, cuerpo)


# ------------------------------------------------------------------ el trabajo
def modulos_de(rev):
    """Los módulos vienen del revisor (que pudo corregir lo que dedujo el
    vigía). Se validan acá igual: esto termina en una línea de comando."""
    out = []
    for m in str(rev.get("modulos") or "").split(","):
        m = m.strip()
        if m and re.fullmatch(r"[a-z0-9_]{2,60}", m) and m not in out:
            out.append(m)
    return out


def excluidos_de(rev):
    """Los commits que Ezequiel dejó AFUERA. Vacío = entra la rama entera."""
    out = []
    for h in (rev.get("excluidos") or []):
        h = str(h).strip()
        if h and re.fullmatch(r"[0-9a-f]{7,40}", h) and h not in out:
            out.append(h)
    return out


def modulos_del_arbol(repo, antes, mods, anotar):
    """Con aprobación parcial, el -u es de lo que QUEDÓ distinto de la base.

    Los módulos que dio el revisor son los del push entero. Si una parte se
    deshizo, actualizar un módulo que terminó igual que en main es reinstalar
    al aire; y peor, puede migrar la base de un módulo cuyo código no entró."""
    tocados = set()
    for ruta in git_ok(repo, "diff", "--name-only", antes + "..HEAD").splitlines():
        ruta = ruta.strip()
        if "/" in ruta:
            tocados.add(ruta.split("/", 1)[0])
    quedan = [m for m in mods if m in tocados]
    fuera = [m for m in mods if m not in tocados]
    if fuera:
        anotar("no actualizo %s: lo aprobado no los cambia" % ", ".join(fuera))
    faltan = [m for m in sorted(tocados) if m not in mods]
    if faltan:
        anotar("ojo: el árbol cambia %s y el revisor no los listó" % ", ".join(faltan))
    return quedan


def sanear_reverts(repo, base, iba_a_tocar, anotar):
    """Un revert puede llevarse puesto un cambio que YA ESTABA en la base.

    Pasó en la primera prueba de verdad y no es un caso raro: la rama y main
    habían subido los dos `account_enhancement` de 0.53 a 0.55. El merge dejaba
    0.55 (no cambiaba el archivo), pero revertir el commit de la rama lo bajaba
    a 0.53: deshacía también el bump de main. Un módulo con la versión del
    manifest MÁS BAJA que la instalada no migra y queda en un estado que nadie
    entiende.

    La regla es corta y no tiene excepciones: si el merge no iba a tocar ese
    archivo, deshacer algo tampoco puede tocarlo. Esos archivos se devuelven a
    como están en la base. Un archivo que el merge sí cambiaba se deja como
    quedó: ahí el revert está haciendo justo lo que tiene que hacer (bajar
    hr_enhancement de 1.32 a 1.31 cuando no entra el panel nuevo, por ejemplo).
    """
    ahora = set(git_ok(repo, "diff", "--name-only", base).splitlines())
    intrusos = sorted(x for x in ahora if x and x not in iba_a_tocar)
    if not intrusos:
        return []
    for ruta in intrusos:
        git(repo, "checkout", base, "--", ruta)
    anotar("devuelvo a como están en la base %d archivo(s) que el merge no "
           "cambiaba y el revert sí: %s"
           % (len(intrusos), ", ".join(intrusos[:6]) +
              ("…" if len(intrusos) > 6 else "")))
    return intrusos


def armar_arbol(repo, rev, mensaje, anotar):
    """Deja en HEAD lo aprobado, encima de donde está parado. Devuelve el sha.

    Siempre MERGEA la rama: es lo único que sabe conciliar la deriva de la
    base, y es lo que el tablero le mostró a Ezequiel como "entra sin
    conflictos". Si él aprobó sólo una parte, lo que quedó afuera se DESHACE
    sobre el árbol ya mergeado, del commit más nuevo al más viejo.

    Que un revert choque es la única señal que importa: significa que algo de
    lo aprobado se apoya en lo que no se aprobó. Ahí no se despliega nada.

    Se probó antes con cherry-pick del subconjunto y se descartó contra el repo
    de verdad: chocaba por contexto (un __manifest__.py que main ya había
    cambiado) aunque los commits fueran independientes. El merge no choca."""
    firma = ("-c", "user.name=SebiDev", "-c", "user.email=tickets@sebigus.com.ar")
    antes = git_ok(repo, "rev-parse", "HEAD")
    cod, sal = git(repo, *firma, "merge", "--no-ff", "-m", mensaje, rev["head"])
    if cod != 0:
        choque = git_ok(repo, "diff", "--name-only", "--diff-filter=U")
        git(repo, "merge", "--abort")
        raise RuntimeError(
            "el merge de %s NO sale limpio.%s\n%s"
            % (rev["rama"],
               ("\nArchivos en conflicto:\n  " + choque.replace("\n", "\n  "))
               if choque else "", sal.strip()[-1200:]))

    excluidos = excluidos_de(rev)
    if not excluidos:
        return git_ok(repo, "rev-parse", "HEAD")

    # Lo que el merge SÍ iba a cambiar. Sirve de cerco para los reverts: ver
    # `sanear_reverts`.
    iba_a_tocar = set(git_ok(repo, "diff", "--name-only",
                             antes + "..HEAD").splitlines())
    anotar("aprobación PARCIAL: deshago %d commit(s) que no entran"
           % len(excluidos))
    for h in reversed(excluidos):               # del más nuevo al más viejo
        cod, sal = git(repo, *firma, "revert", "--no-commit", "--no-edit", h)
        if cod != 0:
            choque = git_ok(repo, "diff", "--name-only", "--diff-filter=U")
            git(repo, "revert", "--quit")
            git(repo, "reset", "--hard", antes)
            raise RuntimeError(
                "no puedo dejar afuera el commit %s: algo de lo que SÍ "
                "aprobaste se apoya en él.%s\nO entra también ese commit, o el "
                "autor tiene que rehacer la parte que depende.\n%s"
                % (h[:8],
                   ("\nArchivos que se pisan:\n  " + choque.replace("\n", "\n  "))
                   if choque else "", sal.strip()[-800:]))
        anotar("deshecho %s" % h[:8])

    sanear_reverts(repo, antes, iba_a_tocar, anotar)

    if not git(repo, "diff", "--cached", "--quiet")[0]:
        anotar("lo que quedó afuera ya no estaba en el árbol: no hay nada que "
               "deshacer")
        return git_ok(repo, "rev-parse", "HEAD")
    detalle = []
    for h in excluidos:
        detalle.append("  - %s %s" % (h[:8], git_ok(
            repo, "log", "-1", "--format=%s", h).strip()[:90]))
    cod, sal = git(repo, *firma, "commit", "-m",
                   "Sin lo que no se aprobó (%d commit/s)\n\n%s\n\n%s"
                   % (len(excluidos), "\n".join(detalle), mensaje))
    if cod != 0:
        git(repo, "reset", "--hard", antes)
        raise RuntimeError("no pude cerrar el commit de lo excluido: %s"
                           % sal.strip()[-400:])
    return git_ok(repo, "rev-parse", "HEAD")


def base_remota(repo, base):
    """Donde esta la base EN EL REMOTO, recien fetcheada."""
    git_ok(repo, "fetch", "--prune", "origin", timeout=300)
    return git_ok(repo, "rev-parse", "origin/" + base)


def exigir_base_quieta(repo, base, esperada, momento):
    """Si la base se movio mientras corriamos, no seguimos.

    El 03/11 el ejecutor arranco con origin/main viejo (otra sesion habia
    pusheado 35 segundos antes), mergeo sobre esa base vieja y el deploy
    quedo apoyado en algo que ya no era main. Se chequea dos veces: antes de
    mergear y antes de pushear."""
    ahora = base_remota(repo, base)
    if ahora != esperada:
        raise RuntimeError(
            "%s se movio mientras yo corria (%s -> %s), asi que lo que iba a "
            "desplegar ya no es lo que hay. No toco nada: cuando el vigia "
            "publique el push nuevo, esto se vuelve a revisar sobre la base de "
            "verdad. (%s)" % (base, esperada[:8], ahora[:8], momento))
    return ahora


def exigir_server_al_dia(repo, base, anotar):
    """El working tree del server no puede tener commits que no esten en la
    base: si los tiene, un `reset --hard origin/base` los BORRA. Asi se perdio
    el deploy de otra sesion el 03/11."""
    cod, _ = correr(["git", "-c", "safe.directory=" + repo, "-C", repo,
                     "merge-base", "--is-ancestor", "HEAD", "origin/" + base])
    if cod != 0:
        actual = git_ok(repo, "rev-parse", "HEAD")
        raise RuntimeError(
            "el repo del server esta en %s, que NO esta en origin/%s: si me "
            "paro en la base le borro eso. Alguien desplego algo que no esta "
            "pusheado, o la base se movio. No toco nada."
            % (actual[:8], base))
    anotar("el server esta al dia con origin/%s" % base)


def verificar_rama(repo, rev):
    """La aprobación es de un HASH, no de un nombre de rama. Si la rama se movió
    después de que Ezequiel aprobó, lo que se desplegaría no es lo que se
    revisó: se frena y se pide revisión nueva."""
    ahora = git_ok(repo, "rev-parse", "origin/" + rev["rama"])
    if ahora != rev["head"]:
        raise RuntimeError(
            "la rama %s se movió después de la aprobación: se aprobó %s y ahora "
            "está en %s. No despliego algo que nadie revisó; el vigía va a "
            "publicar el push nuevo como otra revisión."
            % (rev["rama"], rev["head"][:8], ahora[:8]))
    return ahora


def modulos_instalados(o):
    """Los módulos que la BASE del destino cree instalados.

    Se lee con psql y no con el ORM a propósito: esto corre antes de tocar nada
    y no tiene que levantar un registro de Odoo para preguntar.

    `psql_como` existe porque en testing el ejecutor corre como sebigus-sv, que
    tiene rol en postgres, y en producción corre como root, que NO lo tiene
    ('FATAL: role "root" does not exist'). Lo encontré probando el camino de
    producción en seco, antes de que hubiera nada que desplegar."""
    base = ["psql", "-d", o["db"], "-At", "-c",
            "SELECT name FROM ir_module_module WHERE state = 'installed'"]
    como = o.get("psql_como")
    cod, sal = correr((["sudo", "-n", "-u", como] + base) if como else base,
                      timeout=60)
    if cod != 0:
        raise RuntimeError("no pude leer los módulos instalados de %s: %s"
                           % (o["db"], sal.strip()[-300:]))
    return {ln.strip() for ln in sal.splitlines() if ln.strip()}


def depende_de(repo, modulo):
    """Lo que declara el manifest del módulo EN EL ÁRBOL (o None si no está)."""
    ruta = os.path.join(repo, modulo, "__manifest__.py")
    try:
        with open(ruta, encoding="utf-8") as f:
            d = ast.literal_eval(f.read())
    except (OSError, ValueError, SyntaxError):
        return None
    return [str(x) for x in (d.get("depends") or [])]


def revisar_dependencias(repo, o, mods):
    """¿Este árbol deja algún módulo instalado sin sus dependencias?

    Esto existe por lo que paso el 03/11 con la revisión 1: el merge estaba
    limpio, el -u devolvió 0 y Odoo contestó 200, pero `comex` y
    `pedidos_internos` no cargaron, porque en main sus manifests ganaron
    dependencias (`sales_dashboard`, `ventas_por_cartera`) que en esa base no
    están instaladas. El deploy se marcó FALLO y se volvió atrás... pero el -u
    ya había migrado la base, que NO vuelve atrás. O sea: para cuando se
    detecta, el daño ya está hecho.

    Por eso se revisa ANTES del -u, con el árbol ya mergeado: en ese momento
    sólo se movieron archivos y abortar no cuesta nada.

    Se avisa pero NO se frena cuando la dependencia que falta es de un módulo
    que el propio -u va a actualizar: ahí Odoo la instala solo (es lo que hizo
    con `reloj_horas`). Frena cuando el módulo que se quedaría sin dependencia
    NO está en la lista: a ese nadie lo va a arreglar y se apaga en silencio.
    """
    instalados = modulos_instalados(o)
    frenan, avisan = [], []
    for m in sorted(instalados):
        deps = depende_de(repo, m)
        if deps is None:
            if os.path.isdir(os.path.join(repo, m)) or m in mods:
                frenan.append("%s: está instalado y en este árbol no tiene "
                              "manifest utilizable" % m)
            continue          # módulo de otro addons_path (core, OCA): no es asunto nuestro
        for d in deps:
            if d in instalados or d in mods:
                continue
            if depende_de(repo, d) is None:
                continue      # dependencia de fuera de este repo: la resuelve Odoo
            if m in mods:
                avisan.append("%s necesita %s, que no está instalado; el -u de "
                              "%s lo va a instalar solo" % (m, d, m))
            else:
                frenan.append("%s (instalado) necesita %s, que NO está "
                              "instalado, y %s no está en los módulos a "
                              "actualizar: con este árbol, %s no carga"
                              % (m, d, m, m))
    return frenan, avisan


def probar_entrada_a_la_base(o, usuario):
    """¿El usuario de Odoo puede conectarse a la base? Se prueba ANTES.

    Es la comprobación que habría evitado ERR-0678: el -u corría como root y
    Postgres lo rechazaba por autenticación peer, pero para cuando se supo ya
    estaban el merge hecho, el respaldo tomado y el servicio reiniciado. Esto
    cuesta medio segundo y se hace con el árbol todavía sin tocar."""
    if not usuario or not o.get("db"):
        return
    cod, sal = correr(como(usuario, ["psql", "-d", o["db"], "-At", "-c", "select 1"]),
                      timeout=30)
    if cod != 0 or "1" not in (sal or ""):
        raise RuntimeError(
            "%s no puede entrar a la base %s, así que el -u iba a fallar: no "
            "toco nada.\n%s\nSi la autenticación es peer, el -u tiene que "
            "correr con el usuario de Odoo (odoo.corre_como en la config)."
            % (usuario, o["db"], (sal or "").strip()[-400:]))


def actualizar_modulos(o, mods, usuario=""):
    """-u con --stop-after-init y --no-http: es un proceso aparte que migra y
    se va. El que está sirviendo detecta el cambio de registro y recarga.

    Corre COMO EL USUARIO DE ODOO. Como root no entra: la base usa
    autenticación peer (`db_user = odoo19` y sin contraseña en el .conf), así
    que Postgres mira el usuario del sistema. Peor todavía, al no poder
    conectarse Odoo cree que la base no existe e intenta CREARLA. Eso fue lo
    que hizo fallar el primer deploy real a producción (ERR-0678):
      FATAL: Peer authentication failed for user «odoo19»
    """
    if not mods:
        return 0, "sin módulos para actualizar"
    args = como(usuario, [o["python"], o["bin"], "-c", o["conf"], "-d", o["db"],
                          "-u", ",".join(mods), "--stop-after-init", "--no-http",
                          "--log-level=warn"])
    log("   -u %s%s" % (",".join(mods), (" como %s" % usuario) if usuario else ""))
    cod, sal = correr(args, timeout=TIMEOUT_UPDATE,
                      cwd=os.path.dirname(o["bin"]) or None)
    # Trampa conocida de este proyecto: el -u casi no escribe en pantalla
    # cuando sale bien. Salida vacia con codigo 0 es exito, no es "no hizo
    # nada": no hay que interpretarlo como falla.
    return cod, sal or "(el -u no escribió nada: salió bien)"


def reiniciar(o):
    if not o.get("reiniciar"):
        return 0, "este host no declara cómo reiniciar: no se reinicia"
    return correr(["bash", o["reiniciar"]], timeout=TIMEOUT_REINICIO)


def puerto_de(o):
    """El puerto sale del .conf de Odoo, NO de esta config. Mordió en la primera
    prueba: la config decía 8069 (el default de Odoo) y odoo19 en testing está
    en el 8079; en el 8069 hay OTRA instancia, de otra sesión. El chequeo le
    preguntaba al vecino, así que habría dicho "desplegado y contestando" con
    odoo19 caído. Un puerto escrito a mano en dos lugares se desfasa; leerlo de
    donde el servicio lo toma, no."""
    conf = o.get("conf") or ""
    try:
        with open(conf, encoding="utf-8", errors="replace") as f:
            for ln in f:
                m = re.match(r"^\s*(?:http_port|xmlrpc_port)\s*=\s*(\d+)", ln)
                if m:
                    return int(m.group(1))
    except OSError:
        pass
    return int(o.get("puerto") or 8069)


def probar_http(o):
    """Que el proceso vuelva no alcanza: tiene que contestar. Un módulo que
    revienta al cargar deja a systemd reiniciando en loop y el puerto muerto."""
    url = "http://localhost:%s/web/login" % puerto_de(o)
    for _ in range(20):
        cod, sal = correr(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}",
                           url], timeout=20)
        if cod == 0 and sal.strip() in ("200", "303", "302"):
            return True, "HTTP %s en %s" % (sal.strip(), url)
        time.sleep(3)
    return False, "Odoo no contesta en %s (último: %s)" % (url, sal.strip() or "nada")


# Lo que en el log de Odoo significa "arranco pero quedo roto". Un modulo que no
# carga NO tira el servidor: /web/login contesta 200 igual y la pantalla del
# modulo simplemente no esta. Es el peor modo de falla porque parece exito.
SENIAS_DE_ROTO = (
    "Some modules are not loaded",
    "Failed to load registry",
    "Failed to initialize database",
)


def fin_del_log(o):
    """Donde termina el log ahora. Se anota ANTES de reiniciar."""
    try:
        return os.path.getsize(o.get("log") or "")
    except OSError:
        return 0


def revisar_log(o, desde):
    """Lee lo que el log del servicio agrego DESPUES de `desde` (un
    desplazamiento en bytes, no una hora) y busca senias de que arranco roto.

    Esto lo agregue porque me mordio en la propia prueba: el ejecutor reporto
    "DESPLEGADO y contestando" con HTTP 200 mientras comex, hr_enhancement y
    pedidos_internos NO cargaban (sus dependencias nuevas no estaban instaladas
    en esa base). HTTP 200 prueba que el proceso levanto, no que Odoo este sano.

    Por desplazamiento y no por hora porque Odoo loguea en UTC y el sistema
    esta en ART: filtrar con la hora local dejaba pasar tres horas de historia
    vieja y el reporte mezclaba arranques anteriores. El desplazamiento no
    depende de que los dos relojes sean el mismo.

    Devuelve (sano, detalle). Si no hay log declarado no se inventa nada: se
    dice que no se pudo mirar, y eso queda escrito en el resultado.
    """
    ruta = o.get("log") or ""
    if not ruta:
        return True, "no hay log declarado: no pude verificar la carga de modulos"
    try:
        with open(ruta, encoding="utf-8", errors="replace") as f:
            # Si el log rotó mientras reiniciabamos, el archivo arranca de
            # cero y el desplazamiento viejo ya no significa nada: se lee todo.
            if os.path.getsize(ruta) >= desde:
                f.seek(desde)
            lineas = [ln.rstrip() for ln in f]
    except OSError as e:
        return True, "no pude leer %s (%s): no verifique la carga de modulos" % (ruta, e)
    malas = [ln for ln in lineas if any(x in ln for x in SENIAS_DE_ROTO)]
    if malas:
        # Los WARNING de "some depends are not loaded" dicen QUE falta: son la
        # explicacion de la linea de ERROR, asi que se suman al reporte.
        porque = [ln for ln in lineas if "depends are not loaded" in ln]
        return False, ("Odoo arranco pero quedo ROTO: hay modulos que no "
                       "cargaron.\n  " + "\n  ".join((malas + porque)[:12]))
    return True, "el log no muestra modulos sin cargar"


def git_push(c, *args, timeout=300):
    """El push, y sólo el push, con la llave de escritura.

    El repo sigue configurado con la llave de SÓLO LECTURA para todo lo demás
    (lo que usa el vigía para traer ramas). La de escritura se nombra acá, en el
    único comando que la necesita: si algún día hay que revocarla, lo que se
    rompe es exactamente esto y nada más."""
    repo = c["repo"]
    llave = c.get("llave_push")
    pre = []
    if llave:
        pre = ["-c", "core.sshCommand=ssh -i %s -o IdentitiesOnly=yes" % llave]
    return git(repo, *(pre + ["push"] + list(args)), timeout=timeout)


def volver_atras(repo, rama_previa, vuelta, usuario="", anotar=None):
    """Deja el ÁRBOL como estaba. La base no: eso no lo deshace nadie solo.

    El `clean -fdX` no es decorativo: cuando el merge trae un módulo nuevo y
    después se vuelve atrás, git borra los archivos que seguía pero deja el
    __pycache__, o sea un directorio de módulo sin manifest. Pasó el 03/11 con
    `reloj_horas` y Odoo loguea "Some modules are not loaded" en CADA arranque
    siguiente — que es justo la señal con la que este script decide que un
    deploy quedó roto. Un resto así envenena todos los deploys que vengan.
    -X y no -x: borra sólo lo ignorado (los __pycache__), nunca un archivo
    sin seguimiento que alguien haya dejado a mano."""
    git(repo, "checkout", "--force", rama_previa)
    git(repo, "reset", "--hard", vuelta)
    git(repo, "clean", "-fdX")
    # Y el árbol vuelve a ser de su dueño. Sin esto, la vuelta atrás deja el
    # código escrito por root y Odoo no lo puede leer: fue lo que tiró
    # producción el 03/11 (ERR-0678). Volver atrás tiene que dejar las cosas
    # como estaban, también los permisos.
    acomodar_permisos(repo, usuario, anotar)


TIMEOUT_RESPALDO = 3600


RESPALDOS_A_GUARDAR = 8


def podar_respaldos(destino, anotar):
    """Se queda con los ultimos respaldos previos a deploy y borra el resto.

    El nocturno retiene 7 dias; estos no retenian nada y se acumulaban: medio
    giga cada uno, uno por deploy. Hoy sobra disco, pero un directorio que
    solo crece termina siempre igual."""
    try:
        viejos = sorted(
            (os.path.join(destino, n) for n in os.listdir(destino)
             if n.startswith("antes-de-revision-") and n.endswith(".dump")),
            key=os.path.getmtime, reverse=True)
    except OSError:
        return
    for ruta in viejos[RESPALDOS_A_GUARDAR:]:
        try:
            os.unlink(ruta)
            anotar("respaldo viejo borrado: %s" % os.path.basename(ruta))
        except OSError as e:
            anotar("no pude borrar %s: %s" % (os.path.basename(ruta), e))


def respaldar_base(o, rid, anotar):
    """Dump de la base ANTES del -u. Obligatorio en producción.

    Lo que vuelve atrás solo es el código; el -u migra la base y eso no se
    deshace. En testing se puede vivir con eso; en producción no. El dump se
    hace con pg_dump -Fc (formato comprimido, restaurable con pg_restore) y se
    reporta dónde quedó: si el deploy sale mal, la vuelta atrás de los DATOS es
    una decisión de una persona, con este archivo en la mano."""
    destino = o.get("respaldos") or "/mnt/datos/respaldos"
    os.makedirs(destino, exist_ok=True)
    ruta = os.path.join(destino, "antes-de-revision-%s-%s.dump"
                        % (rid, time.strftime("%Y%m%dT%H%M%S")))
    log("   respaldando %s -> %s" % (o["db"], ruta))
    # 600 EXPLÍCITO y no lo que diga el umask. Antes el servicio corría con
    # UMask=0077 y el dump salía privado de casualidad; al bajar el umask a
    # 0022 (por ERR-0678, para que Odoo pueda leer su código) un dump entero
    # de producción —clientes, CUITs, comprobantes— habría quedado legible
    # para cualquier usuario del server. Lo que protege un archivo es su modo,
    # no el umask que había puesto.
    with open(os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600),
              "wb") as f:
        p = subprocess.run(["sudo", "-n", "-u", "postgres", "pg_dump", "-Fc", o["db"]],
                           stdout=f, stderr=subprocess.PIPE, timeout=TIMEOUT_RESPALDO)
    if p.returncode != 0:
        try:
            os.unlink(ruta)
        except OSError:
            pass
        raise RuntimeError("no pude respaldar %s antes de migrar, así que no sigo: "
                           "%s" % (o["db"], (p.stderr or b"").decode("utf-8", "replace")[-400:]))
    os.chmod(ruta, 0o600)
    podar_respaldos(destino, anotar)
    mb = os.path.getsize(ruta) / (1024.0 * 1024.0)
    anotar("respaldo previo: %s (%.0f MB, sólo root)" % (ruta, mb))
    # Cómo se restaura, escrito acá y no en un README: el directorio es 700 de
    # root y postgres no puede abrir el archivo, así que hay que pasárselo por
    # la entrada. A las tres de la mañana eso no se deduce.
    anotar("para restaurarlo: cat %s | sudo -u postgres pg_restore -d %s "
           "--clean --if-exists --no-owner --no-acl" % (ruta, o["db"]))
    return ruta


def desplegar_y_verificar(o, mods, anotar, usuario=""):
    """-u + reinicio + las tres pruebas. Devuelve (ok, detalle).

    Es el mismo cuerpo para testing y para producción a propósito: si cada
    destino tuviera su copia, en dos semanas una de las dos no verifica algo."""
    cod, sal = actualizar_modulos(o, mods, usuario)
    anotar("update: código %d" % cod)
    if cod != 0:
        return False, ("el -u falló.\n" + sal.strip()[-2500:])
    anotar(sal.strip()[-1200:] or "(sin salida)")

    # Se anota dónde termina el log ANTES de reiniciar: lo que importa es lo
    # que diga del arranque nuevo, no lo que arrastraba de antes.
    desde = fin_del_log(o)
    cod, sal = reiniciar(o)
    anotar("reinicio: código %d\n%s" % (cod, sal.strip()[-800:]))
    vivo, detalle = probar_http(o)
    anotar(detalle)
    if not vivo:
        return False, detalle
    # El 200 no alcanza: un módulo que no carga deja el server en pie.
    sano, dlog = revisar_log(o, desde)
    anotar(dlog)
    return sano, (detalle if sano else dlog)


def aplicar_en_produccion(c, rev, mods, seco, anotar, bit,
                          vuelta=None, rama_previa=None):
    """PRODUCCIÓN: mergea a main, lo deja EN GITHUB, migra y reinicia.

    El orden no es casual y cada paso está donde está por una razón:

    1. main al día y merge LOCAL. Si choca, no se pushea nada.
    2. El chequeo de dependencias, que es el último momento en que abortar sale
       gratis.
    3. `push --dry-run`: comprueba la credencial ANTES de tocar la base. Sin
       esto, el primer aviso de que la llave es de sólo lectura llegaría
       después de haber migrado producción.
    4. Respaldo de la base. Lo que sigue no se deshace solo.
    5. -u, reinicio y las tres pruebas.
    6. Recién ahí el push de verdad. Si el deploy sale mal, main queda limpio:
       no hay que revertir nada en el repo, porque nunca se subió.

    Si el push falla DESPUÉS de un deploy sano, se vuelve el código y se
    reinicia: prefiero producción como estaba y un informe feo, antes que
    producción corriendo algo que no está en main."""
    repo, o = c["repo"], c["odoo"]
    usuario = usuario_de_odoo(c)
    rama_base = rev.get("base") or "main"

    # La base, recién traída. Y el server no puede tener nada que la base no
    # tenga: si lo tiene, pararme en la base se lo borra (03/11).
    base_esperada = base_remota(repo, rama_base)
    exigir_server_al_dia(repo, rama_base, anotar)

    cod, sal = git(repo, "checkout", "--force", rama_base)
    if cod != 0:
        raise RuntimeError("no pude pararme en %s: %s" % (rama_base, sal.strip()[-400:]))
    git(repo, "reset", "--hard", "origin/" + rama_base)
    git(repo, "clean", "-fdX")
    antes = git_ok(repo, "rev-parse", "HEAD")
    anotar("%s al día en %s" % (rama_base, antes[:8]))
    if vuelta is None:
        vuelta, rama_previa = antes, rama_base

    def deshacer():
        """Vuelve al HEAD QUE EL SERVER TENÍA, no a la base: volver a la base
        fue lo que el 03/11 dejó producción un commit atrás."""
        volver_atras(repo, rama_previa, vuelta, usuario, anotar)
        if vuelta != antes:
            anotar("volví al %s que el server tenía al empezar, no a %s"
                   % (vuelta[:8], antes[:8]))

    if seco:
        anotar("SECO: acá mergearía %s, -u %s, reinicio y push a %s"
               % (rev["head"][:8], ",".join(mods) or "-", rama_base))
        return True, "\n".join(bit)

    excluidos = excluidos_de(rev)
    mensaje = ("Merge de %s%s: %s\n\nRevisión %s del tablero, aprobada%s por %s.\n"
               "Revisó: %s · veredicto: %s"
               % (rev["rama"], " (parcial)" if excluidos else "",
                  rev.get("titulo") or "(sin título)", rev["id"],
                  " EN PARTE" if excluidos else "",
                  rev.get("decidido_por") or "?", rev.get("revisado_por") or "?",
                  rev.get("veredicto") or "?"))
    exigir_base_quieta(repo, rama_base, base_esperada, "antes de mergear")
    try:
        merge_sha = armar_arbol(repo, rev, mensaje, anotar)
    except RuntimeError as e:
        deshacer()
        raise RuntimeError("%s\nNo toqué producción ni subí nada." % e)
    anotar("árbol armado: %s (desde %s)" % (merge_sha[:8], antes[:8]))
    exigir_arbol_legible(repo, usuario, anotar)
    if excluidos:
        mods = modulos_del_arbol(repo, antes, mods, anotar)
        anotar("módulos a actualizar (parcial): %s" % (", ".join(mods) or "ninguno"))

    frenan, avisan = revisar_dependencias(repo, o, mods)
    for a in avisan:
        anotar("aviso: " + a)
    if frenan:
        deshacer()
        raise RuntimeError(
            "con este árbol quedarían módulos instalados sin sus dependencias "
            "en %s, así que NO toqué producción ni subí nada:\n  - %s"
            % (o["db"], "\n  - ".join(frenan)))

    cod, sal = git_push(c, "--dry-run", "origin", "HEAD:refs/heads/" + rama_base,
                        timeout=180)
    if cod != 0:
        deshacer()
        raise RuntimeError(
            "no puedo subir el merge a %s, así que no despliego nada (producción "
            "quedó intacta). Un merge local sin push dejaría main atrasado "
            "respecto de lo que corre, que es justo lo que no queremos.\n%s"
            % (rama_base, sal.strip()[-600:]))
    anotar("la credencial puede subir a %s (probado en seco)" % rama_base)

    if c.get("respaldo_previo", True):
        respaldar_base(o, rev["id"], anotar)

    ok, detalle = desplegar_y_verificar(o, mods, anotar, usuario)
    if not ok:
        deshacer()
        desde2 = fin_del_log(o)
        reiniciar(o)
        vivo2, d2 = probar_http(o)
        sano2, dlog2 = revisar_log(o, desde2)
        raise RuntimeError(
            "el deploy en PRODUCCIÓN no quedó sano: %s\nVolví el código a %s y "
            "NO subí el merge, así que main sigue limpio.\nDespués de volver: "
            "%s · %s\nOJO: el -u ya corrió, la base quedó migrada y eso no se "
            "deshace solo — está el respaldo previo.%s"
            % (detalle, antes[:8], d2, dlog2,
               "" if (vivo2 and sano2) else
               "\nY LA VUELTA ATRÁS TAMPOCO QUEDÓ LIMPIA: mirá esto YA."))

    try:
        exigir_base_quieta(repo, rama_base, base_esperada, "antes de subir")
    except RuntimeError as e:
        deshacer()
        reiniciar(o)
        raise RuntimeError(
            "%s\nEl deploy había quedado sano, pero no subo un merge apoyado en "
            "una base vieja: volví el código y reinicié. La base de datos quedó "
            "migrada (hay respaldo previo)." % e)
    cod, sal = git_push(c, "origin", "HEAD:refs/heads/" + rama_base, timeout=300)
    if cod != 0:
        deshacer()
        reiniciar(o)
        raise RuntimeError(
            "el deploy salió bien pero el push a %s falló, así que volví el "
            "código: prefiero producción como estaba antes que corriendo algo "
            "que no está en main. La base quedó migrada (hay respaldo previo).\n%s"
            % (rama_base, sal.strip()[-600:]))
    anotar("subido a %s: %s" % (rama_base, merge_sha[:8]))
    anotar("DESPLEGADO en PRODUCCIÓN (%s): contesta, sin módulos sin cargar, y el "
           "merge está en %s" % (c["host"], rama_base))
    return True, "\n".join(bit)


COPIA_PRUEBA = "/tmp/sebidev-prueba-seleccion"


def copia_de_trabajo(repo):
    """Una copia entera del repo, de usar y tirar.

    `cp -a` y no `git clone`: el repo de producción tiene archivos de root (los
    deja el propio ejecutor al correr `git fetch` como root) y el clone local
    se cae leyéndolos. La copia se pasa a root y queda aislada: probar NO puede
    tocar el repo que sirve a Odoo, ni dejarlo a medio mergear si algo falla.
    """
    correr(["rm", "-rf", COPIA_PRUEBA], timeout=120)
    cod, sal = correr(["cp", "-a", repo, COPIA_PRUEBA], timeout=300)
    if cod != 0:
        raise RuntimeError("no pude copiar el repo para probar: " + sal[-300:])
    correr(["chown", "-R", "root:root", COPIA_PRUEBA], timeout=300)
    # Que no pueda subir nada ni por accidente.
    git(COPIA_PRUEBA, "remote", "set-url", "--push", "origin", "no-se-pushea")
    return COPIA_PRUEBA


def quien_toca(repo, rutas, candidatos, salvo):
    """De `candidatos`, cuáles tocan alguno de esos archivos."""
    out = []
    for h in candidatos:
        if h == salvo:
            continue
        tocados = set(git_ok(repo, "show", "--name-only", "--pretty=format:",
                             h).split())
        if tocados & set(rutas):
            out.append(h)
    return out


def analizar_seleccion(c, clave, tarea):
    """Contesta dos preguntas con git, no con suposiciones:

    1. commit por commit: ¿se puede dejar ESTE afuera, solo? (independencia)
    2. si vino una selección: ¿sale limpio dejar afuera EXACTAMENTE esos?

    La 2 no se deduce de la 1: sacar dos juntos puede salir donde cada uno
    solo choca, y al revés. Por eso se prueban las dos cosas.

    Todo pasa en una copia; el repo de verdad no se toca."""
    rid = tarea["id"]
    base_ref = "origin/" + (tarea.get("base") or "main")
    firma = ("-c", "user.name=SebiDev", "-c", "user.email=tickets@sebigus.com.ar")
    aplicables = [h for h in (tarea.get("commits") or []) if h]
    seleccion = [h for h in (tarea.get("seleccion") or []) if h]
    log("   prueba de la revisión %s: %d commit(s)%s"
        % (rid, len(aplicables),
           ", y una selección de %d" % len(seleccion) if seleccion else ""))

    repo = copia_de_trabajo(c["repo"])
    try:
        git(repo, "checkout", "--force", "--detach", base_ref)
        git(repo, "reset", "--hard", base_ref)
        base_sha = git_ok(repo, "rev-parse", "HEAD")
        cod, sal = git(repo, *firma, "merge", "--no-ff", "-m", "prueba",
                       tarea["head"])
        if cod != 0:
            choque = git_ok(repo, "diff", "--name-only", "--diff-filter=U")
            git(repo, "merge", "--abort")
            return {"error": True, "ok": False, "por_commit": [],
                    "salida": "La rama no mergea contra %s, así que no hay nada "
                              "que probar.\nArchivos en conflicto:\n  %s"
                              % (base_ref, choque.replace("\n", "\n  "))}
        mergeado = git_ok(repo, "rev-parse", "HEAD")
        iba_a_tocar = set(git_ok(repo, "diff", "--name-only",
                                 base_sha + "..HEAD").splitlines())

        # --- 1. cada uno solo
        por_commit = []
        for h in aplicables:
            git(repo, "reset", "--hard", mergeado)
            cod, sal = git(repo, *firma, "revert", "--no-commit", "--no-edit", h)
            if cod == 0:
                por_commit.append({"hash": h, "solo_sale": True,
                                   "pisa": [], "pisado_por": []})
            else:
                choca = [x for x in git_ok(
                    repo, "diff", "--name-only", "--diff-filter=U").splitlines() if x]
                por_commit.append({
                    "hash": h, "solo_sale": False, "pisa": choca,
                    "pisado_por": quien_toca(repo, choca, aplicables, h)})
            git(repo, "revert", "--quit")
        git(repo, "reset", "--hard", mergeado)

        sueltos = [x["hash"][:8] for x in por_commit if not x["solo_sale"]]
        lineas = ["Probado contra %s con el código de verdad, en una copia."
                  % base_ref,
                  "Se pueden dejar afuera solos: %d de %d commit(s)."
                  % (len(aplicables) - len(sueltos), len(aplicables))]
        if sueltos:
            lineas.append("No salen solos: " + ", ".join(sueltos))

        # --- 2. la selección pedida
        ok = None
        if seleccion:
            afuera = [h for h in aplicables if h not in seleccion]
            lineas.append("")
            lineas.append("Selección pedida: entran %d, quedan afuera %d."
                          % (len(seleccion), len(afuera)))
            freno = None
            for h in reversed(afuera):
                cod, sal = git(repo, *firma, "revert", "--no-commit", "--no-edit", h)
                if cod != 0:
                    choca = git_ok(repo, "diff", "--name-only",
                                   "--diff-filter=U").replace("\n", ", ")
                    git(repo, "revert", "--quit")
                    freno = (h, choca)
                    break
            if freno:
                ok = False
                lineas.append("NO se puede: al dejar afuera %s choca con algo "
                              "que sí entra (%s)." % (freno[0][:8], freno[1]))
                lineas.append("O entra también ese commit, o el autor tiene que "
                              "rehacer la parte que depende.")
            else:
                ok = True
                ahora = set(git_ok(repo, "diff", "--name-only", base_sha).splitlines())
                intrusos = sorted(x for x in ahora if x and x not in iba_a_tocar)
                lineas.append("Sale limpio: el merge entra y lo que dejás afuera "
                              "se deshace sin tocar lo demás.")
                if intrusos:
                    lineas.append("Al deshacer se volvían atrás %d archivo(s) que "
                                  "el merge no cambiaba (%s): el host los devuelve "
                                  "solo a como están en %s."
                                  % (len(intrusos), ", ".join(intrusos[:5]),
                                     tarea.get("base") or "main"))
                mods = sorted({x.split("/", 1)[0] for x in
                               git_ok(repo, "diff", "--name-only",
                                      base_sha).splitlines() if "/" in x})
                lineas.append("Módulos que cambia el árbol final: %s"
                              % (", ".join(mods) or "ninguno"))
        return {"error": False, "ok": ok, "por_commit": por_commit,
                "salida": "\n".join(lineas)}
    finally:
        correr(["rm", "-rf", COPIA_PRUEBA], timeout=120)


def correr_pruebas(c, clave):
    """Las pruebas pendientes del tablero. No tocan nada: sólo contestan."""
    try:
        d = llamar(c["base_tablero"], clave,
                   "/api/revisiones/pruebas?destinos=" + ",".join(c["destinos"]))
    except (RuntimeError, OSError, ValueError) as e:
        log("no pude pedir las pruebas pendientes: %s" % e)
        return
    for tarea in (d.get("pruebas") or []):
        try:
            if not any(fnmatch.fnmatch(tarea["rama"], p) for p in c["ramas"]):
                r = {"error": True, "ok": None, "por_commit": [],
                     "salida": "la rama %s no es de este host" % tarea["rama"]}
            else:
                git_ok(c["repo"], "fetch", "--prune", "origin", timeout=300)
                r = analizar_seleccion(c, clave, tarea)
        except (RuntimeError, OSError, ValueError) as e:
            r = {"error": True, "ok": None, "por_commit": [],
                 "salida": "no pude probarlo: %s" % e}
        try:
            llamar(c["base_tablero"], clave,
                   "/api/revisiones/%s/prueba" % tarea["id"], "POST", r)
            log("   prueba de la revisión %s reportada (%s)"
                % (tarea["id"], "error" if r.get("error") else
                   "ok" if r.get("ok") else "con freno" if r.get("ok") is False
                   else "análisis"))
        except (RuntimeError, OSError, ValueError) as e:
            log("no pude reportar la prueba %s: %s" % (tarea["id"], e))


def aplicar(c, clave, rev, seco):
    """Devuelve (ok, bitacora). Nunca levanta: todo camino termina reportado."""
    repo, o = c["repo"], c["odoo"]
    usuario = usuario_de_odoo(c)
    bit = []

    def anotar(t):
        bit.append(t)
        log("   " + t)
        # Cada anotación ES un hito del deploy: la misma línea que termina en
        # la bitácora se ve en vivo en la ficha mientras pasa.
        if not seco:
            contar_avance(c, clave, rev.get("id"), t)

    anotar("revisión %s · rama %s · head %s · destino %s"
           % (rev["id"], rev["rama"], rev["head"][:8], rev["destino"]))

    try:
        # --- candados antes de tocar nada -------------------------------
        if rev["destino"] not in c["destinos"]:
            raise RuntimeError("este host sirve %s, no '%s'"
                               % (c["destinos"] or "nada", rev["destino"]))
        if not any(fnmatch.fnmatch(rev["rama"], p) for p in c["ramas"]):
            raise RuntimeError("la rama %s no está en la lista blanca de este "
                               "host (%s)" % (rev["rama"], c["ramas"] or "vacía"))
        sucio = git_ok(repo, "status", "--porcelain")
        if sucio:
            raise RuntimeError("el repo del server tiene cambios sin commitear "
                               "(%d archivo/s): no los piso.\n%s"
                               % (len(sucio.splitlines()), sucio[:600]))

        git_ok(repo, "fetch", "--prune", "origin", timeout=300)
        verificar_rama(repo, rev)
        anotar("la rama sigue en el hash aprobado")

        vuelta = git_ok(repo, "rev-parse", "HEAD")
        rama_previa = git_ok(repo, "rev-parse", "--abbrev-ref", "HEAD")
        anotar("para volver atrás: %s (%s)" % (vuelta[:8], rama_previa))

        mods = modulos_de(rev)
        anotar("módulos a actualizar: %s" % (", ".join(mods) or "ninguno"))
        anotar("Odoo corre como %s: con ese usuario va el -u y a ese usuario "
               "tiene que pertenecer el árbol" % (usuario or "(no sé)"))
        probar_entrada_a_la_base(o, usuario)
        anotar("%s entra a la base %s" % (usuario, o.get("db") or "?"))
        # Y el árbol tiene que estar legible ya, antes de tocarlo: si viene
        # sucio de un deploy anterior, mejor saberlo ahora.
        exigir_arbol_legible(repo, usuario, anotar)

        if rev["destino"] == "produccion":
            # El merge a main necesita escribir en el repo. Hoy no se puede y no
            # se simula: un merge local sin push deja main atrasado respecto de
            # lo que corre, que es la trampa que ya nos morfó una vez.
            if not c.get("permite_push"):
                raise RuntimeError(
                    "para producción hay que mergear a main y la llave de este "
                    "host es de SÓLO LECTURA (GitHub: 'the key you are "
                    "authenticating with has been marked as read only'). No "
                    "hago un merge local sin push porque dejaría main atrasado "
                    "respecto de lo que corre en producción. Hace falta una "
                    "credencial de escritura y que se habilite 'permite_push'.")
            return aplicar_en_produccion(c, rev, mods, seco, anotar, bit,
                                         vuelta, rama_previa)

        # --- testing: se despliega la RAMA, no se mergea -----------------
        if seco:
            anotar("SECO: acá haría checkout de %s, -u %s y reinicio"
                   % (rev["head"][:8], ",".join(mods) or "-"))
            return True, "\n".join(bit)

        # Se prueba EL MERGE, no la rama pelada. Lo mordimos en la primera
        # prueba: al desplegar hr_tito sola desaparecieron reloj_horas y
        # sales_dashboard (estan en main y no en la rama, que salio de un main
        # viejo), asi que tres modulos no cargaron y saltó un ERR. La rama sola
        # no es lo que el merge produciria: la pregunta "es sano para mergear?"
        # se contesta mergeando. El merge es LOCAL y nunca se pushea: es un
        # commit de prueba en detached HEAD que se tira al volver atras.
        base_ref = "origin/" + (rev.get("base") or "main")
        cod, sal = git(repo, "checkout", "--detach", base_ref)
        if cod != 0:
            raise RuntimeError("no pude poner el repo en %s: %s"
                               % (base_ref, sal.strip()[-400:]))
        anotar("repo en %s (%s)" % (base_ref, git_ok(repo, "rev-parse",
                                                     "--short", "HEAD")))
        excluidos = excluidos_de(rev)
        base_sha = git_ok(repo, "rev-parse", "HEAD")
        try:
            armado = armar_arbol(repo, rev, "prueba de " + rev["rama"] +
                                 " (revisión %s del tablero)" % rev["id"], anotar)
        except RuntimeError as e:
            volver_atras(repo, rama_previa, vuelta, usuario, anotar)
            raise RuntimeError("%s\nNo despliego nada: el repo quedó como estaba."
                               % e)
        anotar("árbol armado: %s sobre %s" % (armado[:8], base_ref))
        exigir_arbol_legible(repo, usuario, anotar)
        if excluidos:
            mods = modulos_del_arbol(repo, base_sha, mods, anotar)
            anotar("módulos a actualizar (parcial): %s" % (", ".join(mods) or "ninguno"))

        # Último momento en que abortar sale GRATIS: hasta acá sólo se movieron
        # archivos. Después del -u la base ya está migrada y la vuelta atrás del
        # código no la deshace.
        frenan, avisan = revisar_dependencias(repo, o, mods)
        for a in avisan:
            anotar("aviso: " + a)
        if frenan:
            volver_atras(repo, rama_previa, vuelta, usuario, anotar)
            raise RuntimeError(
                "con este árbol quedarían módulos instalados sin sus "
                "dependencias, así que NO toqué la base (el repo quedó como "
                "estaba):\n  - " + "\n  - ".join(frenan) +
                "\nHay que instalar lo que falta en %s antes de mergear esto "
                "(ver ERR-0658)." % o["db"])

        vivo, detalle = desplegar_y_verificar(o, mods, anotar, usuario)
        if not vivo:
            volver_atras(repo, rama_previa, vuelta, usuario, anotar)
            # La vuelta atrás se verifica IGUAL de fuerte que el deploy. Antes
            # sólo se preguntaba "¿contesta?", y así se reportó como sana una
            # vuelta que había dejado el server logueando un módulo sin cargar.
            desde2 = fin_del_log(o)
            reiniciar(o)
            vivo2, d2 = probar_http(o)
            sano2, dlog2 = revisar_log(o, desde2)
            raise RuntimeError(
                "volví el código a %s porque el deploy no quedó sano: %s\n"
                "Después de volver: %s · %s\n"
                "OJO: lo que vuelve atrás es el CÓDIGO. El -u ya corrió, así que "
                "la base de %s quedó con los módulos migrados y eso no se "
                "deshace solo.%s"
                % (vuelta[:8], detalle, d2, dlog2, o["db"],
                   "" if (vivo2 and sano2) else
                   "\nY LA VUELTA ATRÁS TAMPOCO QUEDÓ LIMPIA: mirá esto a mano."))

        anotar("DESPLEGADO en %s: contesta y sin modulos sin cargar"
               % c["host"])
        return True, "\n".join(bit)

    except (RuntimeError, OSError, ValueError) as e:
        bit.append("FALLÓ: %s" % e)
        log("   !! %s" % e)
        return False, "\n".join(bit)


# ------------------------------------------------------------------------ main
def main():
    # 022 y no lo que herede del servicio. Con UMask=0077 (que es lo que traía
    # la unidad) todo lo que escribe git queda en 600 y, como esto corre como
    # root, Odoo no puede leer su propio código: ERR-0678, producción caída.
    os.umask(0o022)
    seco = "--seco" in sys.argv
    solo = None
    if "--id" in sys.argv:
        try:
            solo = int(sys.argv[sys.argv.index("--id") + 1])
        except (IndexError, ValueError):
            raise SystemExit("--id necesita un número")

    clave = os.environ.get("APLICAR_CLAVE", "")
    if not clave:
        raise SystemExit("falta APLICAR_CLAVE en el entorno")
    c = cargar_conf()

    if not c["destinos"]:
        log("este host no declara destinos: no aplica nada (a prueba de fallas)")
        return 0

    # Lo primero de todo: los resultados que quedaron sin reportar. Una
    # revision colgada en 'aplicando' bloquea la rama y no deja ver que paso.
    if not seco:
        mandar_pendientes(c, clave)

    # Despues las PRUEBAS: no tocan nada (corren en una copia) y son lo que
    # Ezequiel esta esperando para poder decidir. Al final, lo aprobado.
    if not seco:
        correr_pruebas(c, clave)

    # El candado se toma ANTES de mirar que hay aprobado: si hay otro deploy
    # corriendo, este ciclo no toma nada del tablero y vuelve en cinco minutos.
    if not seco:
        candado = Candado()
        if candado.__enter__() is None:
            log("hay otro deploy corriendo (%s tomado): lo dejo para el proximo "
                "ciclo" % CANDADO)
            return 0
    else:
        candado = None
    try:
        return _aplicar_lo_aprobado(c, clave, seco, solo)
    finally:
        if candado is not None:
            candado.__exit__()


def _aplicar_lo_aprobado(c, clave, seco, solo):

    try:
        r = llamar(c["base_tablero"], clave, "/api/revisiones?estado=aprobada")
    except (urllib.error.URLError, urllib.error.HTTPError, OSError) as e:
        log("no pude consultar el tablero: %s" % e)
        return 1

    pendientes = [x for x in r.get("revisiones", [])
                  if x.get("destino") in c["destinos"]
                  and (solo is None or x.get("id") == solo)]
    if not pendientes:
        log("nada aprobado para %s" % ", ".join(c["destinos"]))
        return 0

    hechas = 0
    for x in pendientes:
        rid = x["id"]
        log("== revisión %s (%s)" % (rid, x.get("rama")))
        if seco:
            # En seco NO se toma: tomar cambia el estado en el tablero y esto
            # tiene que poder correrse sin dejar rastro.
            ok, bit = aplicar(c, clave, dict(x), True)
            continue
        try:
            tomada = llamar(c["base_tablero"], clave,
                            "/api/revisiones/%d/tomar" % rid, "POST",
                            {"host": c["host"]})
        except urllib.error.HTTPError as e:
            log("   la salteo: %s" % (e.read().decode("utf-8", "replace")[:300]))
            continue
        except (urllib.error.URLError, OSError) as e:
            log("   no pude tomarla: %s" % e)
            continue

        ok, bit = aplicar(c, clave, tomada, False)
        reportar(c, clave, rid, ok, bit)
        hechas += 1

    log("revisiones aplicadas: %d" % hechas)
    return 0


if __name__ == "__main__":
    sys.exit(main())
