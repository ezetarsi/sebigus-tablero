#!/usr/bin/env python3
"""Arma a mano el link de «me olvidé la contraseña» de un usuario del tablero.

Uso:  sudo -u tickets /opt/tickets/venv/bin/python /opt/tickets/scripts/link_reseteo.py <email>

Lo normal es que el usuario lo pida desde el login y le llegue por mail. Esto
es para cuando el mail no sale (Gmail caído, clave del SMTP vencida): imprime
el mismo link, que vale 30 minutos y sirve una vez. Pasáselo sólo al dueño de
la cuenta: con el link se le cambia la contraseña sin saber la actual.
"""
import os
import sys

# los módulos del tablero usan imports relativos: hay que importarlos como paquete app.*
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from app import auth, correo, db  # noqa: E402


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    email = sys.argv[1].strip().lower()
    db.inicializar()  # crea reseteo_clave si el servicio todavía no arrancó
    con = db.conectar()
    try:
        f = con.execute("SELECT id, nombre FROM usuario WHERE LOWER(email) = ?",
                        (email,)).fetchone()
        if not f:
            sys.exit("No hay ningún usuario con el correo " + email)
        token = auth.crear_reseteo(con, f["id"], "script")
        con.commit()
    finally:
        con.close()
    print(f"Link de {f['nombre']} (vale {auth.MINUTOS_RESETEO} minutos, una vez):")
    print(correo.url_base() + "/#/reset/" + token)


if __name__ == "__main__":
    main()
