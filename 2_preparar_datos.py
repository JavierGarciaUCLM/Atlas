"""Genera los CSV de datos/ a partir de datos_brutos/ y fuentes abiertas. No necesita ninguna clave.
Antes: python 1_descargar_accidentes.py     Uso: python 2_preparar_datos.py"""
import hashlib, io, json, os, re, time, urllib.request, zipfile
import xml.etree.ElementTree as ET
import numpy as np
import pandas as pd
from scipy.stats import chi2

from tools import DIAS, DIAS_ANIO, _observado

OD = "https://opendata.euskadi.eus/contenidos/ds_meteorologicos"
IMD_URL = "https://api.gipuzkoairekia.eus/dataset/recurso/7dca40ef-df71-4cec-84de-6bee97b230b6/descargar"
ESTACIONES = ["C017", "C023", "C026", "C028", "C029", "C043", "C058", "C077", "C078", "C080", "C0D1", "C0DC",
              "C0DD", "C0E9", "C0EC", "C0F0", "C0E7"]
HOSPITALES = [("Hospital Universitario Donostia", 43.2925689, -1.9688988),
              ("Hospital Bidasoa", 43.3421670, -1.8140919), ("Hospital Zumarraga", 43.0836702, -2.3128803),
              ("Hospital Mendaro", 43.2502911, -2.3852461), ("Hospital Alto Deba", 43.0631730, -2.4828394),
              ("Asunción Klinika (Tolosa, concertada)", 43.1410550, -2.0691082)]


def bajar(url, ruta=None):
    if ruta and os.path.exists(ruta):
        return open(ruta, "rb").read()
    with urllib.request.urlopen(url, timeout=600) as r:
        b = r.read()
    if ruta:
        open(ruta, "wb").write(b)
    return b


CAMPOS_METEO = {"Precip": "lluvia_mm", "Tem.Aire": "temp", "Vel.Max": "racha", "Irradia": "irradiacion"}


def meteo():
    """Lecturas de 10 minutos de todos los años. Se guardan en un parquet para no volver a leer los ficheros."""
    ruta = "datos_brutos/meteo_10min.parquet"
    if not os.path.exists(ruta):
        leer_meteo(DIAS_ANIO).to_parquet(ruta, index=False)
    return pd.read_parquet(ruta)


def leer_meteo(anios):
    """Lecturas de 10 minutos de Euskalmet (ficheros anuales) con la hora pasada de UTC a hora local."""
    hora = re.compile(r'<hora Hora="(\d+):(\d+)">(.*?)</hora>', re.S)
    valor = re.compile(r"<(Precip|Tem\.Aire|Vel\.Max|Irradia)[^>]*>(-?[\d.]+)<")
    filas = []
    for y in anios:
        z = zipfile.ZipFile(io.BytesIO(bajar(f"{OD}/met_stations_ds_{y}/opendata/{y}.zip", f"datos_brutos/meteo_{y}.zip")))
        for n in z.namelist():
            est = os.path.basename(n).split("_")[0]
            if est not in ESTACIONES or not n.endswith(".zip"):
                continue
            z2 = zipfile.ZipFile(io.BytesIO(z.read(n)))
            for x in z2.namelist():
                if not x.endswith(".xml"):
                    continue
                for dia in re.split(r"<dia ", z2.read(x).decode("latin1"))[1:]:
                    a, m, d = re.match(r'Dia="(\d+)-(\d+)-(\d+)"', dia).groups()
                    for h, minuto, cuerpo in hora.findall(dia):
                        v = {CAMPOS_METEO[k]: float(x) for k, x in valor.findall(cuerpo)}
                        filas.append((est, f"{a}-{int(m):02d}-{int(d):02d} {h}:{minuto}", v.get("lluvia_mm"), v.get("temp"),
                                      v.get("racha"), v.get("irradiacion")))
    d = pd.DataFrame(filas, columns=["estacion", "utc", "lluvia_mm", "temp", "racha", "irradiacion"])
    d = d.drop_duplicates(["estacion", "utc"])
    d.loc[d.lluvia_mm < 0, "lluvia_mm"] = None
    # Euskalmet publica en UTC (se ve en la irradiación: amanece a las 4:30 en junio); los accidentes van en hora local
    t = pd.to_datetime(d.pop("utc")).dt.tz_localize("UTC").dt.tz_convert("Europe/Madrid")
    d["fecha"], d["hora"] = t.dt.strftime("%Y-%m-%d"), t.dt.hour
    return d


