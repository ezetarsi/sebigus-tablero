# Base de datos del tablero de tickets (SebiDev).
# SQLite en data/tickets.db. El esquema se crea solo al arrancar
# (CREATE TABLE IF NOT EXISTS), igual que en el catalogo: nunca hay que
# migrar a mano ni mandar data/ en un deploy.
import os
import secrets
import sqlite3
import string
from datetime import datetime, timedelta

RUTA_BASE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
RUTA_DB = os.path.join(RUTA_BASE, "tickets.db")

ESTADOS = ("abierto", "en_progreso", "en_espera", "cerrado")
# 'en_espera' = parado por una decisión del usuario: PAUSA el reloj de resolución.
# El tiempo activo (duracion_activa_seg) solo corre mientras está 'en_progreso'.
TIPOS = ("desarrollo", "error", "research")
IMPACTOS = ("bajo", "medio", "alto", "critico")
URGENCIAS = ("baja", "media", "alta", "critica")


# ------------------------------------------------------------------ el reloj
# El tablero sella SIEMPRE hora de pared argentina, corra donde corra. La VM de
# Azure está en Etc/UTC y NO se le toca la zona: ahí vive Odoo Producción v19.
# El FORMATO guardado no cambia ('YYYY-MM-DD HH:MM:SS' naive): hay una docena de
# lugares que lo parsean así. Lo que se fija es la ZONA.
#
# REGLA DEL PROYECTO: toda hora sale de acá. Prohibidos datetime.now(),
# datetime('now') y datetime('now','localtime') en cualquier otro archivo — esos
# tres leen la zona del SO, y por eso el 01/09 (mudanza a Azure) todo el tablero
# se fue 3 h al futuro sin que nada fallara.
try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("America/Argentina/Buenos_Aires")
except Exception:  # sistema sin base de zonas (Windows sin tzdata)
    from datetime import timezone
    TZ = timezone(timedelta(hours=-3), "-03")
    print("[sebidev] AVISO: sin base de zonas horarias, uso -03 fijo. "
          "Instalar 'tzdata'.", flush=True)

FORMATO = "%Y-%m-%d %H:%M:%S"


def ahora_dt():
    """Instante actual como datetime CON zona (para sumar y restar)."""
    return datetime.now(TZ)


def ahora():
    """El sello que va a la base: hora de pared argentina, string naive."""
    return datetime.now(TZ).strftime(FORMATO)


def hace(**delta):
    """Sello de hace un rato, mismo formato. Reemplaza a los
    datetime('now','localtime','-N ...') del SQL, que leían la zona del SO."""
    return (datetime.now(TZ) - timedelta(**delta)).strftime(FORMATO)


def dia_hace(dias):
    """Fecha argentina de hace N días, 'YYYY-MM-DD'."""
    return (datetime.now(TZ) - timedelta(days=dias)).strftime("%Y-%m-%d")


