# Autenticacion: login con cookie de sesion para la web, y clave API
# (header X-API-Key) para que las sesiones/agentes creen tickets.
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta

from fastapi import HTTPException, Request

from . import db

COOKIE = "sebidev_sesion"
DIAS_SESION = 30
ITERACIONES = 200_000


def hashear_clave(clave, salt=None):
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", clave.encode(), salt.encode(), ITERACIONES)
    return f"pbkdf2${ITERACIONES}${salt}${h.hex()}"


def verificar_clave(clave, guardado):
    try:
        _, iteraciones, salt, esperado = guardado.split("$")
        h = hashlib.pbkdf2_hmac("sha256", clave.encode(), salt.encode(), int(iteraciones))
        return hmac.compare_digest(h.hex(), esperado)
    except (ValueError, AttributeError):
        return False


# ----------------------------------------------- «me olvidé la contraseña»
MINUTOS_RESETEO = 30


def _hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def crear_reseteo(con, usuario_id, ip=""):
    """Un link de un solo uso que vence en MINUTOS_RESETEO. Devuelve el token;
    en la base queda sólo su hash."""
    token = secrets.token_urlsafe(32)
    expira = (db.ahora_dt() + timedelta(minutes=MINUTOS_RESETEO)).strftime(db.FORMATO)
    con.execute("INSERT INTO reseteo_clave (usuario_id, token_hash, creado, expira, ip) "
                "VALUES (?,?,?,?,?)", (usuario_id, _hash_token(token), db.ahora(), expira, ip))
    return token


def usar_reseteo(con, token, nueva):
    """Cambia la contraseña con un link vigente. Devuelve el usuario o None.
    Quema ese link y cualquier otro pendiente del mismo usuario, y cierra todas
    sus sesiones abiertas: si alguien le había tomado la cuenta, queda afuera."""
    fila = con.execute(
        "SELECT r.id, r.usuario_id, u.nombre, u.email FROM reseteo_clave r "
        "JOIN usuario u ON u.id = r.usuario_id "
        "WHERE r.token_hash = ? AND r.usado IS NULL AND r.expira > ?",
        (_hash_token(token or ""), db.ahora())).fetchone()
    if not fila:
        return None
    ahora = db.ahora()
    con.execute("UPDATE usuario SET clave_hash = ? WHERE id = ?",
                (hashear_clave(nueva), fila["usuario_id"]))
    con.execute("UPDATE reseteo_clave SET usado = ? WHERE usuario_id = ? AND usado IS NULL",
                (ahora, fila["usuario_id"]))
    con.execute("DELETE FROM sesion WHERE usuario_id = ?", (fila["usuario_id"],))
    return dict(fila)


def crear_sesion(con, usuario_id):
    token = secrets.token_hex(32)
    # MISMO reloj que db.ahora(): esta fecha se compara contra él más abajo
    expira = (db.ahora_dt() + timedelta(days=DIAS_SESION)).strftime(db.FORMATO)
    con.execute(
        "INSERT INTO sesion (token, usuario_id, creado, expira) VALUES (?, ?, ?, ?)",
        (token, usuario_id, db.ahora(), expira),
    )
    return token


def usuario_de_sesion(con, request: Request):
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    fila = con.execute(
        "SELECT u.* FROM sesion s JOIN usuario u ON u.id = s.usuario_id "
        "WHERE s.token = ? AND s.expira > ?",
        (token, db.ahora()),
    ).fetchone()
    return dict(fila) if fila else None


def matar_sesion(con, request: Request):
    token = request.cookies.get(COOKIE)
    if token:
        con.execute("DELETE FROM sesion WHERE token = ?", (token,))


def limpiar_sesiones_vencidas(con):
    con.execute("DELETE FROM sesion WHERE expira <= ?", (db.ahora(),))


def clave_de_pedido(con, request: Request):
    """La fila de `clave_api` que corresponde al header, o None.

    Compara contra TODAS las claves activas con compare_digest (no con un
    SELECT ... WHERE clave = ?) para no filtrar por tiempo cuál es el prefijo
    correcto. Son unas pocas filas: una por persona o sesión.

    De paso anota el uso. Es lo que hace que una clave sea revocable con
    criterio: sin último uso, nadie se anima a apagar ninguna."""
    entregada = request.headers.get("X-API-Key", "")
    if not entregada:
        return None
    fila = None
    for f in con.execute("SELECT * FROM clave_api WHERE activa = 1").fetchall():
        if hmac.compare_digest(entregada, f["clave"]):
            fila = dict(f)
    if not fila:
        return None
    try:
        con.execute("UPDATE clave_api SET ultimo_uso = ?, usos = usos + 1 WHERE id = ?",
                    (db.ahora(), fila["id"]))
        con.commit()
    except Exception:          # noqa: BLE001  anotar el uso NUNCA niega el acceso
        pass
    return fila


def api_key_valida(con, request: Request):
    """Para los endpoints de los HOSTS: publicar métricas, respaldos, publicar
    una revisión, tomarla y reportar el deploy.

    Exige ámbito 'total'. Una clave de sesión no puede hacerse pasar por un
    servidor: si pudiera, cualquiera con la clave de una persona podría publicar
    una revisión inventada, quedársela y reportar que el deploy salió bien."""
    f = clave_de_pedido(con, request)
    return bool(f) and f["ambito"] == "total"


def requerir_usuario(con, request: Request):
    """Solo cookie de sesion (acciones de la web: borrar, ajustes)."""
    usuario = usuario_de_sesion(con, request)
    if not usuario:
        raise HTTPException(401, "Hay que iniciar sesión")
    return usuario


def requerir_admin(con, request: Request):
    """Solo un usuario con rol 'admin'. Para lo que DECIDE, no para lo que mira.

    La columna `rol` existía desde el principio y no la miraba nadie: cualquier
    usuario logueado podía aprobar. Dejó de ser teórico el 2026-11-02, cuando el
    tablero tuvo su segundo usuario (Tito, rol 'soporte'): aprobar un merge o una
    solicitud es de Ezequiel y de nadie más, así que acá se exige el rol."""
    usuario = requerir_usuario(con, request)
    if (usuario.get("rol") or "") != "admin":
        raise HTTPException(403, "Esto lo decide Ezequiel: tu usuario es '" +
                                 str(usuario.get("rol") or "?") + "'. Podés mirarlo "
                                 "todo, pero aprobar y rechazar no.")
    return usuario


def requerir_acceso(con, request: Request):
    """Cookie de sesion O clave API (la API que usan los agentes).

    Acepta cualquier clave activa, del ambito que sea: esto es el trabajo de
    todos los dias (tickets, bandeja, contextos, leer revisiones)."""
    f = clave_de_pedido(con, request)
    if f:
        return {"api": True, "clave": f["etiqueta"], "ambito": f["ambito"],
                "agente": f["agente"]}
    usuario = usuario_de_sesion(con, request)
    if usuario:
        return usuario
    raise HTTPException(401, "Falta sesión o clave API (header X-API-Key)")
