"""Herramientas de ATLAS. Mismas que en el hackathon, sin depender de los módulos studio/ejecucion de la plataforma."""
import html
import re
import json
import os
import sqlite3
import time
import urllib.request
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
from langchain_core.tools import tool
from scipy.stats import chi2

DATOS = Path(os.environ.get("ATLAS_DATOS") or Path(__file__).parent / "datos")   # las pruebas usan una copia fija
RUTA_ACCIDENTES = DATOS / "accidentes_gipuzkoa.csv"
RUTA_LLUVIA = DATOS / "lluvia_diaria_gipuzkoa.csv"
RUTA_TRAMOS = DATOS / "tramos_indicadores.csv"
# Periodos con registro en la fuente. Entre el 12 dic 2024 y el 28 ago 2025 no hay incidencias de ningún tipo.
# Están en datos/periodo.json, que 8_actualizar.py pone al día.
PERIODO = json.loads((DATOS / "periodo.json").read_text(encoding="utf-8"))
PERIODOS = [tuple(p) for p in PERIODO["periodos"]]
FIN = PERIODOS[-1][1]
ANIOS = f"{PERIODOS[0][0][:4]}-{FIN[:4]}"
# Periodos en los que la fuente no registró ninguna incidencia en todo Euskadi (ni accidentes ni obras ni averías):
# no son días sin accidentes, son días sin registro, y no cuentan como días observados.
HUECOS = [tuple(h) for h in PERIODO["huecos"]]
LLUVIA_HASTA = PERIODO["lluvia_hasta"]
MESES = ("enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre").split()
MIN_TASA = 5          # con menos accidentes en el tramo no se calcula la tasa
CADUCIDAD_UDALMAP = 3600  # segundos que se reutiliza una respuesta de Udalmap
UDALMAP = "https://api.euskadi.eus/udalmap/indicators/"
TRAFICO = "https://api.euskadi.eus/traffic/v1.0/incidences"


def fecha_texto(f):
    return f"{int(f[8:])} de {MESES[int(f[5:7]) - 1]} de {f[:4]}"


def huecos_texto():
    """'del 11 al 23 de octubre de 2023, del 4 al 20 de junio de 2024 y ...'"""
    t = [f"el {fecha_texto(a)}" if a == b else f"del {int(a[8:])} al {fecha_texto(b)}" if a[:7] == b[:7]
         else f"del {fecha_texto(a)} al {fecha_texto(b)}" for a, b in HUECOS]
    return ", ".join(t[:-1]) + " y " + t[-1] if len(t) > 1 else "".join(t)


def _en_hueco(fechas):
    """Para una serie de fechas 'AAAA-MM-DD', cuáles caen en un periodo sin registro."""
    return sum((fechas >= ini) & (fechas <= fin) for ini, fin in HUECOS).astype(bool)


def _observado(fechas):
    """Para una serie de fechas 'AAAA-MM-DD', cuáles son días con registro: dentro de un periodo y fuera de los huecos."""
    return sum((fechas >= ini) & (fechas <= fin) for ini, fin in PERIODOS).astype(bool) & ~_en_hueco(fechas)


_dias = pd.Series(pd.date_range(PERIODOS[0][0], FIN).strftime("%Y-%m-%d"))
DIAS_ANIO = {int(y): int(n) for y, n in _dias[_observado(_dias)].str[:4].value_counts().sort_index().items()}
DIAS = sum(DIAS_ANIO.values())   # días observados en total


@lru_cache
def _accidentes():
    a = pd.read_csv(RUTA_ACCIDENTES)
    a["codigo_municipio"] = a["codigo_municipio"].astype("Int64").astype("string")
    a["cityTown"] = a["cityTown"].replace("Bidegoian", "Bidania-Goiatz")   # la fuente usa el nombre antiguo
    a["fecha"] = a["startDate"].str[:10]
    a["km"] = pd.to_numeric(a["pkStart"], errors="coerce").astype("float").apply(np.floor).astype("Int64")
    return a


@lru_cache
def _tramos():
    return pd.read_csv(RUTA_TRAMOS)


_udalmap = {}


def _indicador(indicator_id):
    """(nombre, {código: (municipio, valor, año)}) con el último año de un indicador de Udalmap.
    La respuesta se reutiliza durante CADUCIDAD_UDALMAP; si la API falla, se devuelve la última válida."""
    clave = str(indicator_id).strip()
    if not clave.isdigit():
        raise ValueError(f"el ID de indicador debe ser un número (p. ej. 43), no '{clave}'")
    previo = _udalmap.get(clave)
    if previo and time.time() - previo[0] < CADUCIDAD_UDALMAP:
        return previo[1]
    try:
        with urllib.request.urlopen(UDALMAP + clave, timeout=15) as r:
            data = json.loads(r.read())
    except Exception:
        if previo:
            return previo[1]
        raise
    valores = {}
    for m in data.get("municipalities", []):
        if m["id"].startswith("20") and m.get("years"):
            anios = m["years"][0]
            ultimo = max(anios)
            valores[m["id"]] = (m["name"], anios[ultimo], ultimo)
    _udalmap[clave] = (time.time(), (html.unescape(data["name"]), valores))
    return _udalmap[clave][1]


def _tasa(n, imd, dias=DIAS):
    """Accidentes por millón de vehículos-km en 1 km, con su IC95 exacto de Poisson: (tasa, inferior, superior)."""
    e = imd * dias / 1e6
    return n / e, chi2.ppf(.025, 2 * n) / 2 / e, chi2.ppf(.975, 2 * (n + 1)) / 2 / e


@tool
def consultar_accidentes(sql: str) -> str:
    """Consulta SQL (SQLite, solo SELECT) sobre los accidentes del registro (desde 2023). Úsala para recuentos y rankings.
    Tabla accidentes: incidenceId, startDate ('YYYY-MM-DD HH:MM:SS'), fecha, cause, incidenceLevel, cityTown,
    codigo_municipio, road, km (PK entero), pkStart, direction, latitude, longitude, estacion, precipitacion_mm (del día),
    lluvia_hora_mm (en la hora del accidente), calzada ('seca', 'mojada', 'lloviendo' o nulo).
    calzada no viene del parte del accidente: se deduce de la lluvia de la estación de Euskalmet más cercana en esa hora
    ('lloviendo') o en las 3 anteriores ('mojada'). Dilo así si la usas.
    Tabla tramos: road, km, hospital, min_hospital, min_hospital_donostia, imd, tasa, ic_inf, ic_sup.
    Tabla victimas (anuario oficial 2023-2025, otra fuente): road, km, anio, accidentes_victimas, fallecidas, heridas_graves,
    heridas_leves.
    Tabla kilometros (ficha física de cada km): road, km, lat, lon, longitud_m, tunel_m, puente_m, curvatura_grados_km,
    pendiente_media_pct, pendiente_max_pct, doble_calzada (0/1), rotonda (0/1), enlace (0/1), radar_kmh, imd, hospital,
    min_hospital, min_hospital_donostia.
    Hora: strftime('%H', startDate). Día de la semana: strftime('%w', startDate) (0 = domingo). Máx. 100 filas."""
    con = sqlite3.connect(":memory:")
    try:
        _accidentes().astype(object).where(_accidentes().notna(), None).to_sql("accidentes", con, index=False)
        _tramos().to_sql("tramos", con, index=False)
        _victimas().to_sql("victimas", con, index=False)
        _kilometros().to_sql("kilometros", con, index=False)
        con.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1_000_000)  # sin cadenas ni blobs gigantes en memoria
        permitidas = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}
        con.set_authorizer(lambda accion, *_: sqlite3.SQLITE_OK if accion in permitidas else sqlite3.SQLITE_DENY)
        limite = time.time() + 5
        con.set_progress_handler(lambda: time.time() > limite, 10000)
        cur = con.execute(sql)
        filas = cur.fetchmany(101)
        texto = "\t".join(c[0] for c in cur.description) + "\n" + "\n".join(
            "\t".join("" if v is None else str(v)[:200] for v in f) for f in filas[:100])
        nota = ("\nLímite: 'calzada' y la lluvia por hora no están en el registro del accidente; se deducen de la lluvia de la "
                "estación de Euskalmet más cercana en esa hora ('lloviendo') o en las 3 anteriores ('mojada')."
                if re.search(r"calzada|lluvia_hora|lluvia_3h", sql) else "")
        return texto + ("\n(hay más filas; se muestran 100)" if len(filas) > 100 else "") + nota + f"\nFuente: {TRAFICO}"
    except Exception as e:
        return f"ERROR en la consulta: {e}"
    finally:
        con.close()


