"""Descarga las incidencias de tráfico (Open Data Euskadi, sin clave) y guarda los accidentes de Gipuzkoa.
La API devuelve el año entero en una sola llamada si se pide por posición y radio.
Uso: python 1_descargar_accidentes.py 2023 2024 2025 2026   (no vuelve a bajar un año ya guardado en datos_brutos/anual)"""
import json, os, sys, urllib.request
import pandas as pd

# 60 km alrededor del centro de Gipuzkoa: cubre todo el territorio; después se filtra por provincia
URL = "https://api.euskadi.eus/traffic/v1.0/incidences/byYear/{y}/byLocation/43.15/-2.17/60"
CAMPOS = ["incidenceId", "startDate", "cause", "incidenceLevel", "cityTown", "road", "pkStart", "direction",
          "latitude", "longitude"]
CACHE = "datos_brutos/anual"
OESTE = -2.65   # Gipuzkoa queda entera al este de esta longitud


def anio(y):
    ruta = f"{CACHE}/{y}.json"
    if not os.path.exists(ruta):
        with urllib.request.urlopen(URL.format(y=y), timeout=600) as r:
            datos = r.read()
        with open(ruta, "wb") as f:
            f.write(datos)
    d = json.load(open(ruta, encoding="utf-8"))
    if d["totalPages"] != 1:
        raise SystemExit(f"{y}: la API ha devuelto {d['totalPages']} páginas; se esperaba el año entero en una")
    return d["incidences"]


def accidentes(d):
    """Los accidentes de Gipuzkoa de una tabla de incidencias, sin repetidos."""
    a = d[(d.incidenceType == "Accidente") & (d.province.fillna("").str.strip().str.upper() == "GIPUZKOA")].copy()
    # la fuente marca como de Gipuzkoa algún accidente que está fuera (uno en 2026: N-634 km 101, en Bizkaia)
    la, lo = pd.to_numeric(a.latitude, errors="coerce"), pd.to_numeric(a.longitude, errors="coerce")
    a = a[~((lo < OESTE) & (la > 0))]
    a["startDate"] = pd.to_datetime(a.startDate, format="ISO8601", errors="coerce")
    a["road"] = a.road.str.strip()
    # la fuente repite algunos registros con identificadores consecutivos: mismo instante, lugar, tipo y sentido
    a = a.sort_values("incidenceId", key=lambda s: s.astype(int)).drop_duplicates(
        ["startDate", "road", "pkStart", "cause", "direction"])
    return a[CAMPOS]


def main(anios):
    os.makedirs(CACHE, exist_ok=True)
    d = pd.DataFrame([i for y in anios for i in anio(y)]).drop_duplicates("incidenceId")
    a = accidentes(d)
    a.to_csv("datos_brutos/accidentes.csv", index=False)
    print(f"OK: {len(d)} incidencias, {len(a)} accidentes de Gipuzkoa", a.startDate.dt.year.value_counts().sort_index().to_dict())


if __name__ == "__main__":
    main([int(x) for x in sys.argv[1:]] or [2023, 2024, 2025, 2026])
