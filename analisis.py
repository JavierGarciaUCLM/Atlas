"""Evolución, novedades semanales, a quién afectan los accidentes y datos por municipio, para las páginas y para el asistente.
Parte de los mismos datos que tools.py. Sin red ni claves."""
import json
import re
import unicodedata
from datetime import date, timedelta
from functools import lru_cache

import numpy as np
import pandas as pd
from langchain_core.tools import tool

import tools
from tools import ANUARIO, DATOS, FIN, MIN_TASA, PERIODOS, TRAFICO, fecha_texto

MIN_CAMBIO = 20      # accidentes para comparar las dos partes del registro
SEMANAS = 8          # las que se publican en las novedades


def direccion(nombre):
    """Arrasate/Mondragón -> arrasate-mondragon"""
    sin = unicodedata.normalize("NFD", nombre).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", sin).strip("-")


@lru_cache
def _dias():
    """Días con registro, con su parte (0: hasta 2024; 1: desde agosto de 2025) y su mes."""
    d = pd.DataFrame({"fecha": pd.date_range(PERIODOS[0][0], FIN).strftime("%Y-%m-%d")})
    d = d[tools._observado(d.fecha)].reset_index(drop=True)
    d["parte"] = (d.fecha >= PERIODOS[-1][0]).astype(int)
    d["mes"] = d.fecha.str[5:7].astype(int)
    # Peso de cada día para comparar meses iguales: los días de la otra parte en ese mes entre los de las dos
    n = d.groupby(["mes", "parte"]).size().unstack(fill_value=0)
    d["peso"] = [n.loc[m, 1 - p] / n.loc[m].sum() for m, p in zip(d.mes, d.parte)]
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
    parte, v = d.parte.to_numpy(), y * d.peso.to_numpy()
    i0, i1 = np.flatnonzero((parte == 0) & (v > 0)), np.flatnonzero((parte == 1) & (v > 0))

    def razon(w):
        with np.errstate(divide="ignore", invalid="ignore"):
            return (w[:, i1] @ v[i1]) / (w[:, i0] @ v[i0])
    lo, hi = np.percentile(razon(_remuestras()), [2.5, 97.5], method="nearest")
    r = float(razon(np.ones((1, len(d))))[0])
    if not np.isfinite([r, lo, hi]).all():
        return None
    ic = [round(float(lo), 2), round(float(hi), 2)]
    return {"antes": int(y[parte == 0].sum()), "dias_antes": int((parte == 0).sum()), "ahora": int(y[parte == 1].sum()),
            "dias_ahora": int((parte == 1).sum()), "razon": round(r, 2), "ic": ic,
            "sentido": "mas" if ic[0] > 1 else "menos" if ic[1] < 1 else "igual"}


@lru_cache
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


def sin_registro():
    """{código: nombre} de los municipios de Gipuzkoa que no tienen ningún accidente en el registro."""
    return {c: m["nombre"] for c, m in _personas()["municipios"].items() if c not in municipios()}


# ---------- asistente ----------

def _lugar(texto):
    """('carretera', 'N-1'), ('municipio', nombre), ('sin_registro', nombre), ('', '') si está vacío o (None, texto) si no se reconoce."""
    texto = texto.strip()
    if not texto:
        return "", ""
    via = texto.upper().replace(" ", "")
    if re.fullmatch(r"[A-Z]+-?\d+[A-Z]?", via):
        via = via if "-" in via else re.sub(r"(?<=[A-Z])(?=\d)", "-", via, count=1)
        return ("carretera", via) if via in set(tools._accidentes().road) else ("sin_registro", via)
    clave = direccion(texto)
    for tipo, nombres in (("municipio", [m["nombre"] for m in municipios().values()]), ("sin_registro", sin_registro().values())):
        for n in nombres:   # vale el nombre entero o uno de los dos: Arrasate, Mondragón
            if clave in {direccion(x) for x in (n, *re.split(r"[/-]", n))}:
                return tipo, n
    return None, texto


