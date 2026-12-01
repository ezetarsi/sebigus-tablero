#!/usr/bin/env python3
# Centinela del log de Odoo (DEV-0214, endurecido tras la revisión adversaria):
# corre por cron cada minuto, lee lo NUEVO del log y opera el tablero SebiDev:
#   - firma nueva                       -> ticket ERR raíz del agente 'centinela'
#   - firma repetida con ticket abierto -> evento "se repitió" en ese ticket
#   - firma cuyo ticket ya se cerró     -> ticket NUEVO (regresión)
#
# Garantías que dejó la revisión (wf revision-centinela):
#   - Solo se consumen LÍNEAS COMPLETAS; un bloque ERROR abierto al final del
#     texto se retiene en el estado y se procesa cuando se cierra (o tras 2
#     corridas de espera si el log queda mudo).
#   - NADA se pierde si la API está caída o hay tormenta: los incidentes van a
#     una cola persistente en el estado y se reintentan en la corrida siguiente.
#   - El estado se persiste después de CADA ticket creado (un crash no duplica).
#   - Al rotar el log se lee la cola del archivo viejo (LOG.1) antes de seguir.
#   - El filtro de ruido se aplica SOLO a la línea de excepción final, no al
#     bloque entero (los tracebacks encadenados con error real no se tragan).
#   - Dedupe LRU: las firmas vivas no se podan mientras sigan apareciendo.
#
# Uso:  centinela.py [ruta_log] [ruta_estado]   (los args son para las pruebas)
import bisect
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request

DIR = os.path.dirname(os.path.abspath(__file__))
LOG = sys.argv[1] if len(sys.argv) > 1 else "/var/log/odoo/odoo19.log"
ESTADO = sys.argv[2] if len(sys.argv) > 2 else os.path.join(DIR, "centinela-estado.json")
BASE = os.environ.get("CENTINELA_BASE", "http://localhost:8098")
# El nombre del servicio de systemd y la etiqueta del entorno cambian por
# maquina: testing corre odoo19 sobre odoo_test, Produccion v15 corre odoo15
# sobre la base `one`, y Produccion v19 corre odoo19 en Azure. El centinela
# tiene que poder correr en las tres sin tocar el codigo.
SERVICIO = os.environ.get("CENTINELA_SERVICIO", "odoo19")
ENTORNO = os.environ.get("CENTINELA_ENTORNO", "testing")
ES_PRODUCCION = ENTORNO.lower().startswith("prod")
# La alarma de circuito frenado mira el TABLERO (tickets sin tomar hace rato),
# no el log: es una tarea UNICA del sistema, no de cada instancia. Con el
# centinela corriendo en tres maquinas hay que encenderla en UNA sola, asi que
# viene apagada por defecto y se prende con CENTINELA_ALARMA=1.
ALARMA_DORMIDOS = os.environ.get("CENTINELA_ALARMA", "0") == "1"
DB = os.path.join(DIR, "data", "tickets.db")
CANDADO = os.path.join(DIR, ".centinela.lock")

MAX_TICKETS_POR_CORRIDA = 5
MAX_PENDIENTES = 100
MAX_LINEAS_BLOQUE = 800          # tope duro de acumulación
CABEZA, COLA = 150, 30           # recorte para el cuerpo del ticket y la firma
# Tantos descartes seguidos sin emitir nada = la lista de pids esta mal.
UMBRAL_RACHA_APARTE = int(os.environ.get("CENTINELA_UMBRAL_APARTE", "12"))
MAX_FIRMAS_RECORDADAS = 300
MAX_ESPERA_BLOQUE_ABIERTO = 2    # corridas antes de emitir un bloque sin cerrar

# Ruido conocido: se compara SOLO contra la línea de excepción final.
IGNORAR = (
    "Connection reset by peer",
    "Broken pipe",
    "ConnectionAbortedError",
    "Session expired",
    # Escaneos externos con «..» en la ruta (buscan .env y parecidos): todo da
    # 404 y no expone nada. Se descartaron 6 tickets iguales (ERR-0649/0650,
    # 0661/0662, 0672/0673) y quedaban 2 abiertos (Ezequiel 01/12: filtrarlos).
    "Dot segments are not allowed",
)

# Errores del NAVEGADOR que reporta web_error_report y no dicen nada: la
# pantalla se cerró o se cambió mientras una llamada seguía en vuelo (OWL avisa
# «Component is destroyed», el fetch «aborted due to shutdown»). El usuario no
# ve nada roto. Solo se miran bloques de ese logger: un «Component is destroyed»
# en otro lado sigue haciendo ticket (Ezequiel 01/12; ERR-0696, 0718, 0728).
LOGGER_CLIENTE = "odoo.addons.web_error_report"
IGNORAR_CLIENTE = (
    "Component is destroyed",
    "The operation was aborted due to shutdown",
)

# SerializationFailure que Odoo REINTENTÓ: cada intento fallido deja un bloque
# ERROR (odoo.sql_db «bad query» o el traceback) y enseguida, mismo pid, un INFO
# de odoo.service.model «SERIALIZATION_FAILURE, N tries left, try again...». Si
# después sale bien, nadie vio nada (20 tickets descartados así). Se saltea SOLO
# ese caso: si agota los intentos, odoo.http loguea el traceback sin reintento
# atrás y eso SÍ es ticket (ERR-0701: el usuario vio el error); y si es código
# propio que atrapa la excepción sin reintentar, tampoco hay «tries left» y
# también es ticket (ERR-0359: lost update real en stock_erp). Ezequiel 01/12.
SERIALIZACION = "could not serialize access due to concurrent update"
LOGGER_REINTENTO = "odoo.service.model"
RE_REINTENTO = re.compile(r"\btries left, try again in\b")