@tool
def consultar_udalmap(indicator_id: str) -> str:
    """Consulta en vivo un indicador de Udalmap para los 88 municipios de Gipuzkoa.
    Devuelve TSV: municipio, código, valor, año (el último disponible)."""
    try:
        nombre, v = _indicador(indicator_id)
    except Exception as e:
        return f"ERROR Udalmap: {e}"
    return (f"Indicador: {nombre}\nFuente: {UDALMAP}{indicator_id}\nMunicipio\tCódigo\tValor\tAño\n"
            + "\n".join(f"{n}\t{c}\t{x}\t{a}" for c, (n, x, a) in v.items()))


@tool
def cruzar_accidentes_udalmap(indicator_id: str) -> str:
    """Cruza los accidentes del registro por municipio con un indicador de Udalmap.
    Devuelve TSV con los 88 municipios: Municipio, Código, Accidentes, Valor, Año, ordenado por nº de accidentes."""
    try:
        nombre, v = _indicador(indicator_id)
    except Exception as e:
        return f"ERROR Udalmap: {e}"
    a = _accidentes()
    n = a["codigo_municipio"].value_counts()
    filas = sorted(((m, c, int(n.get(c, 0)), x, y) for c, (m, x, y) in v.items()), key=lambda f: -f[2])
    sin_cruzar = sorted(set(n.index) - set(v))
    return (f"Indicador: {nombre}\nFuentes: {UDALMAP}{indicator_id} y {TRAFICO}\n"
            f"Accidentes {ANIOS} (gestión de tráfico; sin registro del 12 dic 2024 al 28 ago 2025). Sin municipio en origen: "
            f"{int(a['codigo_municipio'].isna().sum())}. Códigos sin cruzar: {sin_cruzar or 'ninguno'}\n"
            "Municipio\tCódigo\tAccidentes\tValor\tAño\n" + "\n".join("\t".join(map(str, f)) for f in filas))


@tool
def cruzar_indicadores_udalmap(indicator_ids: str) -> str:
    """Une varios indicadores de Udalmap por municipio (88 de Gipuzkoa).
    indicator_ids: IDs separados por comas, p. ej. "90,43,45,104".
    Devuelve TSV: Municipio, Código y una columna valor(año) por indicador, ordenado por el primero."""
    ids = [i.strip() for i in indicator_ids.split(",") if i.strip()][:8]
    try:
        inds = [(i, *_indicador(i)) for i in ids]
    except Exception as e:
        return f"ERROR Udalmap: {e}"
    if not inds:
        return "Indica al menos un ID de indicador."
    filas = []
    for c in sorted(set().union(*(v for _, _, v in inds))):
        municipio = next(v[c][0] for _, _, v in inds if c in v)
        celdas = [f"{v[c][1]} ({v[c][2]})" if c in v else "sin dato" for _, _, v in inds]
        filas.append((float(inds[0][2].get(c, (None, "-inf"))[1]), [municipio, c] + celdas))
    filas.sort(key=lambda f: -f[0])
    return ("\n".join(f"[{i}] {n} — Fuente: {UDALMAP}{i}" for i, n, _ in inds) + "\nMunicipio\tCódigo\t"
            + "\t".join(f"[{i}]" for i in ids) + "\n" + "\n".join("\t".join(f[1]) for f in filas))


def _lluvia(carretera="", umbral_mm=1.0, municipio=""):
    """Cálculo de comparar_lluvia_accidentes. Devuelve un dict con las cifras o un str si no se puede comparar."""
    ll, acc = pd.read_csv(RUTA_LLUVIA), _accidentes()
    ll = ll[_observado(ll["fecha"])].dropna()
    if carretera:
        acc = acc[acc["road"] == carretera]
        if acc.empty:
            return f"No hay accidentes en la carretera {carretera}."
    if municipio:
        acc = acc[acc["cityTown"] == municipio]
    ll = ll[ll["estacion"].isin(acc["estacion"].unique())]
    n = acc.groupby(["estacion", "fecha"]).size().rename("n").reset_index()
    t = ll.merge(n, on=["estacion", "fecha"], how="left").fillna({"n": 0})
    t["lluvia"] = t["precipitacion_mm"] >= umbral_mm
    g = t.groupby("lluvia").agg(dias=("n", "size"), accidentes=("n", "sum"))
    if len(g) < 2 or not g["accidentes"].all():
        return "Con ese filtro no hay accidentes suficientes en días con y sin lluvia para compararlos."
    tasa = g["accidentes"] / g["dias"]
    por = t.groupby(["fecha", "lluvia"]).agg(a=("n", "sum"), d=("n", "size")).unstack(fill_value=0)
    A, D = por["a"].values, por["d"].values
    i = np.random.default_rng(0).integers(0, len(A), (1000, len(A)))
    s, dd = A[i].sum(1), D[i].sum(1)
    with np.errstate(divide="ignore", invalid="ignore"):
        rs = (s[:, 1] / dd[:, 1]) / (s[:, 0] / dd[:, 0])
    lo, hi = np.nanpercentile(rs, [2.5, 97.5])
    num = den = 0.0
    for _, m in t.groupby(t["fecha"].str[5:7]):
        a, da = m[m.lluvia].n.sum(), m.lluvia.sum()
        b, db = m[~m.lluvia].n.sum(), (~m.lluvia).sum()
        num += a * db / (da + db)
        den += b * da / (da + db)
    # Comprobación emparejada: cada día-estación con lluvia frente a los días secos de la misma estación y el mismo
    # día de la semana, 7 o 14 días antes o después. Compensa la estación del año y el día de la semana.
    s = t.assign(d=pd.to_datetime(t["fecha"])).set_index(["estacion", "d"])
    con = s[s["lluvia"]].reset_index()
    ctrl = pd.concat([con[["estacion", "d"]].assign(k=k, dc=con["d"] + pd.Timedelta(days=k)) for k in (-14, -7, 7, 14)])
    ctrl = ctrl.merge(s.reset_index()[["estacion", "d", "n", "lluvia"]].rename(columns={"d": "dc", "n": "nc"}),
                      on=["estacion", "dc"])
    ctrl = ctrl[~ctrl["lluvia"]].groupby(["estacion", "d"])["nc"].mean().rename("control").reset_index()
    pares = con.merge(ctrl, on=["estacion", "d"])
    emparejada = float(pares["n"].sum() / pares["control"].sum()) if len(pares) and pares["control"].sum() else None
    return {"carretera": carretera, "umbral_mm": umbral_mm, "accidentes": int(g["accidentes"].sum()),
            "emparejada": emparejada, "pares": int(len(pares)),
            "dias_lluvia": int(g.loc[True, "dias"]), "acc_lluvia": int(g.loc[True, "accidentes"]),
            "tasa_lluvia": float(tasa[True]), "dias_seco": int(g.loc[False, "dias"]),
            "acc_seco": int(g.loc[False, "accidentes"]), "tasa_seco": float(tasa[False]),
            "razon": float(tasa[True] / tasa[False]), "ic_inf": float(lo), "ic_sup": float(hi),
            "ajustada": float(num / den) if den else None}