def lluvia(m):
    """Lluvia por estación y día (hora local). El último día solo tiene la hora que pasa de UTC a local: no cuenta."""
    horas = m.groupby("fecha").hora.nunique()
    m = m[m.fecha <= horas[horas >= 23].index.max()]
    d = m.groupby(["estacion", "fecha"], as_index=False).lluvia_mm.agg(lambda s: round(s.sum(), 1) if s.notna().any() else None)
    return d.rename(columns={"lluvia_mm": "precipitacion_mm"}).sort_values(["estacion", "fecha"])


def horaria(m):
    """Meteorología por estación y hora local, con la lluvia de las 3 horas anteriores."""
    h = m.groupby(["estacion", "fecha", "hora"], as_index=False).agg(
        lluvia_hora_mm=("lluvia_mm", lambda s: s.sum(min_count=1)), temp=("temp", "mean"), racha=("racha", "max"),
        irradiacion=("irradiacion", "mean")).sort_values(["estacion", "fecha", "hora"])
    h["lluvia_3h_previas_mm"] = h.groupby("estacion").lluvia_hora_mm.transform(lambda s: s.shift(1).rolling(3, min_periods=3).sum())
    return h.round({"lluvia_hora_mm": 1, "lluvia_3h_previas_mm": 1, "temp": 1, "racha": 1, "irradiacion": 0})


def accidentes(a, ll, hor, est):
    """Añade a los accidentes el código de municipio, la estación más cercana, la lluvia y el estado de la calzada."""
    u = json.loads(bajar("https://api.euskadi.eus/udalmap/indicators/43"))
    cod = {m["name"]: m["id"] for m in u["municipalities"] if m["id"].startswith("20")}
    alias = {"Donostia-San Sebastián": "Donostia / San Sebastián", "Bidegoian": "Bidania-Goiatz"}
    a.insert(5, "codigo_municipio", a.cityTown.map(lambda x: cod.get(alias.get(x, x))))
    la1, lo1 = np.radians(a.latitude.values)[:, None], np.radians(a.longitude.values)[:, None]
    la2, lo2 = np.radians(est.latitude.values)[None, :], np.radians(est.longitude.values)[None, :]
    d = 6371 * 2 * np.arcsin(np.sqrt(np.sin((la2 - la1) / 2) ** 2
                                     + np.cos(la1) * np.cos(la2) * np.sin((lo2 - lo1) / 2) ** 2))
    a["estacion"], a["dist_estacion_km"] = est.estacion.values[d.argmin(1)], d.min(1).round(1)
    a["fecha"] = pd.to_datetime(a.startDate).dt.strftime("%Y-%m-%d")
    a = a[_observado(a.fecha)]   # fuera los registros sueltos de días sin registro general y los posteriores al cierre
    a["hora"] = pd.to_datetime(a.startDate).dt.hour
    a = a.merge(ll, on=["estacion", "fecha"], how="left").merge(
        hor[["estacion", "fecha", "hora", "lluvia_hora_mm", "lluvia_3h_previas_mm"]], on=["estacion", "fecha", "hora"], how="left")
    # estado de la calzada a la hora del accidente, según la estación más cercana
    a["calzada"] = np.select(
        [a.lluvia_hora_mm.isna() | a.lluvia_3h_previas_mm.isna(), a.lluvia_hora_mm > 0, a.lluvia_3h_previas_mm > 0],
        [None, "lloviendo", "mojada"], "seca")
    return a.drop(columns=["fecha", "hora"])


