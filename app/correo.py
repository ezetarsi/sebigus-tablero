# -*- coding: utf-8 -*-
"""Correo saliente del tablero: por ahora, el link de «me olvidé la contraseña».

Sale por la misma cuenta que usa el catálogo (noreply@sebigus.com.ar, Gmail).
Los datos van en variables de entorno TABLERO_SMTP_* o, si no están, en el
archivo correo.env al lado de la base del proyecto (/opt/tickets/correo.env,
modo 600, dueño tickets). Nunca en el repo.

`enviar` NUNCA levanta una excepción: devuelve (ok, detalle). Un mail que no
sale no puede tirar abajo un pedido web.
"""
import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr

RUTA_ENV = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "correo.env")
TIMEOUT = 15


def _config():
    datos = {}
    try:
        with open(RUTA_ENV, encoding="utf-8") as f:
            for linea in f:
                linea = linea.strip()
                if linea and not linea.startswith("#") and "=" in linea:
                    k, v = linea.split("=", 1)
                    datos[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass

    def val(k, defecto=""):
        return os.environ.get(k) or datos.get(k) or defecto

    return {
        "host": val("TABLERO_SMTP_HOST"),
        "port": int(val("TABLERO_SMTP_PORT", "465") or 465),
        "user": val("TABLERO_SMTP_USER"),
        "password": val("TABLERO_SMTP_PASSWORD"),
        "desde": val("TABLERO_SMTP_DESDE") or val("TABLERO_SMTP_USER"),
        # El link se arma con esta URL fija, NUNCA con el Host del pedido: si no,
        # cualquiera podría pedir un reset con un Host falso y recibir en su
        # servidor el token del usuario cuando éste toca el link.
        "url": val("TABLERO_URL", "https://tickets.sebigus.com.ar").rstrip("/"),
    }


def url_base():
    return _config()["url"]


def enviar(destino, asunto, texto, html=None):
    c = _config()
    if not (c["host"] and c["user"] and c["password"]):
        return False, "sin SMTP configurado (" + RUTA_ENV + ")"
    m = EmailMessage()
    m["Subject"] = asunto
    m["From"] = formataddr(("SebiDev", c["desde"]))
    m["To"] = destino
    m.set_content(texto)
    if html:
        m.add_alternative(html, subtype="html")
    try:
        if c["port"] == 465:
            with smtplib.SMTP_SSL(c["host"], c["port"], timeout=TIMEOUT,
                                  context=ssl.create_default_context()) as s:
                s.login(c["user"], c["password"])
                s.send_message(m)
        else:
            with smtplib.SMTP(c["host"], c["port"], timeout=TIMEOUT) as s:
                s.starttls(context=ssl.create_default_context())
                s.login(c["user"], c["password"])
                s.send_message(m)
        return True, "enviado"
    except Exception as e:  # noqa: BLE001  ver docstring: nunca levanta
        return False, type(e).__name__ + ": " + str(e)[:200]