BANDAS_LLUVIA = [(0, 0.1, "Sin lluvia"), (0.1, 1, "Menos de 1 mm"), (1, 5, "De 1 a 5 mm"), (5, 10, "De 5 a 10 mm"),
                 (10, 20, "De 10 a 20 mm"), (20, float("inf"), "20 mm o más")]


def _dias_estacion(carretera=""):
    """Tabla estación-día (sin los días sin registro) con su lluvia y sus accidentes, y los accidentes usados."""
    ll, acc = pd.read_csv(RUTA_LLUVIA), _accidentes()
    ll = ll[_observado(ll["fecha"])].dropna()
    if carretera:
        acc = acc[acc["road"] == carretera]
    ll = ll[ll["estacion"].isin(acc["estacion"].unique())]
    return ll, acc


def _razon_ic(t, grupo, base):
    """Razón de accidentes por estación-día entre dos grupos de días, con IC95 por remuestreo de fechas."""
    por = t.groupby("fecha").agg(a1=("n", lambda s: s[grupo.loc[s.index]].sum()), d1=("n", lambda s: grupo.loc[s.index].sum()),
                                 a0=("n", lambda s: s[base.loc[s.index]].sum()), d0=("n", lambda s: base.loc[s.index].sum()))
    A = por.values
    tot = A.sum(0)
    if not (tot[0] and tot[2] and tot[1] and tot[3]):
        return None
    i = np.random.default_rng(0).integers(0, len(A), (1000, len(A)))
    s = A[i].sum(1)
    with np.errstate(divide="ignore", invalid="ignore"):
        rs = (s[:, 0] / s[:, 1]) / (s[:, 2] / s[:, 3])
    lo, hi = np.nanpercentile(rs, [2.5, 97.5])
    return {"acc": int(tot[0]), "dias": int(tot[1]), "razon": float((tot[0] / tot[1]) / (tot[2] / tot[3])),
            "ic_inf": float(lo), "ic_sup": float(hi)}


def _lluvia_bandas(carretera=""):
    """Accidentes por estación-día según la lluvia del día, en bandas, frente a los días sin lluvia."""
    ll, acc = _dias_estacion(carretera)
    n = acc.groupby(["estacion", "fecha"]).size().rename("n").reset_index()
    t = ll.merge(n, on=["estacion", "fecha"], how="left").fillna({"n": 0}).reset_index(drop=True)
    base = t["precipitacion_mm"] < BANDAS_LLUVIA[0][1]
    filas = [{"banda": BANDAS_LLUVIA[0][2], "acc": int(t.loc[base, "n"].sum()), "dias": int(base.sum()),
              "razon": 1.0, "ic_inf": None, "ic_sup": None}]
    for lo, hi, nombre in BANDAS_LLUVIA[1:]:
        r = _razon_ic(t, (t["precipitacion_mm"] >= lo) & (t["precipitacion_mm"] < hi), base)
        if r:
            filas.append({"banda": nombre, **r})
    return filas


def _lluvia_causas(umbral_mm=1.0, minimo=40):
    """Razón lluvia/seco por tipo de accidente, para los tipos con al menos `minimo` accidentes."""
    ll, acc = _dias_estacion()
    filas = []
    for causa, g in acc.dropna(subset=["precipitacion_mm"]).groupby("cause"):
        if len(g) < minimo:
            continue
        n = g.groupby(["estacion", "fecha"]).size().rename("n").reset_index()
        t = ll.merge(n, on=["estacion", "fecha"], how="left").fillna({"n": 0}).reset_index(drop=True)
        r = _razon_ic(t, t["precipitacion_mm"] >= umbral_mm, t["precipitacion_mm"] < umbral_mm)
        if r:
            filas.append({"causa": causa, "accidentes": int(len(g)), **r})
    return sorted(filas, key=lambda f: -f["razon"])


@lru_cache
def _referencia():
    """Tasa conjunta de los tramos con dato de tráfico, por tercil de IMD: la referencia de «vías con tráfico parecido».
    Solo entran los km con algún accidente, así que la referencia queda algo alta y «por encima» es prudente."""
    t = _tramos().dropna(subset=["imd"]).copy()
    n = _accidentes().dropna(subset=["road", "km"]).groupby(["road", "km"]).size()
    t["n"] = [int(n.get((r.road, r.km), 0)) for r in t.itertuples()]
    cortes = [float(x) for x in t["imd"].quantile([1 / 3, 2 / 3]).round()]
    t["banda"] = np.searchsorted(cortes, t["imd"], side="right")
    tasas = [float(g["n"].sum() / (g["imd"].sum() * DIAS / 1e6)) for _, g in t.groupby("banda")]
    return {"cortes": cortes, "tasas": [round(x, 3) for x in tasas]}


def _clase(imd, ic):
    """«alta», «baja» o «no_concluyente»: el IC95 del tramo frente a la tasa de las vías con tráfico parecido."""
    ref = _referencia()
    r = ref["tasas"][int(np.searchsorted(ref["cortes"], imd, side="right"))]
    return "alta" if ic[0] > r else "baja" if ic[1] < r else "no_concluyente"


CLASES = {"alta": "por encima", "baja": "por debajo", "no_concluyente": "no se distingue"}


def _corredores(minimo=MIN_TASA):
    """Kilómetros seguidos de una carretera, cada uno con al menos `minimo` accidentes y con el mismo dato de tráfico
    (el mismo tramo de aforo). Solo los de 2 km o más. Al sumar kilómetros el intervalo de la tasa se estrecha."""
    n = _accidentes().dropna(subset=["road", "km"]).groupby(["road", "km"]).size()
    ind, filas = _tramos().set_index(["road", "km"]), []
    for road in n.index.get_level_values(0).unique():
        grupo = []
        for k in sorted(int(k) for k in n[road][n[road] >= minimo].index) + [None]:
            imd = None if k is None else ind.loc[(road, k), "imd"]
            if grupo and (k is None or k != grupo[-1] + 1 or pd.isna(imd) or imd != ind.loc[(road, grupo[-1]), "imd"]):
                if len(grupo) >= 2:
                    i = ind.loc[[(road, g) for g in grupo]]
                    acc = int(sum(n[(road, g)] for g in grupo))
                    tasa, *ic = (round(float(x), 2) for x in _tasa(acc, i["imd"].sum(), DIAS))
                    filas.append({"road": road, "km_ini": grupo[0], "km_fin": grupo[-1], "km": len(grupo), "n": acc,
                                  "imd": int(round(i["imd"].iloc[0])), "tasa": tasa, "ic": ic,
                                  "clase": _clase(i["imd"].iloc[0], ic),
                                  "min_min": float(i["min_hospital"].min()), "min_max": float(i["min_hospital"].max())})
                grupo = []
            if k is not None and not pd.isna(imd):
                grupo.append(k)
    return sorted(filas, key=lambda f: -f["tasa"])