SENTIDO = {"menos": "menos que antes", "mas": "más que antes", "igual": "no se distingue un cambio"}


def _fila_cambio(nombre, c):
    return f"{nombre}\t{c['antes']}\t{c['ahora']}\t{c['razon']:.2f} ({c['ic'][0]:.2f}-{c['ic'][1]:.2f})\t{SENTIDO[c['sentido']]}"


def _texto_evolucion(tipo, lugar):
    e, a = evolucion(), tools._accidentes()
    cab = (f"Accidentes por día con registro desde el {fecha_texto(PERIODOS[-1][0])} frente a {PERIODOS[0][0][:4]}-{PERIODOS[0][1][:4]}, comparando cada mes con el "
           "mismo mes. Por debajo de 1 hay menos que antes.\nLugar\tAccidentes antes\tAccidentes ahora\tVeces por día, ahora frente a antes (IC95)\tResultado\n")
    pie = (f"\nSolo se compara con {MIN_CAMBIO} accidentes o más. Los dos periodos no duran lo mismo: compara la razón, no los recuentos. No dice la causa ni prueba el efecto de "
           f"ninguna medida: puede influir el tiempo, el tráfico, una obra o cómo se registran los accidentes. Fuente: {TRAFICO}")
    if tipo == "":
        tramos = [t for t in e["tramos"] if t["sentido"] != "igual"]
        filas = [_fila_cambio("Toda Gipuzkoa", e["total"])] + [_fila_cambio(c["road"], c) for c in e["carreteras"]] + [_fila_cambio(f"{t['road']} km {t['km']}", t) for t in tramos]
        n = len(e["carreteras"]) + len(e["tramos"])
        return cab + "\n".join(filas) + f"\nEn los otros {len(e['tramos']) - len(tramos)} tramos de 1 km comparables no se distingue un cambio. Con {n} comparaciones, unas {round(n * .05)} saldrían distintas por azar." + pie
    c = cambio(a[(a.road if tipo == "carretera" else a.cityTown) == lugar])
    if not c:
        return f"{lugar} tiene menos de {MIN_CAMBIO} accidentes en el registro: no se puede comparar un periodo con otro."
    filas = [_fila_cambio(lugar, c)] + [_fila_cambio(f"{t['road']} km {t['km']}", t) for t in e["tramos"] if t["road"] == lugar]
    return cab + "\n".join(filas) + pie


def _texto_novedades(tipo, lugar):
    n = novedades()
    if tipo:
        filas = [x for s in n["semanas"] for x in s["filas"][(s["filas"].road if tipo == "carretera" else s["filas"].cityTown) == lugar].itertuples()]
        titulo = f"{lugar}, del {n['semanas'][-1]['desde']} al {n['semanas'][0]['hasta']}: {len(filas)} accidentes registrados."
        filas = sorted(filas, key=lambda x: x.startDate, reverse=True)[:20]
    else:
        filas = list(n["semanas"][0]["filas"].itertuples())
        titulo = (f"Semanas completas, de lunes a domingo. Media del registro: {n['media']:.0f} accidentes por semana.\nSemana\tAccidentes\tTramos que llegan a {MIN_TASA} accidentes desde {PERIODOS[0][0][:4]}\n"
                  + "\n".join(f"{s['desde']} a {s['hasta']}\t{s['accidentes']}\t{', '.join(f'{r} km {k}' for r, k in s['nuevos']) or 'ninguno'}" for s in n["semanas"])
                  + "\nAccidentes de la última semana:")
    return (titulo + "\nFecha y hora\tTipo\tCarretera\tKm\tMunicipio\n"
            + "\n".join(f"{x.startDate[:16].replace('T', ' ')}\t{x.cause}\t{x.road}\t{int(x.km) if pd.notna(x.km) else ''}\t{x.cityTown if isinstance(x.cityTown, str) else ''}" for x in filas)
            + f"\nUna semana por encima o por debajo de la media no indica por sí sola un cambio. El registro se actualiza cada lunes. Fuente: {TRAFICO}")


