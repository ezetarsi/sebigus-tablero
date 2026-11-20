#!/usr/bin/python3
"""Vigía de ramas: detecta pushes en las ramas de trabajo y los publica en el
tablero como revisiones para mergear.

Corre EN EL HOST, con la llave de solo lectura del repo. El tablero no tiene
credenciales del repo: sólo recibe lo que este script le manda. Mismo modelo que
la sonda y el respaldo nocturno.

Uso (como root, desde un timer):
    sebidev-vigia-ramas            publica lo que falte
    sebidev-vigia-ramas --seco     muestra qué publicaría, sin mandar nada

Config en /etc/sebidev-vigia-ramas.json:
    {
      "repo": "/opt/odoo19/custom_addons/ettt",
      "base": "main",
      "patrones": ["hr_tito", "tito_*", "it_*"],
      "destino_por_defecto": "testing",
      "base_tablero": "https://tickets.sebigus.com.ar"
    }
La clave API va en la variable de entorno VIGIA_CLAVE (EnvironmentFile del
servicio), nunca en el JSON ni en la línea de comandos.
"""
import fnmatch
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

CONF = "/etc/sebidev-vigia-ramas.json"
ESTADO = "/var/lib/sebidev-vigia-ramas/visto.json"
# Un diff más grande que esto no se manda entero: se recorta por archivo. El
# objetivo del panel es que se pueda LEER, no archivar todo el repo.
MAX_DIFF_ARCHIVO = 60000
MAX_ARCHIVOS = 120
# Si un push trae más que esto, igual se publica, pero sin los diffs por commit:
# con 40 commits nadie los va a abrir uno por uno y la respuesta pesa de más.
MAX_COMMITS_CON_DIFF = 15


def git(repo, *args, timeout=120):
    # safe.directory por invocacion y NO en el gitconfig global de root: el repo
    # es de odoo19 y este script corre como root, asi que git lo rechaza por
    # "dubious ownership". Se declara aca para no dejar estado global en prod.
    r = subprocess.run(["git", "-c", "safe.directory=" + repo, "-C", repo, *args],
                       capture_output=True, text=True, timeout=timeout, errors="replace")
    if r.returncode != 0:
        raise RuntimeError("git " + " ".join(args) + " -> " + (r.stderr or "")[-400:])
    return r.stdout


def cargar_conf():
    with open(CONF, encoding="utf-8") as f:
        c = json.load(f)
    c.setdefault("base", "main")
    c.setdefault("patrones", [])
    c.setdefault("destino_por_defecto", "testing")
    c.setdefault("base_tablero", "https://tickets.sebigus.com.ar")
    if not c.get("repo"):
        raise SystemExit("falta 'repo' en " + CONF)
    return c


def leer_visto():
    try:
        with open(ESTADO, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def guardar_visto(d):
    os.makedirs(os.path.dirname(ESTADO), exist_ok=True)
    tmp = ESTADO + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, ESTADO)


def ramas_vigiladas(repo, patrones, base):
    out = []
    for ln in git(repo, "for-each-ref", "--format=%(refname:short)",
                  "refs/remotes/origin/").splitlines():
        nombre = ln.strip()
        if not nombre.startswith("origin/"):
            continue
        corta = nombre[len("origin/"):]
        if corta in ("HEAD", base):
            continue
        if any(fnmatch.fnmatch(corta, p) for p in patrones):
            out.append(corta)
    return sorted(out)