def tiempos(t):
    """Minutos por carretera (OSRM, turismo sin tráfico) a cada hospital."""
    hc = ";".join(f"{lo},{la}" for _, la, lo in HOSPITALES)
    nh, out = len(HOSPITALES), []
    for i in range(0, len(t), 80):
        ch = t.iloc[i:i + 80]
        n = len(ch)
        src = ";".join(f"{r.lon:.5f},{r.lat:.5f}" for r in ch.itertuples())
        url = (f"https://router.project-osrm.org/table/v1/driving/{src};{hc}?sources={';'.join(map(str, range(n)))}"
               f"&destinations={';'.join(map(str, range(n, n + nh)))}&annotations=duration,distance")
        cache = f"datos_brutos/osrm/{hashlib.md5(url.encode()).hexdigest()}.json"
        for k in range(5):
            try:
                j = json.loads(bajar(url, cache))
                break
            except Exception:
                if k == 4:
                    raise
                time.sleep(3 * (k + 1))
        for du, di in zip(j["durations"], j["distances"]):
            b = min(range(nh), key=lambda h: du[h] if du[h] is not None else 1e9)
            out.append((HOSPITALES[b][0], round(du[b] / 60, 1), round(di[b] / 1000, 1), round(du[0] / 60, 1)))
        time.sleep(1)
    t[["hospital", "min_hospital", "km_hospital", "min_hospital_donostia"]] = out
    return t


def imd():
    num = lambda s: float(s.replace(".", "").replace(",", "."))
    filas = []
    for l in bajar(IMD_URL, "datos_brutos/imd2024.csv").decode("latin1").splitlines():
        p = l.split(";")
        if len(p) >= 11 and re.match(r"^[A-Z]{1,3}-?\w", p[0]) and p[0] != "CARRETERA":
            try:
                filas.append((p[0].strip(), num(p[3]), num(p[4]), num(p[10])))
            except ValueError:
                pass
    d = pd.DataFrame(filas, columns=["road", "pki", "pkf", "imd"])
    d["road"] = d.road.replace({"N-I": "N-1", "N-121-A": "N-121A"})
    return d


def imd_km(d, road, km):
    """IMD ponderada por los metros de tramo de aforo que caen en el km."""
    ov = [(min(km + 1, r.pkf) - max(km, r.pki), r.imd) for r in d[d.road == road].itertuples()]
    ov = [(o, v) for o, v in ov if o > 0]
    L = sum(o for o, _ in ov)
    return sum(o * v for o, v in ov) / L if L >= 0.5 else np.nan


def tasas(t, dias):
    """Tasa por millón de vehículos-km de cada tramo, con su IC95 exacto de Poisson."""
    e = t.imd * dias / 1e6
    t["tasa"] = t.acc / e
    t["ic_inf"], t["ic_sup"] = chi2.ppf(.025, 2 * t.acc) / 2 / e, chi2.ppf(.975, 2 * (t.acc + 1)) / 2 / e
    return t


def main():
    os.makedirs("datos", exist_ok=True)
    os.makedirs("datos_brutos/osrm", exist_ok=True)
    est = pd.read_csv("estaciones_lluvia.csv")
    m = meteo()
    ll, hor = lluvia(m), horaria(m)
    hor.to_parquet("datos_brutos/meteo_horaria.parquet", index=False)
    a = accidentes(pd.read_csv("datos_brutos/accidentes.csv"), ll, hor, est)
    b = a.dropna(subset=["road", "pkStart"]).copy()
    b["km"] = b.pkStart.astype(float).astype(int)
    t = b.groupby(["road", "km"]).agg(acc=("incidenceId", "size"), lat=("latitude", "mean"),
                                      lon=("longitude", "mean")).reset_index()
    t, d = tiempos(t), imd()
    t["imd"] = [imd_km(d, r.road, r.km) for r in t.itertuples()]
    t = tasas(t, DIAS)
    ll.to_csv("datos/lluvia_diaria_gipuzkoa.csv", index=False)
    a.to_csv("datos/accidentes_gipuzkoa.csv", index=False)
    t.drop(columns=["acc", "lat", "lon"]).round(3).to_csv("datos/tramos_indicadores.csv", index=False)
    print(f"Accidentes: {len(a)} {a.startDate.str[:4].value_counts().to_dict()} | sin municipio: "
          f"{a.codigo_municipio.isna().sum()} | tramos: {len(t)}, con IMD: {t.imd.notna().sum()} | "
          f"mediana a estación: {a.dist_estacion_km.median()} km")


if __name__ == "__main__":
    main()
