"""Genera los datos de la página estática (web/datos.json), los CSV descargables de web/datos/ y, con sitio.py,
una página por carretera y los datos en formatos abiertos (web/carretera/, web/v1/, web/catalogo.jsonld).
No necesita red ni claves. Uso: python 3_generar_web.py"""
import json
import shutil
from pathlib import Path

import pandas as pd

import analisis
import sitio
from scipy.stats import chi2

from tools import (ANIOS, DATOS, DIAS, DIAS_ANIO, FIN, HUECOS, LLUVIA_HASTA, MIN_TASA, PERIODO, PERIODOS, _accidentes, _corredores, _lluvia, _lluvia_bandas,
                   _lluvia_causas, _cruces, _kilometros, _referencia, _tramos, _victimas, _victimas_km, SUMAS)

WEB = Path(__file__).parent / "web"
CARRETERAS_LLUVIA = ["", "N-1", "N-634", "GI-631"]


def victimas():
    """Víctimas del anuario por año y por km (solo los km con punto kilométrico oficial llevan coordenadas)."""
    v, k, en_registro = _victimas(), _victimas_km(), set(_accidentes().road)
    nulo = lambda x: None if x != x else x
    return {"anios": [int(v.anio.min()), int(v.anio.max())],
            "por_anio": [{"anio": int(a), **{c: int(s[c].sum()) for c in SUMAS}} for a, s in v.groupby("anio")],
            "km": [{"road": r.road, "km": int(r.km), "lat": nulo(r.lat), "lon": nulo(r.lon), "victimas": int(r.accidentes_victimas),
                    "fallecidas": int(r.fallecidas), "graves": int(r.heridas_graves), "leves": int(r.heridas_leves),
                    "registrados": int(r.registrados) if r.registrados == r.registrados else 0 if r.road in en_registro else None, "min": nulo(r.min_hospital)}
                   for r in k.sort_values(["graves_o_fallecidas", "accidentes_victimas"], ascending=False).itertuples()]}


def generar():
    a, t = _accidentes().dropna(subset=["road", "km"]), _tramos()
    carreteras = a["road"].value_counts().index.tolist()
    causas = sorted(a["cause"].dropna().unique())
    municipios = sorted(a["cityTown"].dropna().unique())
    hospitales = sorted(t["hospital"].unique())
    codigos = a.dropna(subset=["cityTown"]).drop_duplicates("cityTown").set_index("cityTown")["codigo_municipio"]
    nulo = lambda v: None if pd.isna(v) else v
    accidentes = [[carreteras.index(r.road), int(r.km), int(r.fecha[:4]), causas.index(r.cause),
                   round(r.latitude, 5), round(r.longitude, 5), nulo(r.precipitacion_mm),
                   -1 if pd.isna(r.cityTown) else municipios.index(r.cityTown)] for r in a.itertuples()]
    tramos = {f"{r.road}|{r.km}": [nulo(r.imd), hospitales.index(r.hospital), r.min_hospital, r.min_hospital_donostia]
              for r in t.itertuples()}
    # Límites exactos de Poisson para n casos: el IC95 de la tasa es poisson[n] / exposición
    n_max = int(a.groupby(["road", "km"]).size().max())
    poisson = [[0.0 if n == 0 else round(chi2.ppf(.025, 2 * n) / 2, 6), round(chi2.ppf(.975, 2 * (n + 1)) / 2, 6)]
               for n in range(n_max + 1)]
    lluvia = [r for r in (_lluvia(c) for c in CARRETERAS_LLUVIA) if isinstance(r, dict)]
    r2 = lambda filas: [{k: round(v, 2) if isinstance(v, float) else v for k, v in f.items()} for f in filas]
    momento = pd.to_datetime(_accidentes()["startDate"])
    horas = pd.crosstab(momento.dt.dayofweek, momento.dt.hour).reindex(index=range(7), columns=range(24), fill_value=0)
    return {
        "meta": {"accidentes": len(_accidentes()), "fin": FIN, "anios": ANIOS, "lluvia_hasta": LLUVIA_HASTA,
                 "actualizado": PERIODO["actualizado"], "min_tasa": MIN_TASA,
                 "por_anio": {int(k): int(v) for k, v in _accidentes()["fecha"].str[:4].value_counts().items()},
                 "dias": {"0": DIAS, **{str(k): v for k, v in DIAS_ANIO.items()}}, "huecos": HUECOS, "periodos": PERIODOS,
                 "referencia": _referencia(), "tramos": len(t), "tramos_con_imd": int(t["imd"].notna().sum()),
                 "sin_municipio": int(_accidentes()["cityTown"].isna().sum()),
                 "sin_lluvia": int(_accidentes()["precipitacion_mm"].isna().sum())},
        "carreteras": carreteras, "causas": causas, "municipios": municipios, "hospitales": hospitales,
        "codigos": {m: codigos[m] for m in municipios}, "accidentes": accidentes, "tramos": tramos,
        "poisson": poisson, "lluvia": lluvia,
        "lluvia_bandas": {"todas": r2(_lluvia_bandas()), "N-1": r2(_lluvia_bandas("N-1"))},
        "lluvia_causas": r2(_lluvia_causas()), "corredores": r2(_corredores()),
        "horas": [[int(v) for v in fila] for fila in horas.values], "cruces": _cruces(), "victimas": victimas(),
        "evolucion": analisis.evolucion(), "personas": analisis.personas(),
        "municipios_ficha": [{**m, "pagina": f"/municipio/{sitio.direccion(m['nombre'])}"} for m in analisis.municipios().values()]}


if __name__ == "__main__":
    (WEB / "datos").mkdir(parents=True, exist_ok=True)
    d = generar()
    (WEB / "datos.json").write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    for nombre in ("accidentes_gipuzkoa.csv", "lluvia_diaria_gipuzkoa.csv"):
        shutil.copy(DATOS / nombre, WEB / "datos" / nombre)
    # Los minutos al hospital derivan de OpenStreetMap (licencia ODbL): se publican en un fichero aparte
    t = _tramos()
    t[["road", "km", "imd", "tasa", "ic_inf", "ic_sup"]].to_csv(WEB / "datos" / "tramos_trafico_tasa.csv", index=False, lineterminator="\n")
    t[["road", "km", "hospital", "min_hospital", "km_hospital", "min_hospital_donostia"]].to_csv(
        WEB / "datos" / "tramos_minutos_hospital.csv", index=False, lineterminator="\n")
    # Los radares y las víctimas no se ofrecen como descarga: sus páginas no declaran una licencia abierta
    k, hospital = _kilometros(), ["hospital", "min_hospital", "min_hospital_donostia"]
    k.drop(columns=hospital + ["radar_kmh"]).to_csv(WEB / "datos" / "kilometros_ficha.csv", index=False, lineterminator="\n")
    k[["road", "km"] + hospital].to_csv(WEB / "datos" / "kilometros_minutos_hospital.csv", index=False, lineterminator="\n")
    print(f"Páginas y datos abiertos: {sitio.escribir(WEB)} ficheros")
    print(f"web/datos.json: {len(d['accidentes'])} accidentes, {len(d['tramos'])} tramos, "
          f"{(WEB / 'datos.json').stat().st_size // 1024} KB")
