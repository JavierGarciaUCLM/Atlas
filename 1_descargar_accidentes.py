"""Descarga las incidencias de tráfico de Gipuzkoa (Open Data Euskadi, sin clave) y guarda los accidentes.
Uso: python 1_descargar_accidentes.py 2023 2024   (reanudable: vuelve a lanzarlo si se corta)"""
import json, os, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
import pandas as pd

BASE = "https://api.euskadi.eus/traffic/v1.0/incidences/byYear/{y}?_page={p}"
CAMPOS = ["incidenceId", "incidenceType", "startDate", "cause", "incidenceLevel", "province", "cityTown",
          "road", "pkStart", "direction", "latitude", "longitude"]
CACHE = "datos_brutos/incidencias"


def get(url, intentos=5):
    for i in range(intentos):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return json.loads(r.read())
        except Exception as e:
            if i == intentos - 1:
                print("FALLO", url, e, file=sys.stderr)
                return None
            time.sleep(2 ** i)


def pagina(t):
    y, p = t
    ruta = f"{CACHE}/{y}_{p}.json"
    if os.path.exists(ruta):
        return True
    d = get(BASE.format(y=y, p=p))
    if d is None:
        return False
    gi = [{k: i.get(k) for k in CAMPOS} for i in d.get("incidences", [])
          if (i.get("province") or "").strip().upper() == "GIPUZKOA"]
    with open(ruta + ".tmp", "w", encoding="utf-8") as f:
        json.dump(gi, f)
    os.replace(ruta + ".tmp", ruta)
    return True


def main(anios):
    os.makedirs(CACHE, exist_ok=True)
    filas, fallos = {}, 0
    for y in anios:
        total = get(BASE.format(y=y, p=1))["totalPages"]
        tareas = [(y, p) for p in range(1, total + 1)]
        with ThreadPoolExecutor(8) as ex:
            for n, ok in enumerate(ex.map(pagina, tareas), 1):
                fallos += not ok
                if n % 500 == 0:
                    print(f"{y}: {n}/{total} páginas", flush=True)
        for t in tareas:
            ruta = f"{CACHE}/{t[0]}_{t[1]}.json"
            if os.path.exists(ruta):
                for inc in json.load(open(ruta, encoding="utf-8")):
                    filas[inc["incidenceId"]] = inc
    d = pd.DataFrame(filas.values())
    a = d[d.incidenceType == "Accidente"].copy()
    a["startDate"] = pd.to_datetime(a.startDate, format="ISO8601", errors="coerce")
    a["road"] = a.road.str.strip()
    # la fuente repite algunos registros con identificadores consecutivos: mismo instante, lugar, tipo y sentido
    a = a.sort_values("incidenceId", key=lambda s: s.astype(int)).drop_duplicates(
        ["startDate", "road", "pkStart", "cause", "direction"])
    a.drop(columns=["incidenceType", "province"]).to_csv("datos_brutos/accidentes.csv", index=False)
    print(f"OK: {len(d)} incidencias, {len(a)} accidentes, páginas fallidas: {fallos}")


if __name__ == "__main__":
    main([int(x) for x in sys.argv[1:]] or [2023, 2024])
