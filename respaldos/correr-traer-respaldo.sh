#!/bin/bash
# Lo que llama el cron en testing, una vez por minuto. La clave API va en el .env
# y no en el crontab, que se lista con `crontab -l`.
#
# Casi siempre no hay nada que hacer y sale en menos de un segundo: lo único que
# hace es preguntarle al tablero si alguien apretó el botón.
set -a; . /home/sebigus-sv/.sebidev-copia.env; set +a
L=/home/sebigus-sv/traer-respaldo.log
[ -f "$L" ] && [ "$(stat -c %s "$L")" -gt 2000000 ] && mv "$L" "$L.1"
exec /usr/bin/python3 /home/sebigus-sv/sebidev-traer-respaldo.py
