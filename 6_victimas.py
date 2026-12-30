"""Descarga la tabla 13.3 del Anuario Estadístico de Accidentes de Tráfico de Euskadi (Dirección de Tráfico del Gobierno
Vasco): accidentes con víctimas, personas fallecidas y heridas por carretera y punto kilométrico en Gipuzkoa.
Escribe datos/victimas_gipuzkoa.csv.   Uso: python 6_victimas.py"""
import os, urllib.request
from html.parser import HTMLParser
import pandas as pd

URL = ("https://www.trafikoa.euskadi.eus/contenidos/recurso_tecnico/trafikoa_estadisticas_anual_25/es_def/web/docs/"
       "{anio}/es/html/T_13_3.htm")
ANIOS = [2023, 2024, 2025]   # el anuario de 2026 aún no está publicado
CACHE = "datos_brutos/anuario"


class Tabla(HTMLParser):
    """Filas del cuerpo de la tabla; cada celda con su rowspan (la carretera abarca varias filas)."""
    def __init__(self):
        super().__init__()
        self.filas, self.fila, self.celda, self.cuerpo = [], None, None, False

    def handle_starttag(self, tag, attrs):
        if tag == "tbody":
            self.cuerpo = True
        elif tag == "tr" and self.cuerpo:
            self.fila = []
        elif tag == "td" and self.fila is not None:
            self.celda = [int(dict(attrs).get("rowspan", 1)), ""]

    def handle_data(self, data):
        if self.celda:
            self.celda[1] += data

    def handle_endtag(self, tag):
        if tag == "td" and self.celda:
            self.fila.append((self.celda[0], " ".join(self.celda[1].split())))
            self.celda = None
        elif tag == "tr" and self.fila is not None:
            self.filas.append(self.fila)
            self.fila = None
        elif tag == "tbody":
            self.cuerpo = False


def leer(anio):
    ruta = f"{CACHE}/T_13_3_{anio}.htm"
    if not os.path.exists(ruta):
        os.makedirs(CACHE, exist_ok=True)
        with urllib.request.urlopen(urllib.request.Request(URL.format(anio=anio), headers={"User-Agent": "ATLAS"}), timeout=120) as r:
            open(ruta, "wb").write(r.read())
    t = Tabla()
    t.feed(open(ruta, encoding="utf-8", errors="replace").read())
    filas, carretera, quedan = [], None, 0
    for f in t.filas:
        if quedan == 0:                      # esta fila trae la carretera en su primera celda
            quedan, carretera = f[0][0], f[0][1]
            f = f[1:]
        quedan -= 1
        filas.append([carretera] + [c[1] for c in f])
    d = pd.DataFrame(filas, columns=["road", "km", "accidentes_victimas", "fallecidas", "heridas_graves", "heridas_leves"])
    num = ["accidentes_victimas", "fallecidas", "heridas_graves", "heridas_leves"]
    d[num] = d[num].apply(lambda s: pd.to_numeric(s.str.replace(".", "", regex=False), errors="coerce")).fillna(0).astype(int)
    d["anio"] = anio
    return d


def main():
    d = pd.concat(leer(a) for a in ANIOS)
    print({a: s[["accidentes_victimas", "fallecidas", "heridas_graves", "heridas_leves"]].sum().to_dict() for a, s in d.groupby("anio")})
    print("filas sin pk (fuera de red, totales):", d[~d.km.str.fullmatch(r"\d+")][["road", "km", "anio", "accidentes_victimas"]].to_dict("records"))
    d = d[d.km.str.fullmatch(r"\d+") & ~d.road.str.contains("total", case=False)].copy()
    d["km"] = d.km.astype(int)
    d["road"] = d.road.replace({"N-121-A": "N-121A"})          # así la llama la fuente de accidentes
    d = d[["road", "km", "anio", "accidentes_victimas", "fallecidas", "heridas_graves", "heridas_leves"]].sort_values(["road", "km", "anio"])
    d.to_csv("datos/victimas_gipuzkoa.csv", index=False)
    print(len(d), "filas |", d.road.nunique(), "carreteras |", sorted(d.road.unique())[:40])


if __name__ == "__main__":
    main()