def prueba_merge(repo, base_ref, ref):
    """¿La rama entra en la base sin conflicto? Lo contesta git, no el revisor.

    `merge-tree --write-tree` arma el árbol del merge sin tocar el working tree
    ni el índice: se puede correr en el repo que está sirviendo Odoo sin
    arriesgar nada (nada de `git merge` acá). Sale 0 si el merge es limpio y 1
    si choca, y en ese caso las líneas que siguen al árbol son los archivos en
    conflicto.

    Esto existe porque Ezequiel lo pidió así el 03/11: "si la rama no tiene
    problemas para mergear, que me diga que está todo ok". Antes eso lo escribía
    el revisor a mano como un ítem suelto, y una revisión sin revisar no lo
    decía en ninguna parte.
    """
    r = subprocess.run(
        ["git", "-c", "safe.directory=" + repo, "-C", repo, "merge-tree",
         "--write-tree", "--name-only", "-z", "--no-messages", base_ref, ref],
        capture_output=True, text=True, timeout=180, errors="replace")
    if r.returncode == 0:
        return "limpio", []
    if r.returncode != 1:
        # git viejo sin --write-tree, o un error de verdad: no inventamos nada.
        return "", []
    # La salida son DOS secciones separadas por un campo vacio: el OID del arbol
    # y los archivos que chocan. `--no-messages` saca la tercera (los mensajes
    # informativos), que sin esto se colaba en la lista: la primera corrida
    # devolvio ['.../__manifest__.py', '1', '.../__manifest__.py'] -- ese '1' era
    # la cantidad de rutas de un mensaje, no un archivo.
    campos = (r.stdout or "").split("\0")
    archivos = []
    for x in campos[1:]:
        if not x.strip():
            break                        # fin de la seccion de conflictos
        archivos.append(x)
    return "conflicto", archivos[:40]


def _numstat(repo, *rango):
    """[(agregadas, borradas, ruta, binario)] de un rango."""
    filas = []
    for ln in git(repo, "diff", "--numstat", *rango).splitlines():
        partes = ln.split("\t")
        if len(partes) < 3:
            continue
        a, b, ruta = partes[0], partes[1], partes[-1]
        binario = (a == "-" or b == "-")
        filas.append((0 if binario else int(a), 0 if binario else int(b), ruta, binario))
    return filas


def _estados(repo, *rango):
    """ruta -> A/M/D/R"""
    m = {}
    for ln in git(repo, "diff", "--name-status", *rango).splitlines():
        p = ln.split("\t")
        if len(p) >= 2:
            m[p[-1]] = p[0][:1]
    return m


def diff_de(repo, rango, ruta):
    try:
        return git(repo, "diff", *rango, "--", ruta)
    except RuntimeError:
        return ""


def modulos_tocados(rutas):
    """El primer segmento de la ruta es el módulo de Odoo. Es lo que hay que
    actualizar con -u, y lo que el revisor confirma o corrige."""
    mods = []
    for r in rutas:
        m = re.match(r"^([A-Za-z0-9_]+)/", r)
        if m and m.group(1) not in mods and not m.group(1).startswith("."):
            mods.append(m.group(1))
    return mods


