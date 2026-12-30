"""Descarga el tráfico medido cada 30 minutos por las estaciones de la Diputación Foral de Gipuzkoa (Gipuzkoa Irekia,
CC BY 4.0, sin clave) y lo resume por estación, sentido, día y media hora en datos_brutos/trafico/.
Uso: python 4_descargar_trafico.py   (reanudable: no vuelve a bajar las semanas ya resumidas)"""
import io, os, re, sys, time, urllib.request
import numpy as np
import pandas as pd

INDICES = ["https://api.gipuzkoairekia.eus/dataset/recurso/1a24e13e-c053-4ba9-bd70-bb977856dc7c/descargar",   # 2023
           "https://api.gipuzkoairekia.eus/dataset/recurso/a611ff5c-e887-4126-bc97-8c43746f9d00/descargar",   # 2024
           "https://api.gipuzkoairekia.eus/dataset/recurso/661a103e-7e3d-48ae-b4df-7cde606a3e63/descargar",   # 2025
           "https://api.gipuzkoairekia.eus/dataset/recurso/1db318a1-ca10-42b0-a166-629847fcf9c9/descargar"]   # 2026
SIN_REGISTRO = ("20241216", "20250824")   # semanas enteras en las que la fuente de accidentes no registra nada
SALIDA = "datos_brutos/trafico"
COLUMNAS = ["fecha", "hora", "sistema", "etd", "detector", "v0_50", "v50_80", "v80_120", "v120", "vel", "ligeros",
            "pesados", "veh"]


def bajar(url, intentos=4):
    for i in range(intentos):
        try:
            with urllib.request.urlopen(url.replace("http://", "https://"), timeout=300) as r:
                return r.read()
        except Exception as e:
            if i == intentos - 1:
                raise
            time.sleep(5 * (i + 1))


def resumir(datos):
    d = pd.read_csv(io.BytesIO(datos), sep=";", encoding="latin1", decimal=",", usecols=range(13), names=COLUMNAS, header=0)
    m = d.etd.str.extract(r"\[\s*([^\]]+?)\s*\]\s*(\d+)-ETD.*?pk\s*(\d+(?:,\d+)?).*?pk\s*(\d+(?:,\d+)?)")
    pk = lambda s: pd.to_numeric(s.str.replace(",", "."))
    d["road"] = m[0].replace({"N-I": "N-1", "N-121-A": "N-121A"})
    d["estacion"] = pd.to_numeric(m[1])
    d["pk_ini"], d["pk_fin"] = np.minimum(pk(m[2]), pk(m[3])), np.maximum(pk(m[2]), pk(m[3]))
    # el detector es «carril sentido» (p. ej. «Lento LASARTE-ORIA»): el sentido es todo menos la primera palabra
    d["sentido"] = d.detector.str.split(n=1).str[1].fillna(d.detector)
    # la fuente etiqueta de 01:00 a 24:30: «24:xx» del día D es 00:xx del día siguiente; hay filas sueltas con horas imposibles
    h = d.hora.str[:2].astype(int)
    d = d[h <= 24].copy()
    t = pd.to_datetime(d.fecha) + pd.to_timedelta(d.hora.str[:2].astype(int), "h") + pd.to_timedelta(d.hora.str[3:5].astype(int), "m")
    d["fecha"], d["media_hora"] = t.dt.strftime("%Y-%m-%d"), t.dt.strftime("%H:%M")
    d["vel_veh"] = d.vel * d.veh
    return d.groupby(["road", "estacion", "pk_ini", "pk_fin", "sentido", "fecha", "media_hora"], as_index=False).agg(
        veh=("veh", "sum"), pesados=("pesados", "sum"), vel_veh=("vel_veh", "sum"), v0_50=("v0_50", "sum"),
        v120=("v120", "sum"), carriles=("detector", "nunique"))


def main():
    os.makedirs(SALIDA, exist_ok=True)
    semanas = {}
    for u in INDICES:
        for linea in bajar(u).decode("latin1").splitlines()[1:]:
            nombre, url = linea.split(";")[:2]
            if "(CSV)" in nombre and not SIN_REGISTRO[0] <= nombre[:8] <= SIN_REGISTRO[1]:
                semanas[nombre[:8]] = url
    for n, (semana, url) in enumerate(sorted(semanas.items()), 1):
        ruta = f"{SALIDA}/{semana}.parquet"
        if not os.path.exists(ruta):
            r = resumir(bajar(url))
            r.to_parquet(ruta + ".tmp", index=False)
            os.replace(ruta + ".tmp", ruta)
            time.sleep(1)
        print(f"{n}/{len(semanas)} {semana}", flush=True)


if __name__ == "__main__":
    main()
