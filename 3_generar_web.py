"""Genera los datos de la página estática: web/datos.json y los CSV descargables de web/datos/.
No necesita red ni claves. Uso: python 3_generar_web.py"""
import json
import shutil
from pathlib import Path

import pandas as pd
from scipy.stats import chi2

from tools import (DATOS, DIAS, DIAS_ANIO, FIN, HUECOS, MIN_TASA, PERIODOS, _accidentes, _corredores, _lluvia, _lluvia_bandas,
                   _lluvia_causas, _referencia, _tramos)

WEB = Path(__file__).parent / "web"
CARRETERAS_LLUVIA = ["", "N-1", "N-634", "GI-631"]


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
        "meta": {"accidentes": len(_accidentes()), "fin": FIN, "min_tasa": MIN_TASA,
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
        "horas": [[int(v) for v in fila] for fila in horas.values]}


if __name__ == "__main__":
    (WEB / "datos").mkdir(parents=True, exist_ok=True)
    d = generar()
    (WEB / "datos.json").write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    for f in DATOS.glob("*.csv"):
        if f.name != "tramos_indicadores.csv":
            shutil.copy(f, WEB / "datos" / f.name)
    # Los minutos al hospital derivan de OpenStreetMap (licencia ODbL): se publican en un fichero aparte
    t = _tramos()
    t[["road", "km", "imd", "tasa", "ic_inf", "ic_sup"]].to_csv(WEB / "datos" / "tramos_trafico_tasa.csv", index=False, lineterminator="\n")
    t[["road", "km", "hospital", "min_hospital", "km_hospital", "min_hospital_donostia"]].to_csv(
        WEB / "datos" / "tramos_minutos_hospital.csv", index=False, lineterminator="\n")
    (WEB / "datos" / "tramos_indicadores.csv").unlink(missing_ok=True)
    print(f"web/datos.json: {len(d['accidentes'])} accidentes, {len(d['tramos'])} tramos, "
          f"{(WEB / 'datos.json').stat().st_size // 1024} KB")