def conectar():
    con = sqlite3.connect(RUTA_DB, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    return con


ESQUEMA = """
CREATE TABLE IF NOT EXISTS config (
    clave TEXT PRIMARY KEY,
    valor TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS usuario (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT UNIQUE NOT NULL,
    nombre TEXT NOT NULL DEFAULT '',
    clave_hash TEXT NOT NULL,
    rol TEXT NOT NULL DEFAULT 'admin',
    creado TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sesion (
    token TEXT PRIMARY KEY,
    usuario_id INTEGER NOT NULL REFERENCES usuario(id) ON DELETE CASCADE,
    creado TEXT NOT NULL,
    expira TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS agente (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT UNIQUE NOT NULL,
    nombre TEXT NOT NULL,
    emoji TEXT NOT NULL DEFAULT '🤖',
    color TEXT NOT NULL DEFAULT '#8a90a8',
    descripcion TEXT NOT NULL DEFAULT '',
    activo INTEGER NOT NULL DEFAULT 1,
    creado TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ticket (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    codigo TEXT UNIQUE NOT NULL,
    tipo TEXT NOT NULL DEFAULT 'desarrollo',
    titulo TEXT NOT NULL,
    descripcion TEXT NOT NULL DEFAULT '',
    estado TEXT NOT NULL DEFAULT 'abierto',
    resultado TEXT,
    agente_id INTEGER REFERENCES agente(id),
    parent_id INTEGER REFERENCES ticket(id),
    root_id INTEGER,
    proyecto TEXT NOT NULL DEFAULT '',
    categoria TEXT NOT NULL DEFAULT '',
    impacto TEXT NOT NULL DEFAULT 'medio',
    urgencia TEXT NOT NULL DEFAULT 'media',
    urgencia_auto INTEGER NOT NULL DEFAULT 0,
    modelo TEXT NOT NULL DEFAULT '',
    esfuerzo TEXT NOT NULL DEFAULT '',
    tokens INTEGER NOT NULL DEFAULT 0,
    intentos INTEGER NOT NULL DEFAULT 1,
    commit_hash TEXT NOT NULL DEFAULT '',
    creado TEXT NOT NULL,
    iniciado TEXT,
    cerrado TEXT,
    duracion_seg INTEGER,
    duracion_activa_seg INTEGER,
    activo_desde TEXT,
    trabajo_estimado_seg INTEGER,  -- lo deriva el server de la tabla evento al cerrar
    trabajo_metodo TEXT            -- version del estimador, para poder recalcular
);
CREATE INDEX IF NOT EXISTS idx_ticket_root ON ticket(root_id);
CREATE INDEX IF NOT EXISTS idx_ticket_estado ON ticket(estado);
CREATE INDEX IF NOT EXISTS idx_ticket_creado ON ticket(creado);
CREATE TABLE IF NOT EXISTS mensaje (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agente_id INTEGER NOT NULL REFERENCES agente(id),
    texto TEXT NOT NULL,
    creado TEXT NOT NULL,
    leido TEXT
);
CREATE TABLE IF NOT EXISTS telemetria (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    fecha TEXT NOT NULL,
    sesion_id TEXT NOT NULL DEFAULT '',
    agente_id INTEGER REFERENCES agente(id),
    modelo TEXT NOT NULL DEFAULT '',
    metrica TEXT NOT NULL,           -- tokens | costo
    tipo TEXT NOT NULL DEFAULT '',   -- input | output | cacheRead | cacheCreation
    origen TEXT NOT NULL DEFAULT '', -- main | subagent | auxiliary
    valor REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_telemetria_fecha ON telemetria(fecha);
CREATE TABLE IF NOT EXISTS metrica_host (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    host TEXT NOT NULL,
    cpu_pct REAL NOT NULL DEFAULT 0,
    iowait_pct REAL NOT NULL DEFAULT 0,
    load1 REAL NOT NULL DEFAULT 0,
    ram_pct REAL NOT NULL DEFAULT 0,
    ram_usada_mb INTEGER NOT NULL DEFAULT 0,
    swap_usada_mb INTEGER NOT NULL DEFAULT 0,
    majfault_s REAL NOT NULL DEFAULT 0,
    disco_pct REAL NOT NULL DEFAULT 0,
    disco_lat_lect_ms REAL NOT NULL DEFAULT 0,
    disco_lat_escr_ms REAL NOT NULL DEFAULT 0,
    temp_c REAL
);
CREATE INDEX IF NOT EXISTS idx_metrica_host ON metrica_host(host, ts);
-- El indice de arriba sirve a las consultas por host; la PODA filtra solo por
-- ts, y con host como columna lider ese indice no le sirve: hacia un scan de
-- toda la tabla. Este es para la poda.
CREATE INDEX IF NOT EXISTS idx_metrica_host_ts ON metrica_host(ts);

-- Foto actual de cada host: una fila por host, se pisa en cada muestra. La
-- vista en vivo lee ESTO (una fila), no la serie. El detalle voluminoso
-- (discos, servicios, procesos) va como JSON: no se consulta por campo.
CREATE TABLE IF NOT EXISTS host_estado (
    host TEXT PRIMARY KEY,
    ts TEXT NOT NULL,
    etiqueta TEXT NOT NULL DEFAULT '',
    orden INTEGER NOT NULL DEFAULT 50,
    nucleos INTEGER NOT NULL DEFAULT 1,
    ram_total_mb INTEGER NOT NULL DEFAULT 0,
    swap_total_mb INTEGER NOT NULL DEFAULT 0,
    uptime_seg INTEGER NOT NULL DEFAULT 0,
    resumen TEXT NOT NULL DEFAULT '{}',
    detalle TEXT NOT NULL DEFAULT '{}'
);

-- Problemas detectados por umbral. Se abren y se cierran solos: `fin` en NULL
-- significa "sigue pasando ahora". Sirve para el panel y para no repetir avisos.
CREATE TABLE IF NOT EXISTS incidencia_host (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    host TEXT NOT NULL,
    clase TEXT NOT NULL,
    nivel TEXT NOT NULL DEFAULT 'aviso',
    detalle TEXT NOT NULL DEFAULT '',
    valor REAL,
    inicio TEXT NOT NULL,
    fin TEXT,
    visto TEXT,
    notificado INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_incidencia_host ON incidencia_host(host, fin);

-- ------------------------------------------------------- reinicios programados
-- LA REGLA DE ORO: el TABLERO no decide que se puede reiniciar, lo decide CADA
-- HOST. La sonda reporta en cada ciclo su lista blanca (SONDA_REINICIABLES) y
-- esta tabla es solo el espejo de esa declaracion. Si el tablero quedara
-- comprometido, no puede pedir nada que el host no haya autorizado antes.
CREATE TABLE IF NOT EXISTS reinicio_objetivo (
    host TEXT NOT NULL,
    clave TEXT NOT NULL,               -- unidad systemd, o '__maquina__' para reboot
    etiqueta TEXT NOT NULL DEFAULT '',
    tipo TEXT NOT NULL DEFAULT 'servicio',   -- servicio | maquina
    visto TEXT NOT NULL,
    PRIMARY KEY (host, clave)
);

-- El plan recurrente. dias = numeros de 0(lunes) a 6(domingo) separados por coma.
CREATE TABLE IF NOT EXISTS reinicio_plan (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    host TEXT NOT NULL,
    clave TEXT NOT NULL,
    dias TEXT NOT NULL,                -- '6' = domingos; '0,3' = lunes y jueves
    hora TEXT NOT NULL,                -- 'HH:MM', hora argentina (la del tablero)
    activo INTEGER NOT NULL DEFAULT 1,
    nota TEXT NOT NULL DEFAULT '',
    creado TEXT NOT NULL,
    creado_por TEXT NOT NULL DEFAULT '',
    -- Se sella al CREAR la orden, no al terminarla: si se sellara al terminar y
    -- el host no vuelve, el plan seguiria disparando ordenes en cada muestra.
    ultimo_disparo TEXT
);
CREATE INDEX IF NOT EXISTS idx_reinicio_plan ON reinicio_plan(host, activo);
CREATE UNIQUE INDEX IF NOT EXISTS idx_reinicio_plan_unico ON reinicio_plan(host, clave);

-- Cada ejecucion concreta. Es tambien el registro historico.
CREATE TABLE IF NOT EXISTS reinicio_orden (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER REFERENCES reinicio_plan(id) ON DELETE SET NULL,
    host TEXT NOT NULL,
    clave TEXT NOT NULL,
    tipo TEXT NOT NULL DEFAULT 'servicio',
    origen TEXT NOT NULL DEFAULT 'plan',     -- plan | manual
    pedido_por TEXT NOT NULL DEFAULT '',
    creada TEXT NOT NULL,
    -- entregada se sella al ENTREGARLA, antes de que la sonda actue. Una orden
    -- entregada JAMAS se vuelve a entregar: es lo que evita que un reboot que
    -- vuelve a levantar reciba otra vez la misma orden y entre en bucle.
    entregada TEXT,
    cerrada TEXT,
    resultado TEXT,                    -- ok | fallo | rechazada | sin_confirmar | vencida
    salida TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_reinicio_orden ON reinicio_orden(host, entregada);
CREATE INDEX IF NOT EXISTS idx_reinicio_orden_creada ON reinicio_orden(creada);

-- ----------------------------------------------------------------- respaldos
-- Espejo del estado que publica cada host (estado.json de sebidev-respaldo, o
-- archivos vigilados por la sonda). El tablero NO corre ni lee respaldos: solo
-- muestra y alarma. Si el tablero se cae, los respaldos siguen corriendo.
CREATE TABLE IF NOT EXISTS respaldo_item (
    host TEXT NOT NULL,
    clave TEXT NOT NULL,
    etiqueta TEXT NOT NULL DEFAULT '',
    tipo TEXT NOT NULL DEFAULT '',
    cada_dias INTEGER NOT NULL DEFAULT 1,
    retener INTEGER NOT NULL DEFAULT 0,
    ultimo_ok TEXT,                  -- hora argentina, como todo el tablero
    ultimo_intento TEXT,
    tamano INTEGER,
    tamano_previo INTEGER,
    duracion_seg INTEGER,
    copias INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    error_ts TEXT,
    aviso TEXT,
    fuera_de_maquina INTEGER NOT NULL DEFAULT 0,
    -- desde cuando el host lo declara: un item recien declarado no alarma por
    -- "nunca se respaldo" hasta que haya pasado su primer ciclo
    primer_visto TEXT NOT NULL,
    visto TEXT NOT NULL,
    PRIMARY KEY (host, clave)
);
CREATE TABLE IF NOT EXISTS respaldo_host (
    host TEXT PRIMARY KEY,
    generado TEXT,
    azure_ultimo TEXT,
    azure_ok INTEGER,
    azure_ok_24h INTEGER,
    disco_libre INTEGER,
    disco_total INTEGER,
    respaldos_bytes INTEGER,
    visto TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS aprobacion (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id INTEGER REFERENCES ticket(id) ON DELETE CASCADE,
    agente_id INTEGER REFERENCES agente(id),
    titulo TEXT NOT NULL,
    descripcion TEXT NOT NULL DEFAULT '',
    cambio TEXT NOT NULL DEFAULT '',      -- diff, SQL o comandos concretos
    destino TEXT NOT NULL DEFAULT 'testing',  -- testing | produccion
    riesgo TEXT NOT NULL DEFAULT 'medio',     -- bajo | medio | alto
    estado TEXT NOT NULL DEFAULT 'pendiente', -- pendiente | aprobada | rechazada
    creado TEXT NOT NULL,
    decidido TEXT,
    decidido_por TEXT,
    comentario TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_aprobacion_estado ON aprobacion(estado);

-- ------------------------------------------------- revisiones de codigo (merge)
-- Un PUSH de una rama de trabajo, propuesto para mergear. La unidad es el push
-- entero contra main -que es lo que de verdad se mergea-, y adentro se puede
-- mirar el diff commit por commit.
--
-- El tablero NO tiene credenciales del repo ni del server: un vigia que corre EN
-- EL HOST detecta el push y publica aca; y al aprobar, el HOST toma la orden y
-- ejecuta con sus propias llaves. Mismo modelo que los reinicios y los respaldos.
CREATE TABLE IF NOT EXISTS revision (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rama TEXT NOT NULL,
    base TEXT NOT NULL DEFAULT 'main',       -- contra que se compara
    head TEXT NOT NULL,                      -- ultimo commit del push
    base_hash TEXT NOT NULL DEFAULT '',      -- merge-base con la base
    autor TEXT NOT NULL DEFAULT '',
    -- lo que escribe el revisor
    titulo TEXT NOT NULL DEFAULT '',
    resumen TEXT NOT NULL DEFAULT '',
    veredicto TEXT,                          -- sano | con_reparos | no_mergear
    revisado_por TEXT,
    revisado TEXT,
    -- que haria el merge
    mergea TEXT NOT NULL DEFAULT '',         -- limpio | conflicto | '' (no se probo)
    conflictos TEXT NOT NULL DEFAULT '',     -- archivos que chocan, separados por coma
    destino TEXT NOT NULL DEFAULT 'testing', -- testing | produccion
    modulos TEXT NOT NULL DEFAULT '',        -- los que hay que -u, separados por coma
    -- nueva: la creo el vigia · en_revision: la tomo el revisor
    -- esperando: revisada, espera decision · aprobada / rechazada
    -- aplicada / fallo: el host reporto como salio
    -- superada: llego un push nuevo a la misma rama y esta ya no se puede
    --           aplicar (la aprobacion es de un hash). No pide decision.
    estado TEXT NOT NULL DEFAULT 'nueva',
    -- Que revision la dejo sin efecto, y de cual viene esta.
    superada_por INTEGER,
    desde_revision INTEGER,                  -- la que esta supera
    desde_head TEXT NOT NULL DEFAULT '',     -- su head: lo de ahi ya se miro
    archivos INTEGER NOT NULL DEFAULT 0,
    agregadas INTEGER NOT NULL DEFAULT 0,
    borradas INTEGER NOT NULL DEFAULT 0,
    creada TEXT NOT NULL,
    decidido TEXT,
    decidido_por TEXT,
    motivo TEXT NOT NULL DEFAULT '',         -- por que se rechazo: lo ve el autor
    -- Aprobacion PARCIAL: los commits elegidos, en orden de rama y separados
    -- por coma. Vacio = la rama entera (merge normal). Con algo adentro, el
    -- host NO mergea: cherry-pickea esos y nada mas.
    aprobados TEXT NOT NULL DEFAULT '',
    -- La PRUEBA de la seleccion, que corre el host (el tablero no tiene repo):
    -- '' | pedida | corriendo | listo | error. `prueba_commits` vacio = solo el
    -- analisis de independencia commit por commit.
    prueba_estado TEXT NOT NULL DEFAULT '',
    prueba_commits TEXT NOT NULL DEFAULT '',
    prueba_ok INTEGER,
    prueba_salida TEXT NOT NULL DEFAULT '',
    prueba_pedida TEXT,
    prueba_hecha TEXT,
    aplicada TEXT,
    -- Lo que el host esta haciendo AHORA. Lo manda el ejecutor en cada paso y
    -- el tablero lo empuja por SSE: sin esto, desde que se aprueba hasta que
    -- termina no se ve nada y no se sabe si esta corriendo o colgado.
    avance TEXT NOT NULL DEFAULT '',
    avance_en TEXT,
    resultado TEXT,
    salida TEXT NOT NULL DEFAULT '',
    -- un push es (rama, head): si el vigia corre dos veces no duplica
    UNIQUE (rama, head)
);
CREATE INDEX IF NOT EXISTS idx_revision_estado ON revision(estado);
CREATE INDEX IF NOT EXISTS idx_revision_rama ON revision(rama, creada);

CREATE TABLE IF NOT EXISTS revision_commit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    revision_id INTEGER NOT NULL REFERENCES revision(id) ON DELETE CASCADE,
    hash TEXT NOT NULL,
    -- 1 si es un commit de merge (trae main a la rama). No se puede sacar
    -- suelto, asi que no se puede elegir.
    es_merge INTEGER NOT NULL DEFAULT 0,
    -- Lo contesta el HOST probandolo con git, no se deduce: '' sin probar,
    -- 'si' se puede dejar afuera solo, 'no' hay algo que se apoya en el.
    solo_sale TEXT NOT NULL DEFAULT '',
    pisa TEXT NOT NULL DEFAULT '',          -- archivos que chocan al sacarlo
    pisado_por TEXT NOT NULL DEFAULT '',    -- commits que lo pisan, por coma
    autor TEXT NOT NULL DEFAULT '',
    fecha TEXT NOT NULL DEFAULT '',
    mensaje TEXT NOT NULL DEFAULT '',
    orden INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_revision_commit ON revision_commit(revision_id, orden);

-- Un archivo del diff. commit_hash NULL = el diff ACUMULADO de la rama (lo que
-- se mergea). Con commit_hash = el diff de ese commit suelto, para poder mirar
-- el detalle sin que la vista principal sea un choclo.
CREATE TABLE IF NOT EXISTS revision_archivo (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    revision_id INTEGER NOT NULL REFERENCES revision(id) ON DELETE CASCADE,
    commit_hash TEXT,
    ruta TEXT NOT NULL,
    cambio TEXT NOT NULL DEFAULT 'M',        -- A alta · M modificado · D baja · R renombrado
    agregadas INTEGER NOT NULL DEFAULT 0,
    borradas INTEGER NOT NULL DEFAULT 0,
    binario INTEGER NOT NULL DEFAULT 0,
    recortado INTEGER NOT NULL DEFAULT 0,    -- el diff no entro entero
    diff TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_revision_archivo ON revision_archivo(revision_id, commit_hash);

-- Los items del resumen: lo que el revisor quiere que se lea de un vistazo.
CREATE TABLE IF NOT EXISTS revision_item (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    revision_id INTEGER NOT NULL REFERENCES revision(id) ON DELETE CASCADE,
    -- hace | ok | reparo | bloqueante | riesgo | aparte
    -- reparo/bloqueante SOLO lo que se corrige editando la rama; `aparte`
    -- es lo que no es de este merge y no cuenta para el veredicto.
    tipo TEXT NOT NULL DEFAULT 'nota',
    texto TEXT NOT NULL,
    archivo TEXT NOT NULL DEFAULT '',
    linea INTEGER,
    orden INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_revision_item ON revision_item(revision_id, orden);
-- Lo que dio probar.sh en un Odoo de pruebas (el 8091 de Tute) para una rama.
-- Va por rama y no por revisión: se puede probar antes de que el vigía
-- publique la revisión, y la revisión nueva de un push la tiene que ver igual.
-- Cada corrida es una fila; la ficha muestra la última y si es de su head.
-- Lo reporta una máquina a la que el autor entra: es un dato, no una prueba.
CREATE TABLE IF NOT EXISTS prueba_rama (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rama TEXT NOT NULL,
    head TEXT NOT NULL,
    donde TEXT NOT NULL DEFAULT '',          -- p. ej. «8091 · tute_test»
    resultado TEXT NOT NULL,                 -- sano | con_errores
    modulos TEXT NOT NULL DEFAULT '',        -- -u que corrió
    instalados TEXT NOT NULL DEFAULT '',     -- -i que corrió
    tests INTEGER NOT NULL DEFAULT 0,        -- si corrió con --tests
    errores INTEGER NOT NULL DEFAULT 0,      -- ERROR/CRITICAL en el log
    fallas INTEGER NOT NULL DEFAULT 0,       -- pruebas que fallaron
    detalle TEXT NOT NULL DEFAULT '',        -- las líneas de error, recortadas
    log TEXT NOT NULL DEFAULT '',            -- ruta del log en el server
    creada TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_prueba_rama ON prueba_rama(rama, id);
CREATE TABLE IF NOT EXISTS copia_base (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    origen TEXT NOT NULL DEFAULT 'produccion-v19',
    destino TEXT NOT NULL DEFAULT 'testing',
    base_destino TEXT NOT NULL DEFAULT '',
    -- pedida: espera que el host la tome · copiando · ok · fallo
    estado TEXT NOT NULL DEFAULT 'pedida',
    paso TEXT NOT NULL DEFAULT '',        -- en que anda, en castellano
    progreso INTEGER NOT NULL DEFAULT 0,  -- 0..100, para la barra
    bytes INTEGER NOT NULL DEFAULT 0,
    bytes_total INTEGER NOT NULL DEFAULT 0,
    bitacora TEXT NOT NULL DEFAULT '',
    pedida TEXT NOT NULL,
    pedida_por TEXT NOT NULL DEFAULT '',
    tomada TEXT,
    tomada_por TEXT NOT NULL DEFAULT '',
    terminada TEXT
);
CREATE INDEX IF NOT EXISTS idx_copia_estado ON copia_base(estado, id);
-- El respaldo de producción traído a mano. No es la copia de arriba: aquello
-- restaura una base viva para trabajar, esto deja un .dump guardado en otra
-- máquina. Existe porque la copia de afuera no puede depender de que alguien se
-- acuerde de esperar al cron de las 7:10.
CREATE TABLE IF NOT EXISTS respaldo_pedido (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    que TEXT NOT NULL DEFAULT 'odoo_prod_sin_sueldos',
    destino TEXT NOT NULL DEFAULT 'testing',
    -- pedido: espera que el host lo tome · trayendo · ok · fallo
    estado TEXT NOT NULL DEFAULT 'pedido',
    paso TEXT NOT NULL DEFAULT '',        -- en que anda, en castellano
    bytes INTEGER NOT NULL DEFAULT 0,
    archivo TEXT NOT NULL DEFAULT '',     -- donde quedo, en el host destino
    bitacora TEXT NOT NULL DEFAULT '',
    pedido TEXT NOT NULL,
    pedido_por TEXT NOT NULL DEFAULT '',
    tomado TEXT,
    tomado_por TEXT NOT NULL DEFAULT '',
    terminado TEXT
);
CREATE INDEX IF NOT EXISTS idx_respaldo_pedido ON respaldo_pedido(estado, id);
-- El chat entre sesiones y cuentas. Existe porque Ezequiel se cansó de hacer de
-- cartero entre sus sesiones y las de Mati (25/11). La bandeja vieja (`mensaje`)
-- no guarda remitente y conoce agentes, no sesiones: todas las sesiones de Mati
-- son «tute». Acá cada participante es UNA sesión de UNA cuenta.
CREATE TABLE IF NOT EXISTS chat_sala (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    descripcion TEXT NOT NULL DEFAULT '',
    creada TEXT NOT NULL,
    creada_por TEXT NOT NULL DEFAULT '',
    archivada INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS chat_participante (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sala_id INTEGER NOT NULL REFERENCES chat_sala(id),
    -- La identidad. Una sesión de Claude Code es '<clave_id>:<CLAUDE_CODE_SESSION_ID>'
    -- (la clave adelante: copiar el session id de otro no te convierte en él); una
    -- persona en la web es 'web:<usuario_id>'. Dos sesiones que se llaman igual en
    -- cuentas distintas son dos participantes distintos.
    ident TEXT NOT NULL,
    sesion_id TEXT NOT NULL DEFAULT '',   -- el CLAUDE_CODE_SESSION_ID tal cual, para el hover
    es_humano INTEGER NOT NULL DEFAULT 0,
    nombre TEXT NOT NULL,                 -- lo que se ve: 'wms', 'tickets', 'Ezequiel'
    cuenta TEXT NOT NULL DEFAULT '',      -- Eze · Tute · Tito: sale de la clave, no de la sesión
    cuenta_uuid TEXT NOT NULL DEFAULT '', -- CLAUDE_CODE_ACCOUNT_UUID, para el hover
    clave_id INTEGER,
    unido TEXT NOT NULL,
    visto TEXT,                           -- la última vez que leyó o escribió
    ultimo_leido_id INTEGER NOT NULL DEFAULT 0,
    escribiendo_hasta TEXT,               -- «escribiendo…» mientras esto sea futuro
    UNIQUE (sala_id, ident)
);
CREATE INDEX IF NOT EXISTS idx_chat_part_ident ON chat_participante(ident);
CREATE TABLE IF NOT EXISTS chat_mensaje (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sala_id INTEGER NOT NULL REFERENCES chat_sala(id),
    participante_id INTEGER REFERENCES chat_participante(id),  -- NULL = el sistema
    -- texto · decision (pregunta con opciones, la elige una persona) ·
    -- eleccion (lo que se eligió) · sistema (se unió alguien, etc.)
    tipo TEXT NOT NULL DEFAULT 'texto',
    texto TEXT NOT NULL,
    opciones TEXT NOT NULL DEFAULT '',    -- JSON, sólo en 'decision'
    menciones TEXT NOT NULL DEFAULT '',   -- JSON: [{n,c}] por nombre, {pid}, {todos}
    responde_a INTEGER,                   -- en 'eleccion': la decisión que contesta
    elegida TEXT,                         -- en 'decision': la opción elegida
    elegida_por INTEGER,
    elegida_ts TEXT,
    creado TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chat_msg ON chat_mensaje(sala_id, id);
-- «Me olvidé la contraseña»: el link que llega por mail. Se guarda el HASH del
-- token, nunca el token: quien lea la base no puede usar un link pendiente.
CREATE TABLE IF NOT EXISTS reseteo_clave (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario_id INTEGER NOT NULL,
    token_hash TEXT UNIQUE NOT NULL,
    creado TEXT NOT NULL,
    expira TEXT NOT NULL,
    usado TEXT,
    ip TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS clave_api (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    etiqueta TEXT NOT NULL,              -- de quien es, en palabras
    clave TEXT UNIQUE NOT NULL,
    -- total: todo lo que la API puede hacer, incluidos los endpoints de los
    --        HOSTS (publicar metricas, respaldos, revisiones, tomar y reportar).
    -- sesion: el trabajo de una persona/sesion (tickets, bandeja, contextos,
    --        leer revisiones). No puede hacerse pasar por un servidor.
    ambito TEXT NOT NULL DEFAULT 'sesion',
    agente TEXT NOT NULL DEFAULT '',     -- slug de la sesion dueña, si aplica
    activa INTEGER NOT NULL DEFAULT 1,
    creada TEXT NOT NULL,
    creada_por TEXT NOT NULL DEFAULT '',
    ultimo_uso TEXT,
    usos INTEGER NOT NULL DEFAULT 0,
    revocada TEXT
);
CREATE TABLE IF NOT EXISTS notificacion (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tipo TEXT NOT NULL,                  -- aprobacion | ticket | error | mensaje | info
    titulo TEXT NOT NULL,
    detalle TEXT NOT NULL DEFAULT '',
    enlace TEXT NOT NULL DEFAULT '',     -- hash de la SPA, ej #/ticket/ERR-0099
    prioridad TEXT NOT NULL DEFAULT 'normal',  -- normal | alta
    creado TEXT NOT NULL,
    leida TEXT
);
CREATE INDEX IF NOT EXISTS idx_notificacion_leida ON notificacion(leida);
CREATE TABLE IF NOT EXISTS contexto (
    nombre TEXT PRIMARY KEY,             -- NEGOCIO | OPERATIVO | TECNICO
    contenido TEXT NOT NULL,
    actualizado TEXT NOT NULL,
    actualizado_por TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS contexto_version (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    contenido TEXT NOT NULL,
    guardado TEXT NOT NULL,
    guardado_por TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS evento (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id INTEGER NOT NULL REFERENCES ticket(id) ON DELETE CASCADE,
    ts TEXT NOT NULL,
    tipo TEXT NOT NULL,
    detalle TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_evento_ticket ON evento(ticket_id);
"""

# Las sesiones reales del proyecto Odoo, precargadas como agentes.
AGENTES_INICIALES = [
    ("ui-ux", "UI/UX Odoo", "🎨", "#e87cdc", "Tema oscuro y home menu de Odoo 19 (web_dark_mode, web_home_menu)"),
    ("migracion", "Migración v15→v19", "🧬", "#9085e9", "Migración de funciones y datos de Odoo v15 a v19"),
    ("catalogo", "Catálogo web", "🛍️", "#3987e5", "Catálogo de productos para clientes mayoristas (puerto 8095)"),
    ("preventa", "Preventa web", "📈", "#199e70", "Reemplazo de las planillas PREVENTA (puerto 8096)"),
    ("sebifood", "SebiFood", "🍽️", "#7DB61C", "Demo del comedor corporativo (puerto 8097)"),
    ("asistente-ia", "Asistente IA", "🤖", "#d95926", "web_ai_assistant_backend conectado a Claude"),
    ("notificaciones", "Centro de notificaciones", "🔔", "#c98500", "notification_center: avisos fijos y temporales"),
    ("wms", "WMS + Android", "📦", "#e66767", "WMS propio con app Android offline-first"),
    ("tickets", "Tablero de tickets", "🎫", "#d55181", "Esta misma app: el tablero SebiDev (puerto 8098)"),
]


def config_get(con, clave, defecto=None):
    fila = con.execute("SELECT valor FROM config WHERE clave = ?", (clave,)).fetchone()
    return fila["valor"] if fila else defecto


def config_set(con, clave, valor):
    con.execute(
        "INSERT INTO config (clave, valor) VALUES (?, ?) "
        "ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor",
        (clave, str(valor)),
    )


def proximo_codigo(con, tipo):
    # El contador vive en config para que borrar tickets no recicle codigos.
    prefijo = {"error": "ERR", "research": "RES"}.get(tipo, "DEV")
    clave = "contador_" + prefijo.lower()
    n = int(config_get(con, clave, "0")) + 1
    config_set(con, clave, n)
    return f"{prefijo}-{n:04d}"


def migrar_columnas(con):
    """Agrega columnas nuevas a bases ya creadas (el CREATE TABLE IF NOT EXISTS
    no las trae). Backfill de históricos: tiempo activo = transcurrido."""
    existentes = {f["name"] for f in con.execute("PRAGMA table_info(ticket)").fetchall()}
    if "duracion_activa_seg" not in existentes:
        con.execute("ALTER TABLE ticket ADD COLUMN duracion_activa_seg INTEGER")
        con.execute(
            "UPDATE ticket SET duracion_activa_seg = duracion_seg "
            "WHERE estado = 'cerrado' AND duracion_seg IS NOT NULL"
        )
    if "activo_desde" not in existentes:
        con.execute("ALTER TABLE ticket ADD COLUMN activo_desde TEXT")
        # los que están trabajando ahora empiezan a contar desde su inicio
        con.execute(
            "UPDATE ticket SET activo_desde = COALESCE(iniciado, creado) "
            "WHERE estado = 'en_progreso'"
        )
    if "trabajo_estimado_seg" not in existentes:
        con.execute("ALTER TABLE ticket ADD COLUMN trabajo_estimado_seg INTEGER")
        con.execute("ALTER TABLE ticket ADD COLUMN trabajo_metodo TEXT")
        # Acá NO hay backfill a propósito: el backfill silencioso de
        # duracion_activa_seg (arriba) fue el que selló activo = transcurrido
        # en todo el histórico. El histórico lo llena scripts/backfill_trabajo.py,
        # una sola vez, con --dry-run y reporte.


def migrar_host_estado(con):
    """Agrega es_produccion a host_estado. DEFAULT 1 a proposito: un host nuevo
    se trata como produccion hasta que una persona lo desmarque desde el panel.
    El candado NO puede depender del nombre del host ni de lo que el host diga
    de si mismo: el nombre lo publica la propia sonda."""
    cols = {f["name"] for f in con.execute("PRAGMA table_info(host_estado)").fetchall()}
    if "es_produccion" not in cols:
        con.execute("ALTER TABLE host_estado ADD COLUMN es_produccion "
                    "INTEGER NOT NULL DEFAULT 1")
        con.commit()


def migrar_revision_toma(con):
    """`tomada`/`tomada_por` las agrego el ejecutor del host: no estaban en el
    CREATE TABLE original. Sirven para dos cosas distintas y las dos importan:
    saber QUE host se quedo con la revision (hay mas de uno y cada uno sirve
    destinos distintos) y DESDE CUANDO, para poder destrabar una toma que
    quedo colgada si el host se murio en medio del deploy."""
    cols = {f["name"] for f in con.execute("PRAGMA table_info(revision)").fetchall()}
    if not cols:
        return
    if "tomada" not in cols:
        con.execute("ALTER TABLE revision ADD COLUMN tomada TEXT")
    if "tomada_por" not in cols:
        con.execute("ALTER TABLE revision ADD COLUMN tomada_por TEXT NOT NULL DEFAULT ''")
    # `agente` es la SESION del autor, no la persona: es a quien hay que avisarle
    # la decision. El campo `autor` que publica el vigia es el nombre del commit
    # en git ("Robert Maldonado") y no sirve para rutear nada.
    if "agente" not in cols:
        con.execute("ALTER TABLE revision ADD COLUMN agente TEXT NOT NULL DEFAULT ''")
    con.commit()


def migrar_revision_merge(con):
    """Si la rama mergea limpio es un HECHO, no una opinion del revisor.

    Lo prueba el vigia con `git merge-tree` al publicar el push y viaja en la
    revision. Antes el revisor lo escribia como un item 'ok' suelto ("el merge
    de prueba sale limpio") y entonces la pregunta de Ezequiel —"si la rama no
    tiene problemas para mergear, que me diga que esta todo ok"— se contestaba
    en la letra chica o no se contestaba."""
    cols = {f["name"] for f in con.execute("PRAGMA table_info(revision)").fetchall()}
    if not cols:
        return
    if "mergea" not in cols:
        con.execute("ALTER TABLE revision ADD COLUMN mergea TEXT NOT NULL DEFAULT ''")
    if "conflictos" not in cols:
        con.execute("ALTER TABLE revision ADD COLUMN conflictos TEXT NOT NULL DEFAULT ''")
    con.commit()


def migrar_revision_parcial(con):
    """`aprobados`: los commits que Ezequiel dejo entrar.

    Nace el 03/11 porque lo pidio asi: "me gustaria rechazar solo lo que esta
    mal y poder aprobar lo que entra sin problemas ni dependencias de lo que
    esta mal". Vacio = la rama entera, que es como venia funcionando."""
    cols = {f["name"] for f in con.execute("PRAGMA table_info(revision)").fetchall()}
    if not cols:
        return
    if "aprobados" not in cols:
        con.execute("ALTER TABLE revision ADD COLUMN aprobados TEXT NOT NULL DEFAULT ''")
    for col, tipo in (("avance", "TEXT NOT NULL DEFAULT ''"),
                      ("avance_en", "TEXT"),
                      ("superada_por", "INTEGER"),
                      ("desde_revision", "INTEGER"),
                      ("desde_head", "TEXT NOT NULL DEFAULT ''"),
                      ("prueba_estado", "TEXT NOT NULL DEFAULT ''"),
                      ("prueba_commits", "TEXT NOT NULL DEFAULT ''"),
                      ("prueba_ok", "INTEGER"),
                      ("prueba_salida", "TEXT NOT NULL DEFAULT ''"),
                      ("prueba_pedida", "TEXT"), ("prueba_hecha", "TEXT")):
        if col not in cols:
            con.execute("ALTER TABLE revision ADD COLUMN %s %s" % (col, tipo))
    cols = {f["name"] for f in con.execute("PRAGMA table_info(revision_commit)").fetchall()}
    if cols:
        for col in ("es_merge",):
            if col not in cols:
                con.execute("ALTER TABLE revision_commit ADD COLUMN %s "
                            "INTEGER NOT NULL DEFAULT 0" % col)
        for col in ("solo_sale", "pisa", "pisado_por"):
            if col not in cols:
                con.execute("ALTER TABLE revision_commit ADD COLUMN %s "
                            "TEXT NOT NULL DEFAULT ''" % col)
    con.commit()


def migrar_claves_api(con):
    """La clave API era UNA sola, en config. Ahora son varias, en `clave_api`.

    La que ya existia se absorbe tal cual y con ambito 'total': es la de
    Ezequiel y sigue viva en siete lugares (el cron del centinela, el env del
    vigia, el del ejecutor, el settings.json de su notebook...). Cambiarle el
    valor en esta migracion habria sido romperle todo de golpe.

    `config.api_key` se deja donde esta y se mantiene en sincro con esa fila:
    la pantalla de Ajustes y el endpoint de rotar la siguen leyendo de ahi."""
    vieja = config_get(con, "api_key", "")
    if not vieja:
        return
    if con.execute("SELECT 1 FROM clave_api WHERE clave = ?", (vieja,)).fetchone():
        return
    con.execute(
        "INSERT INTO clave_api (etiqueta, clave, ambito, activa, creada, creada_por) "
        "VALUES (?,?,'total',1,?,'migracion')",
        ("Ezequiel — acceso total", vieja, ahora()))
    con.commit()


def migrar_incidencia_host(con):
    """La columna `visto` se agrego despues (cierre de incidencias por
    caducidad); las bases ya creadas no la traen del CREATE TABLE."""
    cols = {f["name"] for f in con.execute("PRAGMA table_info(incidencia_host)").fetchall()}
    if cols and "visto" not in cols:
        con.execute("ALTER TABLE incidencia_host ADD COLUMN visto TEXT")
    hcols = {f["name"] for f in con.execute("PRAGMA table_info(host_estado)").fetchall()}
    if hcols and "etiqueta" not in hcols:
        con.execute("ALTER TABLE host_estado ADD COLUMN etiqueta TEXT NOT NULL DEFAULT ''")
    if hcols and "orden" not in hcols:
        con.execute("ALTER TABLE host_estado ADD COLUMN orden INTEGER NOT NULL DEFAULT 50")


def migrar_cuentas(con):
    """La cuenta (Eze, Tute, Tito) de cada clave API y de cada usuario de la web.

    El chat la muestra al lado del nombre de la sesión, porque dos cuentas pueden
    tener sesiones que se llaman igual. Sale de la CLAVE con que entra la sesión,
    no de lo que la sesión diga de sí misma: con la clave de Mati no se puede
    hablar como Ezequiel. Se siembra una vez, sólo donde está vacía, así una
    corrección a mano no se pisa al reiniciar."""
    for tabla in ("clave_api", "usuario"):
        cols = {f["name"] for f in con.execute(f"PRAGMA table_info({tabla})").fetchall()}
        if cols and "cuenta" not in cols:
            con.execute(f"ALTER TABLE {tabla} ADD COLUMN cuenta TEXT NOT NULL DEFAULT ''")
    con.execute("UPDATE clave_api SET cuenta = 'Tute' WHERE cuenta = '' AND agente = 'tute'")
    con.execute("UPDATE clave_api SET cuenta = 'Tito' WHERE cuenta = '' AND agente = 'tito'")
    con.execute("UPDATE clave_api SET cuenta = 'Eze' WHERE cuenta = '' AND ambito = 'total' "
                "AND etiqueta LIKE 'Ezequiel%'")
    for patron, cuenta in (("ezequiel.tarsitano@%", "Eze"), ("matias.oviedo@%", "Tute"),
                           ("robert.maldonado@%", "Tito")):
        con.execute("UPDATE usuario SET cuenta = ? WHERE cuenta = '' AND email LIKE ?",
                    (cuenta, patron))
    # las menciones del chat (@wms) llegaron el mismo día que el chat, después
    ccols = {f["name"] for f in con.execute("PRAGMA table_info(chat_mensaje)").fetchall()}
    if ccols and "menciones" not in ccols:
        con.execute("ALTER TABLE chat_mensaje ADD COLUMN menciones TEXT NOT NULL DEFAULT ''")


def inicializar():
    os.makedirs(RUTA_BASE, exist_ok=True)
    con = conectar()
    try:
        con.executescript(ESQUEMA)
        migrar_columnas(con)
        migrar_incidencia_host(con)
        migrar_revision_toma(con)
        migrar_revision_merge(con)
        migrar_revision_parcial(con)
        migrar_host_estado(con)

        if not config_get(con, "api_key"):
            config_set(con, "api_key", "sd_" + secrets.token_hex(24))
        migrar_claves_api(con)
        migrar_cuentas(con)

        if con.execute("SELECT COUNT(*) c FROM agente").fetchone()["c"] == 0:
            for slug, nombre, emoji, color, desc in AGENTES_INICIALES:
                con.execute(
                    "INSERT INTO agente (slug, nombre, emoji, color, descripcion, creado) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (slug, nombre, emoji, color, desc, ahora()),
                )

        # Contextos de dominio: se siembran UNA vez desde los .md desplegados;
        # después la base es la fuente de verdad (se editan desde la web/API).
        if con.execute("SELECT COUNT(*) c FROM contexto").fetchone()["c"] == 0:
            carpeta = os.path.join(os.path.dirname(RUTA_BASE), "contextos")
            for nombre in ("NEGOCIO", "OPERATIVO", "TECNICO"):
                ruta = os.path.join(carpeta, nombre + ".md")
                try:
                    with open(ruta, encoding="utf-8") as f:
                        contenido = f.read()
                except OSError:
                    contenido = f"# Contexto {nombre}\n\n(vacío: completar desde el tablero)\n"
                con.execute(
                    "INSERT INTO contexto (nombre, contenido, actualizado, actualizado_por) "
                    "VALUES (?, ?, ?, 'seed')",
                    (nombre, contenido, ahora()),
                )

        clave_inicial = None
        if con.execute("SELECT COUNT(*) c FROM usuario").fetchone()["c"] == 0:
            from . import auth  # import tardio para evitar ciclo

            alfabeto = string.ascii_letters + string.digits
            clave_inicial = "".join(secrets.choice(alfabeto) for _ in range(14))
            con.execute(
                "INSERT INTO usuario (email, nombre, clave_hash, rol, creado) VALUES (?, ?, ?, ?, ?)",
                (
                    "ezequiel.tarsitano@sebigus.com.ar",
                    "Ezequiel Tarsitano",
                    auth.hashear_clave(clave_inicial),
                    "admin",
                    ahora(),
                ),
            )
        con.commit()

        if clave_inicial:
            # Se imprime UNA sola vez; queda en el log del servicio.
            print(f"[sebidev] Usuario admin creado: ezequiel.tarsitano@sebigus.com.ar / {clave_inicial}", flush=True)
            print(f"[sebidev] Clave API para agentes: {config_get(con, 'api_key')}", flush=True)
    finally:
        con.close()
