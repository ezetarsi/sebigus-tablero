#!/opt/odoo19/venv/bin/python
"""Lo ÚNICO que puede hacer el usuario `tute` por SSH en producción.

Pedido de Ezequiel (14/12/2026): las sesiones de Tute leen producción SIEMPRE,
pero sin secretos. sshd fuerza este script (ForceCommand en
/etc/ssh/sshd_config.d/60-tute-lectura.conf): no hay consola, ni sftp, ni
túneles. Corre SQL contra odoo_prod con el rol `tute` (sólo SELECT, sin las
tablas y columnas con claves; ver /usr/local/lib/tute-lectura/permisos.sql).

Uso, desde la máquina de Mati:
    ssh tute@191.239.245.105 "select id, name from res_partner limit 5"
    ssh tute@191.239.245.105 "csv select ..."        (sale en CSV)
    ssh tute@191.239.245.105 < consulta.sql           (el SQL por la entrada)

Sale con encabezado y columnas separadas por tabulador. Es psycopg2 y no psql
a propósito: psql tiene comandos con barra (\\! abre una consola) y acá no
tiene que haber forma de salir del SQL.
"""
import csv
import os
import re
import sys

import psycopg2

LIMITE_FILAS = 20000


def main():
    pedido = os.environ.get("SSH_ORIGINAL_COMMAND", "").strip()
    formato_csv = False
    # «csv» adelante del SQL: sale en CSV. Va sin guiones porque el cliente ssh
    # toma un «--csv» suelto como opción suya y no lo manda.
    m = re.match(r"(?i)(--csv|csv)\b\s*", pedido)
    if m:
        formato_csv = True
        pedido = pedido[m.end():].strip()
    sql = pedido or sys.stdin.read()
    if not sql.strip():
        sys.stderr.write(__doc__)
        return 2
    try:
        con = psycopg2.connect(dbname="odoo_prod")   # socket local, peer: rol tute
        con.set_session(readonly=True)
        cur = con.cursor()
        cur.execute(sql)
        if cur.description is None:
            print("(sin filas: la sentencia no devuelve resultado)")
            return 0
        cab = [d[0] for d in cur.description]
        filas = cur.fetchmany(LIMITE_FILAS + 1)
        cortado = len(filas) > LIMITE_FILAS
        filas = filas[:LIMITE_FILAS]
        if formato_csv:
            w = csv.writer(sys.stdout)
            w.writerow(cab)
            w.writerows(filas)
        else:
            print("\t".join(cab))
            for f in filas:
                print("\t".join("" if v is None else str(v).replace("\t", " ")
                                .replace("\n", " ") for v in f))
        sys.stderr.write("(%d fila%s%s)\n" % (len(filas), "" if len(filas) == 1 else "s",
                                               ", CORTADO en %d: filtrá más" % LIMITE_FILAS
                                               if cortado else ""))
        con.rollback()
        return 0
    except psycopg2.Error as e:
        msj = (e.pgerror or str(e)).strip()
        if msj.startswith("ERROR:"):
            msj = msj[len("ERROR:"):].strip()
        sys.stderr.write("ERROR: %s\n" % msj)
        return 1


if __name__ == "__main__":
    sys.exit(main())