# Ruido conocido por CONJUNTO: se ignora solo si TODOS los patrones del conjunto
# aparecen en el bloque completo. Para firmas que necesitan contexto: la línea
# final sola sería demasiado amplia y taparía errores reales.
# mail_presence + SerializationFailure (2026-08-24, sugerido por Diagnóstico tras
# ERR-0117/0118/0122/0197/0198/0201/0202): carrera benigna del heartbeat de
# presencia del core, sin reintento fuera de HTTP, va a reaparecer para siempre.
# Cada incidente deja DOS bloques: el UPDATE de odoo.sql_db (dice mail_presence)
# y el traceback de bus.websocket (no lo dice, pero es su único camino a esta
# falla). Un SerializationFailure en cualquier otro lado sigue haciendo ticket.
IGNORAR_CONJUNTOS = (
    ("could not serialize access due to concurrent update", "mail_presence"),
    ("could not serialize access due to concurrent update", "bus/websocket.py"),
)

RE_LINEA = re.compile(
    r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+ (\d+) (\w+) (\S+) (\S+): ?(.*)"
)
RE_EXCEPCION = re.compile(r"^[\w\.]+(Error|Exception|Warning|Interrupt)\b|^[\w\.]+: ")

# Líneas de continuación de PostgreSQL. Vienen DESPUÉS de la línea de error real
# y TAMBIÉN sin sangría, así que el heurístico "sin sangría = es la excepción"
# se quedaba con ellas al recorrer el bloque de atrás para adelante. Peor: DETAIL
# trae los valores de la fila (ids, seriales), distintos en cada ocurrencia, así
# que cada repetición del MISMO error generaba una firma nueva y por lo tanto un
# ticket nuevo — 59 tickets para 3 errores reales (ERR-0114..ERR-0190).
RE_CONTINUACION_PG = re.compile(
    r"^(DETAIL|HINT|CONTEXT|STATEMENT|QUERY|LINE \d+|WHERE|PL/pgSQL)\b\s*:", re.IGNORECASE
)

# Ventana del asistente de importación (base_import). Odoo intenta los INSERT a
# propósito para mostrarle los errores al usuario EN EL WIZARD: los ve en pantalla
# en el momento, así que no son incidentes que nadie vaya a descubrir después.
# El log delimita la ventana con precisión, mismo PID:
#     "importing 75 rows..."                    abre
#     "done importing data into model: it.asset" cierra
# Solo se suprimen errores CRUDOS DE SQL y solo adentro de esa ventana: un
# traceback de Python durante una importación sigue levantando ticket.
LOGGER_IMPORT = "odoo.addons.base_import"
LOGGER_SQL = "odoo.sql_db"
RE_IMPORT_ABRE = re.compile(r"\bimporting \d+ rows")
RE_IMPORT_CIERRA = re.compile(r"\bdone importing data into model")
TTL_IMPORT_SEG = 900  # una ventana que nunca cerró no puede suprimir para siempre


class ApiCaida(Exception):
    pass


def _systemctl_valor(prop):
    try:
        r = subprocess.run(["systemctl", "show", SERVICIO, "-p", prop, "--value"],
                           capture_output=True, text=True, timeout=10)
        return r.stdout.strip()
    except Exception:
        return ""


def pids_servicio():
    """TODOS los pids del servicio de Odoo, workers incluidos.

    ERR-0290: antes esto devolvia UN solo pid, el maestro. Pero Produccion corre
    con `workers = 13`, y EL MAESTRO NO ATIENDE PETICIONES HTTP: las atienden los
    hijos. O sea que todo error de usuario caia en un pid desconocido y se
    descartaba como "proceso aparte". El centinela corria cada minuto, no daba
    error, y no veia nada. En testing no se notaba porque alli Odoo corre sin
    workers y todo sale del mismo pid.

    Tres vias, de mas a menos robusta:
      1. El cgroup del servicio. Es EXACTAMENTE lo que systemd considera parte
         del servicio: incluye los workers y se banca que roten sin tocar nada.
      2. MainPID + sus hijos directos.
      3. Solo el MainPID (lo de antes), como ultimo recurso.
    """
    fijo = os.environ.get("CENTINELA_PID_SERVIDOR")
    if fijo:
        return {x.strip() for x in fijo.split(",") if x.strip()}

    # --- 1) cgroup
    grupo = _systemctl_valor("ControlGroup")
    if grupo:
        for base in ("/sys/fs/cgroup", "/sys/fs/cgroup/systemd"):
            ruta = base + grupo + "/cgroup.procs"
            try:
                with open(ruta, encoding="utf-8") as f:
                    pids = {ln.strip() for ln in f if ln.strip()}
                if pids:
                    return pids
            except OSError:
                continue

    # --- 2) MainPID + hijos
    maestro = _systemctl_valor("MainPID")
    if maestro and maestro != "0":
        pids = {maestro}
        try:
            r = subprocess.run(["pgrep", "-P", maestro],
                               capture_output=True, text=True, timeout=10)
            pids |= {x.strip() for x in r.stdout.split() if x.strip()}
        except Exception:
            pass
        return pids

    # --- 3) sin systemd: buscar el proceso por su linea de comandos.
    # En Testing v19 la unidad odoo19 existe pero esta parada (MainPID = 0) y
    # Odoo corre por fuera de systemd, lanzado a mano. Con las vias 1 y 2 el
    # centinela de testing tambien estaba ciego, y desde antes que el de
    # produccion: sin esta via, `systemctl show` devuelve 0 y no reconoce nada.
    # El patron por defecto es la RUTA DEL .conf, que es lo unico que distingue
    # una instancia de otra en la misma maquina (en testing conviven el odoo19
    # y un /opt/odoo viejo).
    # El patron exige odoo-bin Y el .conf: solo el .conf tambien matchea a
    # cualquier shell o script que lo NOMBRE, que es la trampa clasica de
    # pgrep -f y ya mordio antes en este proyecto.
    patron = (os.environ.get("CENTINELA_PATRON_PROC")
              or ("odoo-bin.*/etc/" + SERVICIO + r"\.conf"))
    try:
        r = subprocess.run(["pgrep", "-f", patron],
                           capture_output=True, text=True, timeout=10)
        raices = {x.strip() for x in r.stdout.split() if x.strip()}
        # pgrep -f puede matchear al propio centinela si el patron aparece en su
        # linea de comandos: se descarta explicitamente.
        raices.discard(str(os.getpid()))
        if raices:
            pids = set(raices)
            for raiz in list(raices):
                try:
                    h = subprocess.run(["pgrep", "-P", raiz],
                                       capture_output=True, text=True, timeout=10)
                    pids |= {x.strip() for x in h.stdout.split() if x.strip()}
                except Exception:
                    pass
            return pids
    except Exception:
        pass

    # --- 4) nada
    return set()


