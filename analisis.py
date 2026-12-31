"""Cálculos de las páginas que no usa el asistente: evolución, novedades semanales y a quién afectan los accidentes.
Parte de los mismos datos que tools.py. Sin red ni claves."""
import json
from datetime import date, timedelta
from functools import lru_cache

import numpy as np
import pandas as pd

import tools
from tools import DATOS, FIN, MIN_TASA, PERIODOS

MIN_CAMBIO = 20      # accidentes para comparar las dos partes del registro
SEMANAS = 8          # las que se publican en las novedades


@lru_cache
def _dias():
    """Días con registro, con su parte (0: hasta 2024; 1: desde agosto de 2025) y su mes."""
    d = pd.DataFrame({"fecha": pd.date_range(PERIODOS[0][0], FIN).strftime("%Y-%m-%d")})
    d = d[tools._observado(d.fecha)].reset_index(drop=True)
    d["parte"] = (d.fecha >= PERIODOS[-1][0]).astype(int)
    d["mes"] = d.fecha.str[5:7].astype(int)
    return d


@lru_cache
def _remuestras(n=1000):
    """Cuántas veces sale cada día en cada remuestra, eligiendo días dentro de la misma parte y el mismo mes."""
    d, rng = _dias(), np.random.default_rng(0)
    w = np.zeros((n, len(d)))
    for i in d.groupby(["parte", "mes"]).indices.values():
        w[:, i] = rng.multinomial(len(i), np.full(len(i), 1 / len(i)), n)
    return w


def cambio(a):
    """Accidentes por día desde agosto de 2025 frente a 2023-2024, comparando cada mes con el mismo mes.
    Con su IC95 por remuestreo de días. None si hay menos de MIN_CAMBIO accidentes."""
    d = _dias()
    y = d.fecha.map(a.fecha.value_counts()).fillna(0).to_numpy()
    if y.sum() < MIN_CAMBIO:
        return None
    parte, mes = d.parte.to_numpy(), d.mes.to_numpy()

    def razon(w):
        num = den = 0
        for m in range(1, 13):
            i0, i1 = (parte == 0) & (mes == m), (parte == 1) & (mes == m)
            d0, d1 = i0.sum(), i1.sum()
            if d0 and d1:
                num = num + w[:, i1] @ y[i1] * d0 / (d0 + d1)
                den = den + w[:, i0] @ y[i0] * d1 / (d0 + d1)
        with np.errstate(divide="ignore", invalid="ignore"):
            return num / den
    lo, hi = np.percentile(razon(_remuestras()), [2.5, 97.5], method="nearest")
    r = float(razon(np.ones((1, len(d))))[0])
    if not np.isfinite([r, lo, hi]).all():
        return None
    ic = [round(float(lo), 2), round(float(hi), 2)]
    return {"antes": int(y[parte == 0].sum()), "dias_antes": int((parte == 0).sum()), "ahora": int(y[parte == 1].sum()),
            "dias_ahora": int((parte == 1).sum()), "razon": round(r, 2), "ic": ic,
            "sentido": "mas" if ic[0] > 1 else "menos" if ic[1] < 1 else "igual"}


def evolucion():
    a = tools._accidentes()
    fila = lambda g, **k: (c := cambio(g)) and {**k, **c}
    carreteras = [fila(g, road=r) for r, g in a.groupby("road")]
    tramos = [fila(g, road=r, km=int(k)) for (r, k), g in a.dropna(subset=["km"]).groupby(["road", "km"])]
    orden = lambda f: sorted((x for x in f if x), key=lambda x: -(x["antes"] + x["ahora"]))
    return {"total": cambio(a), "desde": [PERIODOS[0][0], PERIODOS[-1][0]], "minimo": MIN_CAMBIO,
            "carreteras": orden(carreteras), "tramos": orden(tramos)}


def novedades():
    """Las últimas semanas completas (de lunes a domingo): accidentes, carreteras y tramos que llegan a 5 accidentes."""
    a, d = tools._accidentes().sort_values(["startDate", "incidenceId"]), _dias()
    fin = date.fromisoformat(FIN)
    domingo = fin - timedelta(days=(fin.weekday() + 1) % 7)
    # el accidente con el que cada km llegó a MIN_TASA
    k = a.dropna(subset=["road", "km"])
    quinto = k[k.groupby(["road", "km"]).cumcount() == MIN_TASA - 1]
    salida = []
    for i in range(SEMANAS):
        hasta, desde = domingo - timedelta(days=7 * i), domingo - timedelta(days=7 * i + 6)
        en = lambda x: x[(x.fecha >= str(desde)) & (x.fecha <= str(hasta))]
        g = en(a)
        salida.append({"desde": str(desde), "hasta": str(hasta), "dias": len(en(d)), "accidentes": len(g), "filas": g,
                       "carreteras": g.road.value_counts().sort_index().sort_values(ascending=False, kind="stable"),
                       "nuevos": sorted((r.road, int(r.km)) for r in en(quinto).itertuples())})
    return {"media": len(a) / len(d) * 7, "semanas": salida}


@lru_cache
def _personas():
    return json.loads((DATOS / "personas.json").read_text(encoding="utf-8"))


def _wilson(x, n):
    z, p = 1.959964, x / n
    c, s = p + z * z / 2 / n, z * np.sqrt(p * (1 - p) / n + z * z / 4 / n / n)
    return [float((c - s) / (1 + z * z / n)), float((c + s) / (1 + z * z / n))]


def personas():
    """Personas implicadas en Gipuzkoa por grupo, y cuántas de cada 100 mueren o quedan heridas graves, con su IC95."""
    p, salida = _personas(), {}
    for clave, grupos in p["grupos"].items():
        t = {c: sum(g[c] for g in grupos.values()) for c in ("fallecidas", "graves", "total")}
        salida[clave] = []
        for nombre, g in grupos.items():
            fg = g["fallecidas"] + g["graves"]
            if nombre == "N/C" or (clave == "vehiculo" and nombre == "Viandantes"):   # ya salen en «persona»
                continue
            salida[clave].append({"grupo": nombre, "implicadas": g["total"], "fallecidas": g["fallecidas"], "graves": g["graves"],
                                  "pct_implicadas": round(100 * g["total"] / t["total"], 1),
                                  "pct_graves": round(100 * fg / (t["fallecidas"] + t["graves"]), 1),
                                  "por_100": round(100 * fg / g["total"], 1), "ic": [round(100 * x, 1) for x in _wilson(fg, g["total"])]})
    return {"anios": p["anios"], **salida}


@lru_cache
def municipios():
    """{código: accidentes, minutos al hospital desde sus km con accidentes (mediana) y población de 75 años o más}."""
    a = tools._accidentes().dropna(subset=["cityTown"])
    m = a.merge(tools._tramos()[["road", "km", "min_hospital"]], on=["road", "km"], how="left")
    p, salida = _personas()["municipios"], {}
    for (cod, nombre), g in m.groupby(["codigo_municipio", "cityTown"]):
        u = p.get(str(cod), {})
        salida[str(cod)] = {"nombre": nombre, "accidentes": len(g), "min": round(float(g.drop_duplicates(["road", "km"]).min_hospital.median()), 1),
                            "mayores_75": u.get("mayores_75"), "mujeres_75": u.get("mujeres_75"), "anio": u.get("anio")}
    return salida