@tool
def comparar_lluvia_accidentes(carretera: str = "", umbral_mm: float = 1.0) -> str:
    """Compara accidentes por estación-día en días con lluvia (>= umbral_mm) y sin lluvia, desde 2023. Cada accidente se asigna a la estación de Euskalmet más cercana.
    carretera: p. ej. "N-1"; vacío = todas. Devuelve tasas, razón lluvia/seco, IC95 bootstrap por días
    , la razón ajustada por mes (estacionalidad) y la razón emparejada por día de la semana."""
    r = _lluvia(carretera, umbral_mm)
    if isinstance(r, str):
        return r
    ajustada = "no calculable" if r["ajustada"] is None else f"{r['ajustada']:.2f}"
    fila = lambda k: f"{r['dias_' + k]}, accidentes: {r['acc_' + k]}, tasa: {r['tasa_' + k]:.3f}"
    return (f"Ámbito: {carretera or 'todas las carreteras'} · umbral lluvia: {umbral_mm} mm/día · "
            f"accidentes analizados: {r['accidentes']}\n"
            f"Días-estación con lluvia: {fila('lluvia')}\nDías-estación sin lluvia: {fila('seco')}\n"
            f"Razón lluvia/seco: {r['razon']:.2f} (IC95 bootstrap por días: {r['ic_inf']:.2f}-{r['ic_sup']:.2f}); "
            f"ajustada por mes: {ajustada}; emparejada (mismo día de la semana y estación, ±7 o ±14 días): "
            f"{'no calculable' if r['emparejada'] is None else format(r['emparejada'], '.2f')}\n"
            "Por lluvia del día, veces frente a días sin lluvia: "
            + "; ".join(f"{b['banda'].lower()} {b['razon']:.2f}" for b in _lluvia_bandas(carretera)[1:]) + ".\n"
            f"Días sin registro en la fuente ({huecos_texto()}) excluidos. "
            f"Hay lluvia hasta el {fecha_texto(LLUVIA_HASTA)}: los accidentes posteriores no entran.\n"
            f"Fuentes: Euskalmet (lecturas de estaciones, Open Data Euskadi) y {TRAFICO}. "
            "Asociación, no causalidad; no controla por volumen de tráfico.")


@tool
def priorizar_tramos(min_accidentes: int = 5, orden: str = "criterios", carretera: str = "",
                     umbral_lluvia_mm: float = 1.0) -> str:
    """Prioriza tramos de 1 km de carretera cruzando cuatro criterios, sin pesos:
    (1) accidentes totales, (2) accidentes en días con lluvia >= umbral_lluvia_mm,
    (3) minutos por carretera al hospital con urgencias más cercano (ruta OSRM, turismo sin tráfico) y
    (4) tasa de accidentes por millón de vehículos-km (IMD 2024 de la Diputación Foral de Gipuzkoa).
    También muestra los minutos al Hospital Universitario Donostia (referencia terciaria).
    Marca en qué criterios cada tramo está en el 25 % superior de los tramos con >= min_accidentes.
    orden: "criterios" (nº de criterios cumplidos), "accidentes", "lluvia", "hospital" o "tasa".
    carretera: p. ej. "N-1"; vacío = todas."""
    if orden == "tasa":
        min_accidentes = max(min_accidentes, MIN_TASA)  # con menos casos la tasa no es informativa
    t = _accidentes().dropna(subset=["road", "km"]).groupby(["road", "km"]).agg(
        accidentes=("incidenceId", "size"),
        con_lluvia=("precipitacion_mm", lambda s: int((s >= umbral_lluvia_mm).sum())),
        municipio=("cityTown", lambda s: s.mode().iloc[0] if s.notna().any() else "sin dato"),
    ).reset_index().merge(_tramos(), on=["road", "km"], how="left")
    t = t[t["accidentes"] >= min_accidentes].copy()
    if t.empty:
        return f"Ningún tramo tiene {min_accidentes} o más accidentes."
    criterios = {"A": "accidentes", "L": "con_lluvia", "H": "min_hospital", "R": "tasa"}
    u = {c: t[c].quantile(0.75) for c in criterios.values()}
    t["marca"] = ["".join(k for k, c in criterios.items() if getattr(r, c) >= u[c]) for r in t.itertuples()]
    t["criterios"] = t["marca"].str.len()
    if carretera:
        t = t[t["road"] == carretera]
        if t.empty:
            return f"No hay tramos de {carretera} con {min_accidentes} o más accidentes."
    claves = {"criterios": ["criterios", "accidentes"], "accidentes": ["accidentes"],
              "lluvia": ["con_lluvia"], "hospital": ["min_hospital"], "tasa": ["tasa"]}
    t = t.sort_values(claves.get(orden, claves["criterios"]), ascending=False, na_position="last")
    filas = "\n".join(
        f"{r.road}\tkm {r.km}\t{r.municipio}\t{r.accidentes}\t{r.con_lluvia}\t{r.min_hospital}\t{r.hospital}\t"
        f"{r.min_hospital_donostia}\t"
        + ("sin IMD" if pd.isna(r.tasa) else f"{r.tasa:.2f} ({r.ic_inf:.2f}-{r.ic_sup:.2f})")
        + f"\t{r.criterios}\t{r.marca or '-'}" for r in t.head(15).itertuples())
    return (f"Tramos con {min_accidentes}+ accidentes: {len(t)}{' en ' + carretera if carretera else ''}. "
            f"Orden: {orden}. Criterio = estar en el 25 % superior (A: ≥{u['accidentes']:.0f} accidentes; "
            f"L: ≥{u['con_lluvia']:.0f} con lluvia ≥{umbral_lluvia_mm} mm; H: ≥{u['min_hospital']:.1f} min al hospital; "
            f"R: tasa ≥{u['tasa']:.2f} accidentes por millón de vehículos-km).\n"
            "Carretera\tPK\tMunicipio de la vía\tAccidentes\tCon lluvia\tMin. hospital\tHospital más cercano\t"
            "Min. H. Donostia (referencia terciaria)\tTasa por millón veh-km (IC95)\tCriterios\tCuáles\n" + filas + "\n"
            f"Fuentes: {TRAFICO} ({ANIOS}, sin registro del 12 dic 2024 al 28 ago 2025); Euskalmet (lluvia diaria, estación más cercana); "
            "tiempos por carretera con OSRM (OpenStreetMap) al centro con urgencias más cercano: hospitales de "
            "Osakidetza (Donostia, Bidasoa, Zumarraga, Mendaro, Alto Deba) y Asunción Klinika (Tolosa, privada "
            f"concertada). Tasa: accidentes / (IMD 2024 × {DIAS} días observados × 1 km), con IMD de las estaciones de aforo de la "
            "Diputación Foral de Gipuzkoa; la IMD de una estación se aplica a todo su tramo y no la hay para todos. "
            "Límites: tiempo de turismo sin tráfico, no de ambulancia; mide el traslado al hospital, no la llegada de "
            "la ambulancia. Sin pesos: la priorización final la decide la persona.")


NOMBRES = {"accidentes": "Accidentes por tramo", "trafico": "Vehículos al día (IMD 2024)",
           "tasa": "Accidentes por millón de vehículos-km"}