def pid_servidor():
    """Compatibilidad: el MainPID suelto. Ya no se usa para clasificar."""
    return _systemctl_valor("MainPID") or ""


def clasificar(incidente, pids_servidor):
    """'uso' = lo pisó un usuario en el servidor vivo → diagnóstico.
    'deploy_vivo' = el SERVIDOR falla cargando módulos (un deploy lo dejó roto
    y la sesión quizá se fue confiada en el rc=0) → ticket + alarma (DEV-0240).
    'desarrollo_aparte' = proceso ajeno (upgrade, script, shell): la sesión
    responsable YA lo ve en su propia consola → NO se ticketea.

    Se compara contra el HISTORIAL de MainPIDs recientes, no contra uno solo:
    los deploys reinician Odoo y un error logueado por el server anterior
    quedaba mal clasificado como proceso-aparte y se salteaba (ERR-0113)."""
    if incidente.get("pid") in pids_servidor:
        if incidente["logger"].startswith("odoo.modules"):
            return "deploy_vivo"
        return "uso"
    return "desarrollo_aparte"


def clave_api():
    """Primero el entorno, despues la base local. Desde la mudanza del tablero
    a Azure (2026-09-01) el centinela sigue corriendo ACA -- lee el log del Odoo
    de testing, que es contra el que desarrollan las sesiones -- pero el tablero
    ya no es local, asi que la base de al lado quedo huerfana y puede
    desaparecer. El entorno es la fuente buena; la base queda de respaldo."""
    del_entorno = os.environ.get("CENTINELA_CLAVE")
    if del_entorno:
        return del_entorno.strip()
    if not os.path.exists(DB):
        print("centinela: sin CENTINELA_CLAVE y sin base local", flush=True)
        return None
    con = sqlite3.connect(DB, timeout=15)
    try:
        fila = con.execute("SELECT valor FROM config WHERE clave = 'api_key'").fetchone()
        return fila[0] if fila else None
    finally:
        con.close()


def api(clave, ruta, metodo="GET", datos=None):
    """HTTPError (4xx/5xx con respuesta) se propaga tal cual; los errores de
    RED se convierten en ApiCaida para que el llamador encole y reintente."""
    pedido = urllib.request.Request(
        BASE + ruta,
        method=metodo,
        headers={"X-API-Key": clave, "Content-Type": "application/json"},
        data=json.dumps(datos).encode() if datos is not None else None,
    )
    try:
        with urllib.request.urlopen(pedido, timeout=20) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError:
        raise
    except Exception as e:
        raise ApiCaida(str(e))


def guardar_estado(estado):
    with open(ESTADO + ".tmp", "w") as f:
        json.dump(estado, f)
    os.replace(ESTADO + ".tmp", ESTADO)


def leer_nuevo():
    """Bytes nuevos del log, SOLO líneas completas. Maneja rotación leyendo la
    cola del archivo viejo. Primer arranque: desde el final (sin historia)."""
    st = os.stat(LOG)
    try:
        with open(ESTADO) as f:
            estado = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        estado = {"inode": st.st_ino, "offset": st.st_size, "firmas": {},
                  "pendientes": [], "resto": "", "resto_espera": 0}
        return "", estado
    estado.setdefault("firmas", {})
    estado.setdefault("pendientes", [])
    estado.setdefault("resto", "")
    estado.setdefault("resto_espera", 0)
    estado.setdefault("importando", {})

    prefijo = b""
    if estado.get("inode") != st.st_ino:
        # Rotación con archivo nuevo: rescatar la cola no leída del viejo.
        prefijo = rescatar_rotado(estado)
        estado["inode"] = st.st_ino
        estado["offset"] = 0
    elif st.st_size < estado.get("offset", 0):
        estado["offset"] = 0  # copytruncate

    with open(LOG, "rb") as f:
        f.seek(estado["offset"])
        crudo = prefijo + f.read()

    corte = crudo.rfind(b"\n")
    if corte < 0:
        return "", estado  # ni una línea completa: no avanzar
    consumido = crudo[: corte + 1]
    # el prefijo pertenece al archivo rotado: no cuenta para el offset nuevo
    estado["offset"] += max(0, len(consumido) - len(prefijo))
    return consumido.decode(errors="replace"), estado