def _texto_personas():
    p = personas()
    return (f"Personas implicadas en accidentes en Gipuzkoa, {p['anios'][0]}-{p['anios'][1]}, y cuántas de cada 100 murieron o quedaron heridas graves.\n"
            "Grupo\tImplicadas\t% de las implicadas\tFallecidas\tHeridas graves\t% de las fallecidas o graves\tFallecidas o graves por cada 100 implicadas (IC95)\n"
            + "\n".join(f"{x['grupo']}\t{x['implicadas']}\t{x['pct_implicadas']}\t{x['fallecidas']}\t{x['graves']}\t{x['pct_graves']}\t{x['por_100']} ({x['ic'][0]}-{x['ic'][1]})"
                        for g in ("persona", "vehiculo", "edad", "sexo") for x in p[g])
            + "\nTipo de persona, vehículo, edad y sexo reparten a las mismas personas de cuatro maneras: no sumes unas con otras. Mide la gravedad de quien ya ha tenido un accidente, "
            "no el riesgo de tenerlo: no se sabe cuántas personas de cada grupo circulan. Si los intervalos se solapan, no se distingue diferencia. Solo hay datos para toda Gipuzkoa. "
            f"Fuente: Dirección de Tráfico del Gobierno Vasco, {ANUARIO}")


def _texto_mayores(tipo, lugar):
    m = [x for x in municipios().values() if x["mayores_75"] is not None]
    med = {k: float(np.median([x[k] for x in m])) for k in ("min", "mayores_75")}
    ambos = sum(x["min"] > med["min"] and x["mayores_75"] > med["mayores_75"] for x in m)
    filas = [x for x in m if x["nombre"] == lugar] if tipo == "municipio" else sorted(m, key=lambda x: -x["min"])[:10]
    return ("Municipio\tMinutos en coche al hospital más cercano (mediana desde sus km con accidentes)\t% de población de 75 años o más\t% de mujeres de 75 o más\tAccidentes registrados\n"
            + "\n".join(f"{x['nombre']}\t{x['min']}\t{x['mayores_75']:.1f}\t{x['mujeres_75']:.1f}\t{x['accidentes']}" for x in filas)
            + f"\nMediana de los {len(m)} municipios con accidentes registrados: {med['min']:.1f} minutos y {med['mayores_75']:.1f} %. {ambos} superan las dos a la vez. "
            "Minutos sin tráfico, no son tiempos de ambulancia. Fuentes: Udalmap (https://api.euskadi.eus/udalmap/indicators) y OpenStreetMap.")


def texto_analisis(tema, lugar=""):
    if tema not in ("evolucion", "novedades", "personas", "mayores"):
        return "tema debe ser 'evolucion', 'novedades', 'personas' o 'mayores'."
    if tema == "personas":
        return _texto_personas()
    tipo, lugar = _lugar(lugar)
    if tipo is None:
        return f"'{lugar}' no es una carretera ni un municipio de Gipuzkoa."
    if tipo == "sin_registro":
        return f"El registro no tiene ningún accidente de {lugar}. No significa que no los haya: puede que la fuente no los recoja."
    return {"evolucion": _texto_evolucion, "novedades": _texto_novedades, "mayores": _texto_mayores}[tema](tipo, lugar)


@tool
def consultar_analisis(tema: str, lugar: str = "") -> str:
    """Resultados ya calculados. tema:
    'evolucion' (si hay más o menos accidentes que antes, si algo ha mejorado o empeorado);
    'novedades' (accidentes de las últimas semanas);
    'personas' (a quién afectan: sexo, edad, peatones, motos, tipo de vehículo; toda Gipuzkoa);
    'mayores' (población de 75 años o más y minutos al hospital, por municipio).
    lugar: carretera o municipio; vacío para toda Gipuzkoa."""
    return texto_analisis(tema.strip().lower(), lugar)