SCRIPT = """
const m = L.map('m');
const esri = 'https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/';
L.tileLayer(esri + 'World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}', {maxZoom: 16, attribution: 'Tiles &copy; Esri'}).addTo(m);
L.tileLayer(esri + 'World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}', {maxZoom: 16}).addTo(m);
const max = Math.max(...T.map(t => t.v)), min = Math.min(...T.map(t => t.v));
function color(v) {
  const f = max === min ? 1 : Math.log(v / min) / Math.log(max / min);
  return `rgb(${Math.round(255 - 75 * f)},${Math.round(210 * (1 - f))},0)`;
}
const fmt = v => v.toLocaleString('es-ES');
T.forEach(t => L.circleMarker([t.lat, t.lon], {
  radius: 5 + 20 * t.v / max, color: color(t.v), fillColor: color(t.v), fillOpacity: 0.75, weight: 1
}).bindPopup(`<b>${t.road} km ${t.km}</b><br>${t.n} accidentes<br>${t.causas}<br>
Municipio: ${t.municipio}<br>IMD 2024: ${t.imd === null ? 'sin dato' : fmt(t.imd) + ' veh/día'}<br>
Tasa: ${t.tasa === null ? t.sin_tasa : fmt(t.tasa) + ' por millón veh-km (IC95 ' + fmt(t.ic[0]) + '-' + fmt(t.ic[1]) + ')'}<br>
Hospital más cercano: ${t.hosp}`).addTo(m));
const leyenda = L.control({position: 'bottomright'});
leyenda.onAdd = () => {
  const d = L.DomUtil.create('div');
  d.style.cssText = 'background:#fff;padding:6px 10px;border-radius:6px;font-size:12px';
  d.innerHTML = `<b>${NOMBRE}</b> (escala log.)<div style="width:170px;height:10px;margin:4px 0;`
    + `background:linear-gradient(to right,${color(min)},${color(max)})"></div>`
    + `<div style="display:flex;justify-content:space-between"><span>${fmt(min)}</span><span>${fmt(max)}</span></div>`;
  return d;
};
leyenda.addTo(m);
m.fitBounds(L.latLngBounds(T.map(t => [t.lat, t.lon])), {padding: [20, 20], maxZoom: 13});
"""


def generar_mapa(min_accidentes=5, carretera="", causa="", anio=0, lluvia_min_mm=-1, color_por="accidentes"):
    """Devuelve (texto, html). html es None si no hay nada que dibujar."""
    if color_por not in NOMBRES:
        return 'color_por debe ser "accidentes", "trafico" o "tasa".', None
    if color_por == "tasa" and lluvia_min_mm >= 0:
        return ("No se puede calcular la tasa solo para días de lluvia: la IMD es una media anual y no hay tráfico "
                "por día. Usa color_por='accidentes' con ese filtro."), None
    aviso = ""
    if color_por == "tasa" and min_accidentes < MIN_TASA:
        min_accidentes = MIN_TASA
        aviso = f" El mínimo se ha subido a {MIN_TASA}: con menos accidentes la tasa no se calcula."
    acc, filtros = _accidentes().dropna(subset=["road", "km"]), []
    if carretera:
        acc = acc[acc["road"] == carretera]
        filtros.append(f"carretera {carretera}")
    if causa:
        acc = acc[acc["cause"].str.lower() == causa.lower()]
        filtros.append(f"causa {causa}")
    if anio:
        acc = acc[acc["fecha"].str.startswith(str(anio))]
        filtros.append(f"año {anio}")
    if lluvia_min_mm >= 0:
        acc = acc[acc["precipitacion_mm"] >= lluvia_min_mm]
        filtros.append(f"días con ≥{lluvia_min_mm} mm de lluvia")
    desc = ", ".join(filtros) or "sin filtros"
    if acc.empty:
        causas = ", ".join(sorted(_accidentes()["cause"].dropna().unique()))
        return f"No hay accidentes con estos filtros ({desc}). Causas disponibles: {causas}.", None
    # Con filtro de año, la exposición es solo la de ese año
    dias = DIAS_ANIO.get(anio, DIAS)
    ind, tramos = _tramos().set_index(["road", "km"]), []
    for (road, km), g in acc.groupby(["road", "km"]):
        if len(g) < min_accidentes:
            continue
        i = ind.loc[(road, km)] if (road, km) in ind.index else None
        imd = None if i is None or pd.isna(i["imd"]) else int(round(i["imd"]))
        tasa = ic = sin_tasa = None
        if imd is None:
            sin_tasa = "sin IMD"
        elif lluvia_min_mm >= 0:
            sin_tasa = "no se calcula con filtro de lluvia"
        elif len(g) < MIN_TASA:
            sin_tasa = f"no se calcula con menos de {MIN_TASA} accidentes"
        else:
            tasa, *ic = (round(x, 2) for x in _tasa(len(g), i["imd"], dias))
        v = {"accidentes": len(g), "trafico": imd, "tasa": tasa}[color_por]
        clase = None if tasa is None else _clase(i["imd"], ic)
        if v is None:
            continue
        tramos.append({
            "road": road, "km": int(km), "n": len(g), "v": v, "imd": imd, "tasa": tasa, "ic": ic, "sin_tasa": sin_tasa,
            "clase": clase, "lat": round(g["latitude"].mean(), 5), "lon": round(g["longitude"].mean(), 5),
            "causas": ", ".join(f"{c}: {n}" for c, n in g["cause"].value_counts().items()),
            "municipio": g["cityTown"].mode().iloc[0] if g["cityTown"].notna().any() else "sin dato",
            "hosp": "sin dato" if i is None else f"{i['min_hospital']} min ({i['hospital']})"})
    if not tramos:
        return (f"Ningún tramo de 1 km tiene {min_accidentes} o más accidentes con dato para '{color_por}' "
                f"({desc}; {len(acc)} accidentes en total)."), None
    tramos.sort(key=lambda t: -t["v"])
    js = lambda x: json.dumps(x, ensure_ascii=False).replace("</", "<\\/")
    cdn = "https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min"
    pagina = (
        '<!DOCTYPE html><html lang="es"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1"><title>ATLAS</title>'
        f'<link rel="stylesheet" href="{cdn}.css"><script src="{cdn}.js"></script>'
        '<style>html,body{height:100%;margin:0;font-family:sans-serif}body{display:flex;flex-direction:column}'
        '#t{padding:8px 12px;font-size:13px;background:#fff;color:#222}#m{flex:1;background:#eef1f3}</style></head><body>'
        f'<div id="t"><b>Tramos de 1 km con {min_accidentes}+ accidentes ({ANIOS})</b><br>'
        f'Color: {NOMBRES[color_por]}. Filtros: {html.escape(desc)}<br>'
        'Fuente: incidencias de tráfico de Euskadi (no es el total de accidentes; sin registro del 12 dic 2024 al 28 ago 2025); '
        'IMD 2024 de la Diputación Foral de Gipuzkoa. El municipio es el de la vía.</div><div id="m"></div>'
        f'<script>const T = {js(tramos)};const NOMBRE = {js(NOMBRES[color_por])};{SCRIPT}</script></body></html>')
    texto = (
        f"Mapa generado; la persona lo abre con el botón «Ver este mapa» que aparece bajo tu respuesta: {len(tramos)} tramos con {min_accidentes}+ accidentes, "
        f"coloreados por {NOMBRES[color_por]}. Filtros: {desc}. Accidentes tras filtrar: {len(acc)}, de los que "
        f"{sum(t['n'] for t in tramos)} están en los tramos mostrados.{aviso}\n"
        f"Fuentes: {TRAFICO} ({ANIOS}, sin registro del 12 dic 2024 al 28 ago 2025); IMD 2024 de las estaciones de aforo de la Diputación "
        "Foral de Gipuzkoa; tiempos OSRM. Última columna: el IC95 del tramo frente a la tasa conjunta de los tramos con "
        "tráfico parecido (tercil de IMD); con más de cien tramos, unos pocos saldrán «por encima» o «por debajo» por azar.\n"
        "Carretera\tPK\tMunicipio\tAccidentes\tIMD (veh/día)\tTasa por millón veh-km (IC95)\tFrente a tráfico parecido\n"
        + "\n".join(f"{t['road']}\tkm {t['km']}\t{t['municipio']}\t{t['n']}\t{t['imd'] or 'sin dato'}\t"
                    + (t["sin_tasa"] if t["tasa"] is None else f"{t['tasa']:.2f} ({t['ic'][0]:.2f}-{t['ic'][1]:.2f})")
                    + "\t" + (CLASES[t["clase"]] if t["clase"] else "-")
                    for t in tramos[:15]))
    return texto, pagina