def rescatar_rotado(estado):
    """Devuelve la cola no leída del log que se acaba de rotar.

    Contempla las DOS formas de logrotate: sin comprimir (`.1`, que es lo que
    hace testing con delaycompress) y comprimido (`.1.gz`, que es lo que hace
    Producción v15 — ahí el `.1` ya no existe cuando el centinela mira).
    Sin esto, en cada rotación se perdía en SILENCIO lo último del archivo
    viejo, que en Producción puede ser justo el error de un usuario.

    Si no se puede rescatar, se LOGUEA: la lección de ERR-0113 es que un
    salteo invisible convierte un bug en pérdida de datos."""
    offset = estado.get("offset", 0)
    inode_viejo = estado.get("inode")

    sin_comprimir = LOG + ".1"
    try:
        if os.stat(sin_comprimir).st_ino == inode_viejo:
            with open(sin_comprimir, "rb") as f:
                f.seek(offset)
                return f.read()
    except OSError:
        pass

    # Comprimido: el .gz es un archivo NUEVO, así que su inode nunca coincide
    # con el que teníamos. Se valida por tamaño descomprimido en vez de inode.
    comprimido = LOG + ".1.gz"
    try:
        import gzip
        with gzip.open(comprimido, "rb") as f:
            f.seek(offset)
            datos = f.read()
        if datos:
            print("centinela: rescatados %d bytes del log rotado comprimido" % len(datos),
                  flush=True)
        return datos
    except OSError:
        pass
    except Exception as e:
        print("centinela: NO pude rescatar la cola de %s (%s): puede haberse "
              "perdido lo ultimo antes de la rotacion" % (comprimido, e), flush=True)
        return b""

    print("centinela: el log roto (inode nuevo) y no encontre ni %s ni %s: "
          "puede haberse perdido lo ultimo antes de la rotacion"
          % (sin_comprimir, comprimido), flush=True)
    return b""


def extraer_incidentes(texto):
    """(bloques cerrados, bloque final aún abierto o None). Un bloque se cierra
    cuando aparece la SIGUIENTE línea con cabecera de log, del nivel que sea."""
    cerrados, actual = [], None
    for orden, linea in enumerate(texto.splitlines()):
        m = RE_LINEA.match(linea)
        if m:
            if actual:
                cerrados.append(actual)
                actual = None
            if m.group(3) in ("ERROR", "CRITICAL"):
                actual = {
                    "pid": m.group(2), "nivel": m.group(3), "db": m.group(4),
                    "logger": m.group(5), "mensaje": m.group(6),
                    "orden": orden,  # posición en el texto: ubica el bloque
                    "lineas": [linea],  # dentro o fuera de una ventana de importación
                }
        elif actual is not None and len(actual["lineas"]) < MAX_LINEAS_BLOQUE:
            actual["lineas"].append(linea)
    return cerrados, actual


def marcar_importaciones(texto):
    """Dónde abre y cierra cada importación del asistente, por PID.
    Devuelve {pid: [(nro_de_línea, abre?), ...]} en orden de aparición."""
    eventos = {}
    for orden, linea in enumerate(texto.splitlines()):
        m = RE_LINEA.match(linea)
        if not m or not m.group(5).startswith(LOGGER_IMPORT):
            continue
        pid, mensaje = m.group(2), m.group(6)
        if RE_IMPORT_ABRE.search(mensaje):
            eventos.setdefault(pid, []).append((orden, True))
        elif RE_IMPORT_CIERRA.search(mensaje):
            eventos.setdefault(pid, []).append((orden, False))
    return eventos


def marcar_reintentos(texto):
    """Por pid: las posiciones de TODAS sus líneas con cabecera, y cuáles son el
    aviso de reintento de odoo.service.model. Devuelve {pid: (ordenes, reintentos)}."""
    mapa = {}
    for orden, linea in enumerate(texto.splitlines()):
        m = RE_LINEA.match(linea)
        if not m:
            continue
        ordenes, reintentos = mapa.setdefault(m.group(2), ([], set()))
        ordenes.append(orden)
        if m.group(5) == LOGGER_REINTENTO and RE_REINTENTO.search(m.group(6)):
            reintentos.add(orden)
    return mapa


def fue_reintentado(incidente, mapa):
    """¿La línea que sigue a este bloque EN EL MISMO PID es el «tries left»?
    Con 13 workers el log se intercala, por eso se busca por pid y no la línea
    de abajo. Si el pid no vuelve a loguear en este texto no se sabe: ticket."""
    ordenes, reintentos = mapa.get(incidente.get("pid"), ([], set()))
    i = bisect.bisect_right(ordenes, incidente.get("orden", 0))
    return i < len(ordenes) and ordenes[i] in reintentos


def dentro_de_importacion(incidente, eventos, heredadas):
    """¿Ese PID estaba adentro de una importación cuando se logueó el bloque?
    Se resuelve por POSICIÓN y no por 'quedó abierta al final del texto': una
    importación que abre y cierra dentro de la misma lectura igual tiene que
    tapar los errores que quedaron en el medio."""
    pid = incidente.get("pid")
    abierto = pid in heredadas  # venía abierta de una corrida anterior
    for orden, abre in eventos.get(pid, []):
        if orden > incidente.get("orden", 0):
            break
        abierto = abre
    return abierto


def recordar_importaciones(eventos, estado, heredadas):
    """Guarda qué PIDs quedaron adentro de una importación al terminar el texto,
    para que la supresión siga valiendo en la próxima corrida (una importación
    grande cruza varias lecturas). El TTL corre desde que la ventana ABRIÓ."""
    ahora = int(time.time())
    previas = estado.get("importando", {})
    abiertas = {}
    for pid in set(list(eventos) + list(heredadas)):
        final = pid in heredadas
        for _, abre in eventos.get(pid, []):
            final = abre
        if final:
            abiertas[pid] = previas.get(pid, ahora)
    vencidas = [p for p, desde in abiertas.items() if ahora - desde > TTL_IMPORT_SEG]
    for pid in vencidas:
        print(f"centinela: ventana de importacion de pid={pid} vencida por TTL, "
              "vuelvo a vigilar sus errores de SQL", flush=True)
        abiertas.pop(pid)
    estado["importando"] = abiertas


def recortar(lineas):
    if len(lineas) <= CABEZA + COLA:
        return lineas
    omitidas = len(lineas) - CABEZA - COLA
    return lineas[:CABEZA] + [f"... ({omitidas} líneas omitidas) ..."] + lineas[-COLA:]


