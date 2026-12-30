"""Comprueba que los datos recién actualizados se pueden publicar. No usa red ni ningún LLM.
pruebas.py comprueba el código con una copia fija de los datos (datos_prueba/); esto comprueba los datos de verdad:
que el histórico no ha cambiado, que lo nuevo es verosímil y que la página lleva lo mismo que los CSV.
Uso: python pruebas_datos.py   (termina con código 1 si algo falla)"""
import json, sys
from datetime import date, timedelta
from importlib import import_module
from pathlib import Path

import pandas as pd

import tools
from agente import PROMPT

sys.stdout.reconfigure(encoding="utf-8")
FIJA, fallos = Path("datos_prueba"), []


def ok(nombre, condicion, detalle=""):
    if not condicion:
        fallos.append(nombre)
    print("OK   " if condicion else "FALLA", nombre, f"({detalle})" if detalle != "" else "")


a, t, p = tools._accidentes(), tools._tramos(), tools.PERIODO
a0 = pd.read_csv(FIJA / "accidentes_gipuzkoa.csv")
p0 = json.loads((FIJA / "periodo.json").read_text(encoding="utf-8"))
fin0 = p0["periodos"][-1][1]

# El histórico: hasta 30 días antes del final de la copia fija no cambia ni un accidente
corte = str(date.fromisoformat(fin0) - timedelta(days=30))
CLAVE = ["incidenceId", "startDate", "road", "pkStart", "cause", "direction"]
viejo = lambda x: x[x.startDate.str[:10] < corte][CLAVE].reset_index(drop=True)
ok("Histórico de accidentes intacto", viejo(a).equals(viejo(a0)), f"{len(viejo(a0))} accidentes hasta {corte}")
l, l0 = pd.read_csv(tools.RUTA_LLUVIA), pd.read_csv(FIJA / "lluvia_diaria_gipuzkoa.csv")
ok("Histórico de lluvia intacto", l[l.fecha <= p0["lluvia_hasta"]].reset_index(drop=True).equals(l0.reset_index(drop=True)))
ok("Periodos y huecos conocidos intactos", p["huecos"][:len(p0["huecos"])] == p0["huecos"] and p["periodos"][0] == p0["periodos"][0]
   and p["periodos"][-1][0] == p0["periodos"][-1][0] and len(p["periodos"]) == len(p0["periodos"]))

# Lo nuevo
ok("El periodo avanza y no llega a hoy", fin0 <= tools.FIN < p["actualizado"], f"hasta {tools.FIN}")
ok("La fuente no lleva más de 10 días parada", date.fromisoformat(p["actualizado"]) - date.fromisoformat(tools.FIN) <= timedelta(days=10))
ok("Identificadores sin repetir", a.incidenceId.is_unique)
ok("Códigos de municipio sin decimales", not pd.read_csv(tools.RUTA_ACCIDENTES, dtype=str).codigo_municipio.str.contains(".", regex=False).any())
ok("Todos los accidentes en días con registro", bool(tools._observado(a["fecha"]).all()))
# La fuente marca como Gipuzkoa algún accidente que no lo es (uno en 2026, en la N-634 km 101); si son más de tres, hay que mirarlo
fuera = int((~(a.latitude.between(42.85, 43.45) & a.longitude.between(-2.65, -1.70))).sum())
ok("Coordenadas en Gipuzkoa", fuera <= 3, f"{fuera} fuera")
dias = pd.Series(pd.date_range(tools.PERIODOS[-1][0], tools.FIN).strftime("%Y-%m-%d"))
ultimos = dias[tools._observado(dias)].tail(28)
n = int(a["fecha"].isin(ultimos).sum())
ok("Accidentes de los últimos 28 días, verosímiles", 25 <= n <= 200, f"{n}; en 2023-2026 van de 43 a 139")
nuevos = dias[dias > fin0]
sin = int((~tools._observado(nuevos)).sum()) if len(nuevos) else 0
ok("Pocos días nuevos sin registro", sin <= max(4, len(nuevos) * .1), f"{sin} de {len(nuevos)}")
ok("Lluvia: 17 estaciones hasta el último día", l.fecha.max() == tools.LLUVIA_HASTA and l[l.fecha == l.fecha.max()].estacion.nunique() == 17
   and l.precipitacion_mm.dropna().between(0, 400).all(), tools.LLUVIA_HASTA)

# Tramos
k = a.dropna(subset=["road", "km"]).groupby(["road", "km"]).size()
ok("Cada kilómetro con accidentes tiene su ficha", set(k.index) == set(zip(t.road, t.km)) and len(t) == len(k), f"{len(t)} tramos")
ok("Minutos al hospital verosímiles", bool(t.min_hospital.between(0, 60).all() and (t.min_hospital <= t.min_hospital_donostia + .1).all()))
c = t[t.imd.notna()]
esperada = [k[(r.road, r.km)] / (r.imd * tools.DIAS / 1e6) for r in c.itertuples()]
ok("Tasas recalculadas con los días observados", bool((c.tasa - esperada).abs().max() < .002), f"{tools.DIAS} días")

# Las cifras principales no dan saltos: si se mueven tanto, hay que mirarlo a mano
r = tools._lluvia("")
ok("Razón con lluvia estable", abs(r["razon"] - 1.82) < .15, f"{r['razon']:.2f}")

# La página y el asistente dicen lo mismo que los datos
web = json.loads(Path("web/datos.json").read_text(encoding="utf-8"))
ok("web/datos.json al día", web == json.loads(json.dumps(import_module("3_generar_web").generar(), ensure_ascii=False)))
ok("Total de la página", web["meta"]["accidentes"] == len(a), f"{len(a)} accidentes")
ok("Descarga de accidentes igual", Path("web/datos/accidentes_gipuzkoa.csv").read_bytes() == tools.RUTA_ACCIDENTES.read_bytes())
ok("El asistente conoce el periodo", tools.fecha_texto(tools.FIN) in PROMPT and tools.fecha_texto(tools.LLUVIA_HASTA) in PROMPT)

print(f"\n{'TODO OK' if not fallos else 'FALLAN ' + str(len(fallos))}: {len(fallos)} fallos")
sys.exit(1 if fallos else 0)