@tool(response_format="content_and_artifact")
def mapa_puntos_calientes(min_accidentes: int = 5, carretera: str = "", causa: str = "", anio: int = 0,
                          lluvia_min_mm: float = -1, color_por: str = "accidentes"):
    """Genera un mapa de tramos de 1 km de carretera con al menos min_accidentes accidentes en el registro
    y devuelve el ranking de tramos.
    Filtros opcionales: carretera (p. ej. "N-1"), causa (p. ej. "Alcance", "Salida", "Atropello"),
    anio (desde 2023; 0 = todos), lluvia_min_mm (solo accidentes en días con al menos esa lluvia
    en la estación de Euskalmet más cercana; -1 = sin filtro).
    color_por: "accidentes" (nº de accidentes), "trafico" (IMD 2024, vehículos/día) o "tasa"
    (accidentes por millón de vehículos-km, con IC95). Con "trafico" o "tasa" solo salen tramos con IMD.
    La tasa exige al menos 5 accidentes en el tramo y no se calcula con filtro de lluvia."""
    return generar_mapa(min_accidentes, carretera, causa, anio, lluvia_min_mm, color_por)


RUTA_VICTIMAS = DATOS / "victimas_gipuzkoa.csv"
ANUARIO = "https://www.trafikoa.euskadi.eus/anuario-estadistico-de-accidentes-de-trafico/webtraf00-content/es/"
SUMAS = ["accidentes_victimas", "fallecidas", "heridas_graves", "heridas_leves"]


@lru_cache
def _victimas():
    return pd.read_csv(RUTA_VICTIMAS)


@lru_cache
def _kilometros():
    return pd.read_csv(DATOS / "kilometros.csv")


def _victimas_km(carretera=""):
    """Víctimas de 2023 a 2025 sumadas por km, con los accidentes del registro y los minutos al hospital si el km los tiene."""
    v = _victimas()
    if carretera:
        v = v[v.road.str.upper() == carretera.upper()]
    k = v.groupby(["road", "km"], as_index=False)[SUMAS].sum()
    k["graves_o_fallecidas"] = k.fallecidas + k.heridas_graves
    reg = _accidentes().dropna(subset=["km"]).groupby(["road", "km"]).size().rename("registrados").reset_index()
    return k.merge(reg, on=["road", "km"], how="left").merge(_kilometros()[["road", "km", "lat", "lon", "min_hospital", "hospital"]], on=["road", "km"], how="left")


def texto_victimas(carretera="", filas=10):
    v = _victimas()
    anios = f"{v.anio.min()}-{v.anio.max()}"
    k = _victimas_km(carretera)
    if k.empty:
        return f"El anuario no recoge accidentes con víctimas en la carretera '{carretera}' en {anios}. Revisa el nombre (p. ej. N-1, AP-8, GI-636)."
    cab = (f"Accidentes con víctimas en {'la ' + carretera.upper() if carretera else 'las carreteras de Gipuzkoa'}, {anios} "
           "(Anuario Estadístico de Accidentes de Tráfico de Euskadi, tabla 13.3). Es otra fuente y otro periodo que el registro "
           "de incidencias: años completos, solo accidentes con víctimas, sin fecha ni hora, e incluye la AP-8, la GI-20, la A-15 "
           "y la GI-636.\n")
    t = (v[v.road.str.upper() == carretera.upper()] if carretera else v).groupby("anio")[SUMAS].sum()
    por_anio = "Año\tAccidentes con víctimas\tFallecidas\tHeridas graves\tHeridas leves\n" + "\n".join(
        f"{a}\t{r.accidentes_victimas}\t{r.fallecidas}\t{r.heridas_graves}\t{r.heridas_leves}" for a, r in t.iterrows())
    tasa = next((x for x in _cruces()["perfil"]["carreteras"] if x["road"] == carretera.upper()), None)
    en_registro = set(_accidentes().road)
    por_anio += "\nTotal\t" + "\t".join(str(int(t[c].sum())) for c in SUMAS)
    partes = [cab + por_anio]
    if tasa:
        partes.append(f"Personas fallecidas o heridas graves por 100 millones de vehículos-km (IMD 2024): {tasa['tasa']:.2f} "
                      f"(IC95 {tasa['ic'][0]:.2f}-{tasa['ic'][1]:.2f}), en los {tasa['km']} km con dato de tráfico.")
    elif carretera:
        partes.append("No se da tasa por vehículo-km: solo se calcula con 10 o más personas fallecidas o heridas graves en km con dato de tráfico.")
    if not carretera:
        r = k.groupby("road")[SUMAS + ["graves_o_fallecidas"]].sum().sort_values(["graves_o_fallecidas", "accidentes_victimas"], ascending=False).head(filas)
        partes.append("Carreteras con más personas fallecidas o heridas graves:\nCarretera\tAccidentes con víctimas\tFallecidas\tHeridas graves\tHeridas leves\n"
                      + "\n".join(f"{c}\t{x.accidentes_victimas}\t{x.fallecidas}\t{x.heridas_graves}\t{x.heridas_leves}" for c, x in r.iterrows()))
    top = k.sort_values(["graves_o_fallecidas", "accidentes_victimas"], ascending=False).head(filas)
    m = lambda x: "sin dato" if pd.isna(x) else f"{x:.0f}"
    partes.append("Kilómetros con más personas fallecidas o heridas graves:\nCarretera\tKm\tAccidentes con víctimas\tFallecidas\tHeridas graves\t"
                  f"Heridas leves\tAccidentes en el registro {ANIOS}\tMinutos al hospital\n"
                  + "\n".join(f"{x.road}\t{x.km}\t{x.accidentes_victimas}\t{x.fallecidas}\t{x.heridas_graves}\t{x.heridas_leves}\t"
                              f"{m(x.registrados) if pd.notna(x.registrados) else '0' if x.road in en_registro else 'el registro no cubre esta carretera'}\t{m(x.min_hospital)}" for x in top.itertuples()))
    partes.append("Límites: con tan pocos casos por km, el orden cambia de un año a otro; no señala un km como el más peligroso. "
                  "Los ramales de enlace figuran aparte (p. ej. 'N-1-445'). Los minutos al hospital faltan en los km sin punto kilométrico oficial. "
                  f"Fuente: Dirección de Tráfico del Gobierno Vasco, {ANUARIO}")
    return "\n".join(partes)