def armar(repo, rama, base, destino):
    ref = "origin/" + rama
    base_ref = "origin/" + base
    head = git(repo, "rev-parse", ref).strip()
    base_hash = git(repo, "merge-base", base_ref, ref).strip()
    if head == base_hash:
        return None                      # la rama no tiene nada propio

    commits = []
    # %P son los padres: con dos o mas, es un commit de MERGE. Importa porque
    # un merge no se puede aplicar suelto con cherry-pick, y desde el 03/11
    # Ezequiel puede aprobar una PARTE de la rama (commit por commit).
    crudo = git(repo, "log", "--reverse", "--format=%H%x1f%an%x1f%aI%x1f%s%x1f%P",
                base_hash + ".." + ref)
    for ln in crudo.splitlines():
        p = ln.split("\x1f")
        if len(p) == 5:
            commits.append({"hash": p[0], "autor": p[1], "fecha": p[2],
                            "mensaje": p[3],
                            "es_merge": len(p[4].split()) > 1})
    if not commits:
        return None

    rango = (base_hash, ref)
    estados = _estados(repo, *rango)
    archivos, agregadas, borradas = [], 0, 0
    for a, b, ruta, binario in _numstat(repo, *rango)[:MAX_ARCHIVOS]:
        agregadas += a
        borradas += b
        archivos.append({
            "commit_hash": None, "ruta": ruta, "cambio": estados.get(ruta, "M"),
            "agregadas": a, "borradas": b, "binario": binario,
            "diff": "" if binario else diff_de(repo, rango, ruta)[:MAX_DIFF_ARCHIVO],
        })

    # El diff de cada commit, para poder mirar el detalle sin salir del panel.
    if len(commits) <= MAX_COMMITS_CON_DIFF:
        for c in commits:
            r2 = (c["hash"] + "^", c["hash"])
            try:
                est2 = _estados(repo, *r2)
                nums = _numstat(repo, *r2)
            except RuntimeError:
                continue                 # el primer commit del repo no tiene padre
            for a, b, ruta, binario in nums[:MAX_ARCHIVOS]:
                archivos.append({
                    "commit_hash": c["hash"], "ruta": ruta,
                    "cambio": est2.get(ruta, "M"), "agregadas": a, "borradas": b,
                    "binario": binario,
                    "diff": "" if binario else diff_de(repo, r2, ruta)[:MAX_DIFF_ARCHIVO],
                })

    rutas = [a["ruta"] for a in archivos if a["commit_hash"] is None]
    try:
        mergea, conflictos = prueba_merge(repo, base_ref, ref)
    except (RuntimeError, subprocess.SubprocessError, OSError):
        mergea, conflictos = "", []
    return {
        "rama": rama, "base": base, "head": head, "base_hash": base_hash,
        "autor": commits[-1]["autor"], "destino": destino,
        "mergea": mergea, "conflictos": conflictos,
        "modulos": ",".join(modulos_tocados(rutas)),
        "agregadas": agregadas, "borradas": borradas,
        "commits": commits, "archivos": archivos,
    }


def publicar(base_tablero, clave, cuerpo):
    pedido = urllib.request.Request(
        base_tablero.rstrip("/") + "/api/revisiones", method="POST",
        headers={"X-API-Key": clave, "Content-Type": "application/json"},
        data=json.dumps(cuerpo, ensure_ascii=False).encode("utf-8"))
    with urllib.request.urlopen(pedido, timeout=120) as r:
        return json.loads(r.read().decode("utf-8"))


def main():
    seco = "--seco" in sys.argv
    clave = os.environ.get("VIGIA_CLAVE", "")
    if not clave and not seco:
        raise SystemExit("falta VIGIA_CLAVE en el entorno")
    c = cargar_conf()
    repo = c["repo"]
    git(repo, "fetch", "--prune", "origin", timeout=300)

    visto = leer_visto()
    nuevas = 0
    for rama in ramas_vigiladas(repo, c["patrones"], c["base"]):
        head = git(repo, "rev-parse", "origin/" + rama).strip()
        if visto.get(rama) == head:
            continue                     # ya publicado: no se repite
        cuerpo = armar(repo, rama, c["base"], c["destino_por_defecto"])
        if not cuerpo:
            visto[rama] = head
            continue
        print("  %s  %s  %d commit(s), %d archivo(s)" % (
            rama, head[:8], len(cuerpo["commits"]),
            len([a for a in cuerpo["archivos"] if a["commit_hash"] is None])), flush=True)
        if seco:
            continue
        try:
            r = publicar(c["base_tablero"], clave, cuerpo)
            print("     -> revisión %s%s" % (r.get("id"),
                  " (ya existía)" if r.get("ya_existia") else ""), flush=True)
            # Sólo se marca como visto si el tablero lo aceptó: si falla, se
            # reintenta en el próximo ciclo en vez de perderse en silencio.
            visto[rama] = head
            nuevas += 0 if r.get("ya_existia") else 1
        except (urllib.error.URLError, urllib.error.HTTPError, OSError) as e:
            print("     !! no pude publicar %s: %s" % (rama, e), flush=True)
    if not seco:
        guardar_visto(visto)
    print("revisiones nuevas: %d" % nuevas, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