def normalizar(texto):
    texto = re.sub(r"0x[0-9a-fA-F]+", "H", texto)
    # UUIDs completos (p.ej. el id de un savepoint): sus bloques de 4 caracteres
    # cambian en cada ocurrencia y no los cubre la regla de 8+, asi que cada
    # repeticion del mismo error abria un ticket nuevo (ERR-0362).
    texto = re.sub(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b", "U", texto)
    texto = re.sub(r"\b[0-9a-fA-F]{8,}\b", "H", texto)
    return re.sub(r"\d+", "N", texto)[:200]


def firma_de(incidente):
    """Identidad estable: la línea de EXCEPCIÓN del final del traceback (o el
    mensaje de la cabecera), con números/hex normalizados."""
    resumen = ""
    for linea in reversed(incidente["lineas"][1:]):
        limpia = linea.strip()
        if not limpia or limpia.startswith(("File ", "Traceback", "^", "During handling")):
            continue
        if RE_CONTINUACION_PG.match(limpia):
            continue  # es la cola del error de PG, no el error
        if linea[:1] not in (" ", "\t") or RE_EXCEPCION.match(limpia):
            resumen = limpia
            break
        if not resumen:
            resumen = limpia  # último recurso: la última línea con contenido
    resumen = resumen or incidente["mensaje"] or incidente["logger"]
    firma = hashlib.sha1(
        f"{incidente['logger']}|{normalizar(resumen)}".encode()
    ).hexdigest()[:16]
    return firma, resumen


def cuerpo_de(incidente, resumen, clase):
    lineas = recortar(incidente["lineas"])
    nota_clase = (
        "error de USO (proceso del servidor vivo: lo disparó una acción de usuario)"
        if clase == "uso" else
        "error de DESARROLLO en el SERVIDOR VIVO (falla de carga de módulos: un "
        "deploy lo dejó roto — atender YA, es de la sesión que desplegó)"
    )
    return {
        # El entorno va PRIMERO: con el centinela corriendo en tres maquinas,
        # lo primero que hay que saber de un error es DONDE paso.
        "titulo": f"[{ENTORNO.upper() if ES_PRODUCCION else incidente['db']}] {resumen[:150]}",
        "descripcion": (
            f"Detectado por el centinela en {LOG}\n"
            f"Entorno: {ENTORNO} (servicio {SERVICIO}, base {incidente['db']})\n"
            f"Clasificación: {nota_clase}\n"
            f"Logger: {incidente['logger']} ({incidente['nivel']}, pid {incidente.get('pid', '?')})\n\n"
            + ("\n⚠️ ESTO ES PRODUCCION: hay usuarios reales afectados. "
               "Investigacion SOLO LECTURA y cualquier accion pasa por el panel "
               "de aprobaciones.\n" if ES_PRODUCCION else "")
            + "\n".join(lineas)[:4000]
        ),
        "tipo": "error",
        # USO va a DIAGNÓSTICO (investiga solo-lectura y propone el arreglo);
        # Soporte recién entra cuando Ezequiel aprueba (DEV-0220).
        "agente": "diagnostico" if clase == "uso" else "centinela",
        "proyecto": "odoo",
        "categoria": clase if clase == "uso" else "deploy",
        # En Produccion el mismo error lo esta sufriendo un usuario AHORA:
        # nace con impacto y urgencia mas altos que en testing.
        "impacto": (
            "critico" if incidente["nivel"] == "CRITICAL"
            else "alto" if ES_PRODUCCION else "medio"
        ),
        **(
            {"urgencia": "critica"}
            if incidente["nivel"] == "CRITICAL" or (ES_PRODUCCION and clase == "uso")
            else {}
        ),
    }


def encolar(estado, firma, cuerpo, aviso=None):
    for pendiente in estado["pendientes"]:
        if pendiente["firma"] == firma:
            pendiente["veces"] = pendiente.get("veces", 1) + 1
            return
    estado["pendientes"].append({"firma": firma, "cuerpo": cuerpo, "aviso": aviso, "veces": 1})
    if len(estado["pendientes"]) > MAX_PENDIENTES:
        descartado = estado["pendientes"].pop(0)
        print(f"centinela: cola llena, descarto pendiente {descartado['cuerpo']['titulo'][:80]}", flush=True)


def tocar_firma(estado, firma, valor=None):
    """Reinserta la firma al final (LRU): las vivas no se podan."""
    valor = valor if valor is not None else estado["firmas"].pop(firma, None)
    if valor is not None:
        estado["firmas"].pop(firma, None)
        estado["firmas"][firma] = valor


def crear_ticket(clave, estado, firma, cuerpo, creados, aviso=None):
    """True si creó; False si no pudo y quedó encolado (con su aviso)."""
    if creados["n"] >= MAX_TICKETS_POR_CORRIDA:
        encolar(estado, firma, cuerpo, aviso)
        return False
    try:
        ticket = api(clave, "/api/tickets", "POST", cuerpo)
    except (ApiCaida, urllib.error.HTTPError) as e:
        print(f"centinela: creación falló ({e}), encolado", flush=True)
        encolar(estado, firma, cuerpo, aviso)
        return False
    tocar_firma(estado, firma, {"codigo": ticket["codigo"], "veces": 1})
    creados["n"] += 1
    guardar_estado(estado)  # persistir YA: un crash no debe duplicar este ticket
    print(f"centinela: creado {ticket['codigo']}: {cuerpo['titulo'][:100]}", flush=True)
    if cuerpo.get("categoria") == "deploy":
        # Server vivo roto por un deploy: alarma fuerte, no un ticket silencioso.
        try:
            api(clave, "/api/notificaciones", "POST", {
                "tipo": "error", "prioridad": "alta",
                "titulo": f"🚨 Un deploy dejó el server con fallas de módulos: {ticket['codigo']}",
                "detalle": cuerpo["titulo"][:180],
                "enlace": f"#/ticket/{ticket['codigo']}",
            })
        except (ApiCaida, urllib.error.HTTPError):
            pass
    if aviso:
        try:
            api(clave, "/api/mensajes", "POST", {
                "agente": aviso,
                "texto": (
                    f"🛰️ Centinela: nuevo error de USO {ticket['codigo']} — "
                    f"{cuerpo['titulo'][:140]}. Diagnosticalo (SOLO lectura) según tu "
                    "estatuto y proponé el arreglo en el panel de aprobaciones."
                    + (" ⚠️ ES PRODUCCION: usuarios reales afectados, priorizalo."
                       if ES_PRODUCCION else "")
                ),
            })
        except (ApiCaida, urllib.error.HTTPError) as e:
            print(f"centinela: no pude avisar a {aviso} ({e})", flush=True)
    return True


def procesar_incidente(clave, estado, incidente, creados, pids_servidor,
                       eventos_import=None, heredadas_import=(), reintentos=None):
    firma, resumen = firma_de(incidente)
    if any(patron in resumen for patron in IGNORAR):
        print(f"centinela: skip ruido pid={incidente.get('pid')} {resumen[:90]}",
              flush=True)
        return
    bloque = "\n".join(incidente["lineas"])
    if incidente["logger"] == LOGGER_CLIENTE and any(
            patron in bloque for patron in IGNORAR_CLIENTE):
        print(f"centinela: skip navegador pid={incidente.get('pid')} "
              f"{resumen[:90]}", flush=True)
        return
    if SERIALIZACION in bloque and fue_reintentado(incidente, reintentos or {}):
        print(f"centinela: skip reintentado pid={incidente.get('pid')} "
              f"{incidente['logger']}: {resumen[:80]}", flush=True)
        return
    for conjunto in IGNORAR_CONJUNTOS:
        if all(patron in bloque for patron in conjunto):
            print(f"centinela: skip conjunto {conjunto[1]!r} pid={incidente.get('pid')} "
                  f"{resumen[:90]}", flush=True)
            return
    # Errores del asistente de importación: el usuario los está viendo en el
    # wizard mientras pasan (decisión de Ezequiel, 2026-08-20). Como todo skip
    # del centinela, se loguea SIEMPRE: un salteo silencioso ya costó caro.
    if incidente["logger"] == LOGGER_SQL and dentro_de_importacion(
            incidente, eventos_import or {}, heredadas_import):
        print(f"centinela: skip importacion pid={incidente.get('pid')} "
              f"{resumen[:90]}", flush=True)
        return
    clase = clasificar(incidente, pids_servidor)
    contador = estado.setdefault("clases", {})
    contador[clase] = contador.get(clase, 0) + 1
    if clase == "desarrollo_aparte":
        # La sesión que lo causó ya lo ve en su consola (DEV-0240). El skip se
        # loguea SIEMPRE: un salteo silencioso ya nos costó un error de usuario.
        print(f"centinela: skip aparte pid={incidente.get('pid')} "
              f"{incidente['logger']}: {(incidente['mensaje'] or '')[:80]}", flush=True)
        return
    aviso = "diagnostico" if clase == "uso" else None
    registro = estado["firmas"].get(firma)
    if registro:
        try:
            ticket = api(clave, "/api/tickets/" + registro["codigo"])
        except urllib.error.HTTPError:
            ticket = None  # 404: lo borraron, se crea de nuevo
        except ApiCaida:
            encolar(estado, firma, cuerpo_de(incidente, resumen, clase), aviso)
            return
        if ticket and ticket["estado"] != "cerrado":
            try:
                api(clave, f"/api/tickets/{registro['codigo']}/eventos", "POST", {
                    "tipo": "error",
                    "detalle": f"Se repitió en el log: {incidente['lineas'][0][:150]}",
                })
            except (ApiCaida, urllib.error.HTTPError):
                pass  # perder un "se repitió" es tolerable; el ticket ya existe
            registro["veces"] = registro.get("veces", 1) + 1
            tocar_firma(estado, firma)
            return
        # cerrado (o borrado) y el error volvió: regresión -> ticket nuevo
    crear_ticket(clave, estado, firma, cuerpo_de(incidente, resumen, clase), creados, aviso)


def revisar_huerfanos(clave, estado):
    """Tickets ABIERTOS que quedaron a nombre del centinela pero que hoy
    corresponden a soporte. Cubre dos casos: los creados antes de que existiera
    la clasificación uso/desarrollo (categoría 'runtime'), y cualquier futuro
    cambio de reglas de ruteo. Sin esto, mejorar el ruteo deja huérfanos hacia
    atrás — pasó con ERR-0088 (DEV-0219).

    El centinela NO tiene sesión que lo atienda: un ticket suyo sin dueño real
    no lo mira nadie. Reasignar es barato y reversible; dejarlo colgado no.
    """
    try:
        tickets = api(clave, "/api/tickets?agente=centinela&estado=pendiente")
    except (ApiCaida, urllib.error.HTTPError):
        return  # se reintenta en la corrida siguiente
    ya_movidos = estado.setdefault("reasignados", [])
    for t in tickets:
        descripcion = t.get("descripcion") or ""
        if t.get("codigo") in ya_movidos:
            continue  # una sola vez por ticket: si lo devuelven a mano, se respeta
        if "Detectado por el centinela" not in descripcion:
            continue  # no lo creó el centinela: no es suyo para mover
        if t.get("estado") == "en_progreso":
            continue  # alguien lo está trabajando: no se lo saco de las manos
        if "error de DESARROLLO" in descripcion:
            continue  # bien asignado: es de la sesión que estaba desplegando
        legado = t.get("categoria") == "runtime"  # anterior a la clasificación
        if "error de USO" not in descripcion and not legado:
            continue
        motivo = (
            "regla de ruteo actualizada" if not legado else
            "ticket anterior a la clasificación uso/desarrollo"
        )
        try:
            api(clave, "/api/tickets/" + t["codigo"], "PATCH",
                {"agente": "diagnostico", "categoria": "uso"})
            api(clave, f"/api/tickets/{t['codigo']}/eventos", "POST", {
                "tipo": "comentario",
                "detalle": f"Reasignado a diagnóstico por el centinela ({motivo}): "
                           "es un error de runtime del servidor vivo, sin dueño hasta ahora.",
            })
            api(clave, "/api/mensajes", "POST", {
                "agente": "diagnostico",
                "texto": (
                    f"🛰️ Centinela: te reasigné {t['codigo']} — {t['titulo'][:130]}. "
                    "Diagnosticalo (SOLO lectura) y proponé el arreglo en el panel de aprobaciones."
                ),
            })
            ya_movidos.append(t["codigo"])
            del ya_movidos[:-200]  # no crece para siempre
            print(f"centinela: {t['codigo']} reasignado a diagnostico ({motivo})", flush=True)
        except (ApiCaida, urllib.error.HTTPError) as e:
            print(f"centinela: no pude reasignar {t['codigo']} ({e})", flush=True)


# Umbrales de la alarma de circuito frenado (ex tarea programada "vigia-alarma").
UMBRAL_DORMIDO_SEG = 20 * 60        # ticket abierto sin tomar = dormido
RECORDATORIO_DORMIDOS_SEG = 30 * 60  # re-avisar como mucho cada media hora


def alarma_dormidos(clave, estado):
    """Avisa en el tablero cuando hay tickets de diagnostico/soporte sin tomar
    hace más de 20 minutos (o sea: el vigía de esa sesión se cayó y nadie los
    va a agarrar). Reemplaza a la tarea programada de Claude "vigia-alarma",
    que hacía EXACTAMENTE esto pero creando una sesión nueva de Claude cada
    5 minutos (pedido de Ezequiel 2026-08-21: se acumulaban por cientos).
    La lógica es pura mecánica, así que vive acá, donde correr es gratis.

    NO diagnostica, NO toma tickets, NO cambia estados. Solo la alarma.
    Doble freno anti-spam: no repite mientras el conjunto de dormidos no cambie
    y no venza el recordatorio; y nunca duplica una notificación sin leer."""
    abiertos = api(clave, "/api/tickets?estado=abierto")
    ahora = time.time()
    dormidos = []
    for t in abiertos:
        if t.get("agente_slug") not in ("diagnostico", "soporte"):
            continue
        # La edad la calcula el TABLERO (campo edad_seg): el centinela no parsea
        # sellos ni depende de la zona de la máquina donde corre. time.mktime()
        # los leía como hora local de ESTA máquina, así que desde la mudanza a
        # Azure el umbral de 20 min valía en realidad 3 h 20.
        edad = t.get("edad_seg")
        if edad is None:
            continue      # tablero viejo: mejor sin alarma que con una falsa
        if edad > UMBRAL_DORMIDO_SEG:
            dormidos.append(t)
    reg = estado.setdefault("alarma_dormidos", {"codigos": [], "ultimo": 0})
    if not dormidos:
        reg["codigos"] = []  # el circuito se destrabó: la próxima vez es noticia
        return
    codigos = sorted(t["codigo"] for t in dormidos)
    if codigos == reg["codigos"] and ahora - reg["ultimo"] < RECORDATORIO_DORMIDOS_SEG:
        return
    notif = api(clave, "/api/notificaciones?sin_leer=1")
    for n in notif.get("notificaciones", []):
        if not n.get("leida") and str(n.get("titulo", "")).startswith("⏰ Circuito frenado"):
            reg["codigos"], reg["ultimo"] = codigos, ahora
            return  # ya hay un aviso a la vista: no ensuciar la campana
    detalle = ", ".join(f"{t['codigo']} ({t['agente_slug']})" for t in dormidos[:8])
    if len(dormidos) > 8:
        detalle += f" y {len(dormidos) - 8} más"
    palabra = "ticket sin tomar" if len(dormidos) == 1 else "tickets sin tomar"
    api(clave, "/api/notificaciones", "POST", {
        "tipo": "error",
        "prioridad": "alta",
        "titulo": f"⏰ Circuito frenado: {len(dormidos)} {palabra} hace más de 20 min",
        "detalle": (
            f"{detalle}. El vigía de la sesión está caído: abrí Diagnóstico Odoo "
            "(o Soporte Odoo) y escribile cualquier cosa para que retome — al "
            "arrancar re-arma su vigía solo."
        ),
        "enlace": "#/tickets",
    })
    reg["codigos"], reg["ultimo"] = codigos, ahora
    print(f"centinela: alarma de circuito frenado ({', '.join(codigos)})", flush=True)


def principal():
    clave = clave_api()
    if not clave:
        print("centinela: sin clave API en la base del tablero", flush=True)
        return
    nuevo, estado = leer_nuevo()
    # La barrida de huérfanos es SECUNDARIA: va después de leer el log y con red
    # de contención. Si explota, la misión principal (no perder errores) sigue.
    try:
        revisar_huerfanos(clave, estado)
    except Exception as e:
        print(f"centinela: la revisión de huérfanos falló ({e}), sigo con el log", flush=True)
    # Misma red de contención: si la alarma explota, la misión principal sigue.
    # Solo la instancia designada la corre (CENTINELA_ALARMA=1).
    if ALARMA_DORMIDOS:
        try:
            alarma_dormidos(clave, estado)
        except Exception as e:
            print(f"centinela: la alarma de dormidos falló ({e}), sigo con el log", flush=True)
    creados = {"n": 0}
    estado["clases"] = {}
    # Historial de MainPIDs: los deploys reinician el server y el PID cambia;
    # un error del server anterior sigue siendo un error del server (ERR-0113).
    # Historial por TIEMPO, no por cantidad. El tope de "ultimos 10" no alcanzaba
    # para 17 procesos (13 workers + 2 cron + maestro): la lista se llenaba con
    # pids muertos de arranques viejos y expulsaba a los vivos (ERR-0290).
    # Se sigue guardando historial porque un deploy reinicia Odoo y un error del
    # server anterior sigue siendo un error del server (ERR-0113).
    historial = estado.setdefault("pids_vistos", {})
    if not isinstance(historial, dict):        # formato viejo (lista): se migra
        historial = {str(x): time.time() for x in historial}
        estado["pids_vistos"] = historial
    estado.pop("pids_servidor", None)

    ahora_pids = pids_servicio()
    for x in ahora_pids:
        historial[str(x)] = time.time()
    # Los pids se reciclan, asi que la memoria es corta: dos horas cubre "el
    # error que el server anterior logueo justo antes del deploy" sin arriesgar
    # confundir un pid reciclado con el Odoo de hace una semana.
    corte = time.time() - 2 * 3600
    for k in [k for k, v in historial.items() if v < corte]:
        del historial[k]
    pids_servidor = set(historial)

    if not ahora_pids:
        print("centinela: OJO, no pude determinar ningun pid de " + SERVICIO +
              "; sin eso todo error se clasifica como proceso aparte", flush=True)

    # 1) reintentar la cola de pendientes de corridas anteriores
    pendientes, estado["pendientes"] = estado["pendientes"], []
    for pendiente in pendientes:
        registro = estado["firmas"].get(pendiente["firma"])
        if registro:  # se creó por otro camino mientras esperaba
            continue
        crear_ticket(clave, estado, pendiente["firma"], pendiente["cuerpo"],
                     creados, pendiente.get("aviso"))

    # 2) armar el texto: el bloque retenido de la corrida anterior + lo nuevo
    texto = (estado["resto"] + "\n" + nuevo) if estado["resto"] else nuevo
    estado["resto"] = ""
    # Ventanas del asistente de importación, ANTES de procesar: ubican cada
    # bloque dentro o fuera de una importación en curso.
    eventos_import = marcar_importaciones(texto) if texto else {}
    heredadas_import = set(estado.get("importando", {}))
    reintentos = marcar_reintentos(texto) if texto else {}
    cerrados, abierto = extraer_incidentes(texto) if texto else ([], None)
    if abierto:
        if estado["resto_espera"] >= MAX_ESPERA_BLOQUE_ABIERTO:
            cerrados.append(abierto)  # el log quedó mudo: emitir igual
            estado["resto_espera"] = 0
        else:
            estado["resto"] = "\n".join(abierto["lineas"])
            estado["resto_espera"] += 1
    else:
        estado["resto_espera"] = 0

    # 3) procesar los bloques cerrados
    for incidente in cerrados:
        procesar_incidente(clave, estado, incidente, creados, pids_servidor,
                           eventos_import, heredadas_import, reintentos)
    # se recuerda DESPUÉS de procesar: durante el procesamiento manda el estado
    # heredado, no el que deja este texto
    recordar_importaciones(eventos_import, estado, heredadas_import)

    # 4) poda LRU: solo caen las firmas que hace más tiempo no se ven
    while len(estado["firmas"]) > MAX_FIRMAS_RECORDADAS:
        primera = next(iter(estado["firmas"]))
        del estado["firmas"][primera]

    # 5) autocontrol: un centinela que descarta TODO no está sano.
    # Es la sugerencia de ERR-0290, y es la que hubiera cazado sola el bug de
    # los workers: durante dos días descartó cada error de usuario de Producción
    # como "proceso aparte" mientras reportaba que trabajaba bien.
    clases = estado.get("clases") or {}
    aparte = clases.get("desarrollo_aparte", 0)
    utiles = sum(v for k, v in clases.items() if k != "desarrollo_aparte")
    racha = estado.get("racha_aparte", 0)
    racha = racha + aparte if (aparte and not utiles) else 0
    estado["racha_aparte"] = racha
    if racha >= UMBRAL_RACHA_APARTE and not estado.get("aviso_racha"):
        estado["aviso_racha"] = True
        print("centinela: DESCARTE " + str(racha) + " incidentes seguidos como "
              "'proceso aparte' sin emitir ninguno. La lista de pids del "
              "servicio esta mal.", flush=True)
        try:
            crear_ticket(
                clave, estado, "centinela:racha-aparte",
                {"titulo": "El centinela descarta todo: la lista de pids de " +
                           SERVICIO + " esta mal (" + ENTORNO + ")",
                 "descripcion":
                    "Autodeteccion del propio centinela.\n\n" + str(racha) +
                    " incidentes seguidos clasificados como 'proceso aparte' sin "
                    "emitir NINGUN ticket. Eso significa que los pids que el "
                    "centinela reconoce como del servidor no son los que loguean "
                    "los errores.\n\nPids que reconoce ahora: " +
                    ", ".join(sorted(pids_servidor)[:25]) +
                    "\n\nCausa tipica (ERR-0290): Odoo corre con workers y el "
                    "centinela solo ve al maestro, que no atiende HTTP. Revisar "
                    "pids_servicio() y el cgroup del servicio.",
                 "urgencia": "critica", "impacto": "alto"},
                creados, None)
        except Exception as e:
            print("centinela: no pude abrir el ticket de la racha (" + str(e) + ")",
                  flush=True)
    elif not racha:
        estado["aviso_racha"] = False

    guardar_estado(estado)


if __name__ == "__main__":
    with open(CANDADO, "w") as candado:
        try:
            fcntl.flock(candado, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit(0)
        principal()