@tool
def consultar_victimas(carretera: str = "") -> str:
    """Gravedad: accidentes con víctimas, personas fallecidas, heridas graves y leves por carretera y km (anuario oficial,
    2023-2025). Úsala cuando pregunten por muertos, heridos, víctimas, gravedad o los tramos más graves, y para las
    carreteras que el registro de incidencias no cubre (AP-8, GI-20, A-15, GI-636). carretera: vacío para toda Gipuzkoa."""
    return texto_victimas(carretera.strip())


RUTA_CRUCES = DATOS / "cruces.json"


@lru_cache
def _cruces():
    return json.loads(RUTA_CRUCES.read_text(encoding="utf-8"))


def _ic(f):
    return "referencia" if f["ic"] is None else f"{f['razon']:.2f} ({f['ic'][0]:.2f}-{f['ic'][1]:.2f})"


def texto_cruce(tema):
    """Texto de uno de los cruces precalculados por 5_cruces.py."""
    c = _cruces()
    t = c["trafico"]
    medido = (f"Tráfico medido cada 30 min por unas {t['estaciones']} estaciones de la Diputación Foral de Gipuzkoa "
              f"(unos {t['km']:.0f} km de {t['carreteras']} carreteras cada semana), del {t['desde']} al {t['hasta']}: {t['accidentes_medidos']} de los "
              f"{t['accidentes_periodo']} accidentes de ese periodo caen en un tramo que se estaba midiendo. No vale para el resto de tramos.")
    if tema == "calzada":
        k = c["calzada"]
        return ("Accidentes por hora según el estado de la calzada (lluvia de la estación de Euskalmet más cercana en esa hora "
                "y en las 3 anteriores), frente a calzada seca, comparando la misma hora y día de la semana. 2023 a oct 2026.\n"
                "Estado\tAccidentes\tHoras-estación\tVeces frente a seca (IC95)\n"
                + "\n".join(f"{f['estado']}\t{f['acc']}\t{f['horas']}\t{_ic(f)}" for f in k["filas"])
                + "\nFuentes: Euskalmet (lecturas de 10 min) y " + TRAFICO + ". Asociación, no causalidad: no se conoce el tráfico de cada hora en todos los tramos.")
    if tema == "lluvia_trafico":
        k = c["lluvia_trafico"]
        return (f"Días con 1 mm o más frente al resto, por vehículo-km medido ese día en ese tramo: {k['razon_vkm']:.2f} veces más "
                f"accidentes (IC95 {k['ic'][0]:.2f}-{k['ic'][1]:.2f}); por día, sin contar el tráfico, {k['razon_dia']:.2f}. "
                f"Accidentes: {k['acc_lluvia']} con lluvia en {k['vkm_lluvia_millones']} millones de veh-km y {k['acc_seco']} sin lluvia en "
                f"{k['vkm_seco_millones']} millones. En día de lluvia circula {k['trafico_lluvia_sobre_seco']:.2f} veces el tráfico de un día seco "
                f"(misma estación y día de la semana). Este cálculo usa {k['estaciones']} de las estaciones de tráfico: las que tienen días medidos enteros y lluvia.\n{medido}\n"
                "Fuentes: Gipuzkoa Irekia, datos de tráfico semanales (https://www.gipuzkoairekia.eus), Euskalmet y " + TRAFICO + ". Asociación, no causalidad.")
    if tema == "hora":
        k = c["riesgo_hora"]
        return ("Accidentes por millón de vehículos-km según la franja, con el tráfico medido en esa hora.\n"
                "Días\tFranja\tAccidentes\tMillones de veh-km\tTasa (IC95)\t% del tráfico\t% de pesados\n"
                + "\n".join(f"{f['dia']}\t{f['franja']}\t{f['acc']}\t{f['vkm_millones']}\t{f['tasa']:.2f} ({f['ic'][0]:.2f}-{f['ic'][1]:.2f})"
                            f"\t{f['pct_trafico']}\t{f['pct_pesados']}" for f in k["franjas"])
                + f"\n{medido}\nSi los intervalos de dos franjas se solapan, no se puede decir cuál tiene más riesgo. "
                "Fuentes: Gipuzkoa Irekia, datos de tráfico semanales (https://www.gipuzkoairekia.eus) y " + TRAFICO + ".")
    if tema == "desprendimientos":
        k = c["peligros"]
        tabla = lambda filas: "\n".join(f"{f['banda']}\t{f['casos']}\t{f['dias']}\t{_ic(f)}" for f in filas)
        return (f"Desprendimientos registrados en las carreteras de Gipuzkoa (2023-2026): {k['recuento']['Desprendimiento']}. "
                "Por día-estación según la lluvia de ese día, frente a días sin lluvia.\n"
                "Lluvia del día\tDesprendimientos\tDías-estación\tVeces frente a sin lluvia (IC95)\n" + tabla(k["desprendimientos"])
                + f"\nComo control, las averías ({k['recuento']['Avería']}) no cambian con la lluvia:\n" + tabla(k["averias"])
                + "\nTramos de 1 km con más desprendimientos: "
                + "; ".join(f"{x['road']} km {x['km']} ({x['municipio'] or 'sin municipio'}): {x['n']}" for x in k["tramos"][:10])
                + ".\nFuentes: " + TRAFICO + " (incidencias de seguridad vial) y Euskalmet. Asociación, no causalidad; son avisos registrados, no todos los desprendimientos.")
    if tema == "retraso":
        k = c["retraso"]
        return (f"Velocidad en las 3 horas siguientes a {k['acc']} accidentes en tramos medidos, frente a lo habitual en ese tramo, día de "
                f"la semana y media hora. La velocidad baja más de 15 km/h en el {k['pct_caida_15']} % de los accidentes; en las mismas horas "
                f"de otras semanas, en el {k['pct_caida_15_control']} %. Tiempo perdido estimado: {k['veh_hora_por_accidente']} horas de vehículo "
                f"por accidente de media ({k['veh_hora_total']} en total), descontado lo que se pierde en las semanas de control.\n"
                "Carretera\tAccidentes\t% con caída de más de 15 km/h\tHoras de vehículo perdidas por accidente\n"
                + "\n".join(f"{x['road']}\t{x['acc']}\t{x['pct_caida_15']}\t{x['veh_hora_por_accidente']}" for x in k["carreteras"])
                + f"\n{medido}\nEs una estimación: la velocidad se mide en un punto del tramo y se aplica a todo él, con todos los sentidos juntos. "
                "Fuentes: Gipuzkoa Irekia, datos de tráfico semanales (https://www.gipuzkoairekia.eus) y " + TRAFICO + ".")
    if tema == "gravedad":
        k = c["perfil"]
        def por_100(g):
            n, e = g["graves"]["casos"], g["con_victimas"]["casos"] / 100
            return f"{n / e:.1f} ({chi2.ppf(.025, 2 * n) / 2 / e:.1f}-{chi2.ppf(.975, 2 * (n + 1)) / 2 / e:.1f})"
        via = lambda x: ("doble calzada" if x["doble"] == x["km"] else "calzada única" if not x["doble"]
                         else f"calzada única, salvo {x['doble']} km de doble calzada")
        f = lambda x: f"{x['casos']}\t{x['tasa']:.2f} ({x['ic'][0]:.2f}-{x['ic'][1]:.2f})"
        return (f"Víctimas por cada 100 millones de vehículos-km, {k['anios_victimas'][0]}-{k['anios_victimas'][1]} (anuario oficial de accidentes con "
                f"víctimas e IMD 2024), en los {k['km']} km con dato de tráfico.\n"
                "Tipo de vía\tKm\tAccidentes con víctimas\tTasa (IC95)\tPersonas fallecidas o heridas graves\tTasa (IC95)\tFallecidas o heridas graves por cada 100 accidentes con víctimas (IC95)\n"
                + "\n".join(f"{g['calzada']}\t{g['km']}\t{f(g['con_victimas'])}\t{f(g['graves'])}\t{por_100(g)}" for g in k["gravedad"])
                + "\nLa última columna responde a si cada accidente es más grave; las tasas, a cuántas víctimas hay para el tráfico que pasa. Si preguntan por gravedad, da las dos."
                + "\nCarreteras con 10 o más personas fallecidas o heridas graves:\nCarretera\tTipo de vía\tKm con dato\tAccidentes con víctimas\tFallecidas o heridas graves\tPor 100 millones de veh-km (IC95)\n"
                + "\n".join(f"{x['road']}\t{via(x)}\t{x['km']}\t{x['con_victimas']}\t{x['graves']}\t{x['tasa']:.2f} ({x['ic'][0]:.2f}-{x['ic'][1]:.2f})" for x in k["carreteras"])
                + "\nSi los intervalos de dos carreteras se solapan, no se puede decir cuál es más grave. No dice por qué: en calzada única hay "
                f"choques frontales, cruces y travesías que una autovía no tiene. Fuentes: Dirección de Tráfico del Gobierno Vasco ({ANUARIO}) y aforos de la Diputación Foral de Gipuzkoa.")
    if tema == "rasgos":
        k = c["perfil"]["rasgos"]
        tabla = lambda filas: "\n".join(f"{x['grupo']}\t{x['km']}\t{x['casos']}\t{x['tasa']:.2f} ({x['ic'][0]:.2f}-{x['ic'][1]:.2f})" for x in filas)
        return (f"Accidentes del registro ({ANIOS}) por millón de vehículos-km según cómo es cada km. Se compara dentro de cada tipo de vía.\n"
                "DOBLE CALZADA\nRasgo del km\tKm\tAccidentes\tTasa (IC95)\n" + tabla(k["doble"])
                + "\nCALZADA ÚNICA\nRasgo del km\tKm\tAccidentes\tTasa (IC95)\n" + tabla(k["unica"])
                + "\nCada rasgo se compara con la fila 'Todos los km' de su tipo de vía, no con otro rasgo. Si los intervalos se solapan, la diferencia no es clara."
                + "\nLímites: describe, no explica. Los radares se colocan donde ya había accidentes, así que una tasa alta junto a un radar no "
                "significa que el radar la cause. Curvatura: giro acumulado del eje. Pendiente: media en tramos de 100 m. "
                "Fuentes: red viaria y modelo del terreno de geoEuskadi (https://www.geo.euskadi.eus), puntos kilométricos de la Diputación Foral de Gipuzkoa (https://b5m.gipuzkoa.eus), "
                "radares de la Dirección de Tráfico del Gobierno Vasco y " + TRAFICO + ".")
    if tema == "trafico_denso":
        k = c["denso"]
        tabla = lambda filas: "\n".join(f"{x['estado']}\t{x['acc']}\t{x['vkm_millones']}\t{x['tasa']:.2f} ({x['ic'][0]:.2f}-{x['ic'][1]:.2f})" for x in filas)
        return ("Accidentes por millón de vehículos-km según cómo iba el tráfico en la media hora anterior al accidente.\n"
                "TODAS LAS ESTACIONES\nEstado del tráfico\tAccidentes\tMillones de veh-km\tTasa (IC95)\n" + tabla(k["todas"])
                + "\nSOLO N-1\nEstado del tráfico\tAccidentes\tMillones de veh-km\tTasa (IC95)\n" + tabla(k["N-1"])
                + f"\n{medido}\nVelocidad libre: la que supera solo el 15 % de las medias horas de esa estación. Asociación, no causalidad. "
                "Fuentes: Gipuzkoa Irekia, datos de tráfico semanales (https://www.gipuzkoairekia.eus) y " + TRAFICO + ".")
    if tema == "nieve":
        k = c["nieve"]
        a, b = k["frente_al_resto"], k["frente_a_lluvia"]
        return (f"De noviembre a marzo hubo {k['dias']} días con nieve, hielo, cadenas o cierre en algún puerto de Gipuzkoa: {k['acc']} accidentes, "
                f"{k['por_dia']:.2f} por día. Frente al resto de días de esos meses ({a['por_dia_base']:.2f} por día): {a['razon']:.2f} veces "
                f"(IC95 {a['ic'][0]:.2f}-{a['ic'][1]:.2f}). Frente a los días de lluvia de 5 mm o más sin nieve ({b['por_dia_base']:.2f} por día): "
                f"{b['razon']:.2f} veces (IC95 {b['ic'][0]:.2f}-{b['ic'][1]:.2f}); es decir, no se distingue de un día de lluvia.\n"
                "Límites: son accidentes en toda la red, no en los puertos; pocos días. Fuentes: " + TRAFICO + " (estado de puertos) y Euskalmet.")
    if tema == "encadenados":
        k = c["encadenados"]
        return (f"De {k['accidentes']} accidentes, {k['encadenados']} ocurrieron entre 10 minutos y 2 horas después de otro en la misma carretera, "
                f"a entre 1 y 3 km. Si se desplaza el primer accidente una o dos semanas, salen {k['control_medio']} de media "
                f"({', '.join(map(str, k['control']))}): unas {k['encadenados'] / k['control_medio']:.1f} veces más de lo esperable por azar.\n"
                f"Aparte, {k['mismo_punto']} accidentes repiten carretera, km, sentido y tipo de otro de las 2 horas anteriores "
                f"({k['mismo_punto_30min']} en menos de 30 minutos): pueden ser el mismo accidente anotado dos veces o un segundo accidente en el mismo punto; no se cuentan arriba pero sí en el total.\n"
                "Límites: el registro no dice si un accidente provocó el otro. Fuente: " + TRAFICO + ".")
    return ("tema debe ser 'calzada', 'lluvia_trafico', 'hora', 'desprendimientos', 'retraso', 'gravedad', 'rasgos', "
            "'trafico_denso', 'nieve' o 'encadenados'.")


@tool
def consultar_cruces(tema: str) -> str:
    """Resultados ya calculados con datos que no están en las otras herramientas. tema:
    'calzada' (accidentes con calzada mojada o lloviendo, por hora, frente a seca);
    'lluvia_trafico' (lluvia frente a seco por vehículo-km, con el tráfico medido de cada día);
    'hora' (riesgo por franja horaria con tráfico medido: a qué hora es más probable un accidente por vehículo);
    'desprendimientos' (desprendimientos según la lluvia y tramos donde más hay);
    'retraso' (cuánto baja la velocidad y cuánto tiempo se pierde tras un accidente);
    'gravedad' (víctimas por vehículo-km según el tipo de vía y por carretera);
    'rasgos' (tasa según túnel, rotonda, enlace, curvas, pendiente y radar: qué tienen los km con más accidentes);
    'trafico_denso' (riesgo con tráfico fluido, denso o congestionado);
    'nieve' (días con nieve o hielo en los puertos);
    'encadenados' (accidentes que ocurren poco después y cerca de otro)."""
    return texto_cruce(tema.strip().lower())


TOOLS = [consultar_accidentes, consultar_udalmap, cruzar_accidentes_udalmap, cruzar_indicadores_udalmap,
         mapa_puntos_calientes, comparar_lluvia_accidentes, priorizar_tramos, consultar_cruces, consultar_victimas]
