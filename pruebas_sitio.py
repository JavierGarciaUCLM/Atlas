"""Comprueba las páginas por carretera, los datos abiertos y los enlaces de web/. No usa red ni ningún LLM.
Necesita jsonschema (pip install jsonschema). Uso: python pruebas_sitio.py"""
import json, re, sys
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree

import pandas as pd
from jsonschema import Draft202012Validator

import analisis, sitio, tools

sys.stdout.reconfigure(encoding="utf-8")
WEB, fallos = Path("web"), []


def ok(nombre, condicion, detalle=""):
    if not condicion:
        fallos.append(nombre)
    print("OK   " if condicion else "FALLA", nombre, f"({detalle})" if detalle else "")


leer = lambda r: (WEB / r).read_text(encoding="utf-8")
s = sitio.generar()
viejos = [r for r, t in s.items() if not (WEB / r).is_file() or leer(r) != t]
sobran = [f.name for c in ("carretera", "municipio", "v1/carreteras") for f in (WEB / c).glob("*") if f"{c}/{f.name}" not in s]
ok("Ficheros generados al día", not viejos and not sobran, f"{len(s)} ficheros; {(viejos + sobran)[:3]}")

# Las cifras son las del registro y las de la tabla de tramos que se descarga
a = tools._accidentes()
fichas = [json.loads(t) for r, t in s.items() if r.startswith("v1/carreteras/")]
geo = json.loads(s["v1/tramos.geojson"])["features"]
ok("Suma de accidentes de las carreteras", sum(f["accidentes"] for f in fichas) == a.road.notna().sum())
ok("Tramos: los mismos en GeoJSON, en las fichas y en la tabla", len(geo) == sum(len(f["tramos"]) for f in fichas) == len(tools._tramos()), f"{len(geo)}")
t = tools._tramos().set_index(["road", "km"])
con = [f["properties"] for f in geo if f["properties"]["tasa"] is not None]
ok("Tasas iguales a las de la tabla", con and all(abs(p["tasa"] - t.loc[(p["carretera"], p["km"]), "tasa"]) < .006 for p in con), f"{len(con)} con tasa")
ok("Sin tasa con menos de 5 accidentes", all(p["accidentes"] >= tools.MIN_TASA and p["tasa_ic95"] for p in con))
ok("Coordenadas en Gipuzkoa", all(-2.65 < f["geometry"]["coordinates"][0] < -1.7 and 42.85 < f["geometry"]["coordinates"][1] < 43.45 for f in geo))

# Los JSON cumplen lo que promete openapi.json
api = json.loads(s["v1/openapi.json"])
esquemas = api["components"]["schemas"]
for nombre, docs in (("Carreteras", [json.loads(s["v1/carreteras.json"])]), ("Carretera", fichas), ("Tramos", [json.loads(s["v1/tramos.geojson"])]),
                     ("Municipios", [json.loads(s["v1/municipios.json"])]), ("Evolucion", [json.loads(s["v1/evolucion.json"])])):
    Draft202012Validator.check_schema(esquemas[nombre])
    errores = [e.message[:120] for d in docs for e in Draft202012Validator(esquemas[nombre]).iter_errors(d)]
    ok(f"Esquema {nombre}", not errores, "; ".join(errores[:2]))
publicos = [r for r in s if r.startswith("v1/") and r != "v1/openapi.json"]
ok("Sin víctimas, radares ni minutos al hospital en la API", not any(re.search("fallecid|herid|radar|hospital", s[r]) for r in publicos))

# El catálogo apunta a ficheros que existen y no se deja ninguno
cat = json.loads(s["catalogo.jsonld"])
urls = [d["dcat:downloadURL"]["@id"].removeprefix(sitio.SITIO + "/") for c in cat["dcat:dataset"] for d in c["dcat:distribution"]]
ok("Catálogo: ficheros existentes y completos", all((WEB / u).is_file() for u in urls) and {f"datos/{f.name}" for f in (WEB / "datos").glob("*.csv")} <= set(urls), f"{len(urls)}")
ok("Catálogo: los minutos al hospital, con ODbL", all((d["dct:license"]["@id"] == sitio.ODBL) == ("hospital" in d["@id"]) for c in cat["dcat:dataset"] for d in c["dcat:distribution"]))

# Enlaces internos, anclas y política de seguridad
html = {str(f.relative_to(WEB)).replace("\\", "/"): f.read_text(encoding="utf-8") for f in WEB.rglob("*.html") if "leaflet" not in f.parts}
existe = lambda r: r in ("", "/") or any((WEB / x).is_file() for x in (r.strip("/"), r.strip("/") + ".html"))
rotos = []
for pagina, texto in html.items():
    for destino in re.findall(r'(?:href|src)="([^"]+)"', texto):
        if re.match(r"https?:|data:", destino) and not destino.startswith(sitio.SITIO):
            continue
        ruta, _, ancla = unquote(destino.removeprefix(sitio.SITIO).replace("&amp;", "&")).partition("#")
        ruta = ruta.split("?")[0]
        if not existe(ruta):
            rotos.append(f"{pagina}: {destino}")
        elif ancla:
            otra = pagina if not ruta else "index.html" if ruta == "/" else ruta.strip("/") + ".html"
            if f'id="{ancla}"' not in html[otra]:
                rotos.append(f"{pagina}: {destino}")
ok("Enlaces internos y anclas", not rotos, f"{len(html)} páginas; {rotos[:3]}")
desvios = [x.split() for x in leer("_redirects").splitlines()]
sueltos = [r for r, x in s.items() if r.endswith(".html") and r != "documentacion-api.html" and "\\n" in x]
ok("Sin saltos de línea escritos como texto", not sueltos, f"{sueltos[:3]}")
ok("Direcciones que redirigen", desvios and all(existe(b) and not (WEB / (a.strip("/") + ".html")).exists() for a, b, _ in desvios), f"{len(desvios)}")
ok("Mapa del sitio", all(existe(u.removeprefix(sitio.SITIO)) for u in re.findall("<loc>(.*?)</loc>", s["sitemap.xml"])))
ok("Sin estilos ni código dentro del HTML", not [p for p, x in html.items() if re.search(r"<style| style=|<script(?! src| type=\"module\" src)| on[a-z]+=", x)])
titulos = [re.search("<title>(.*?)</title>", x)[1] for x in html.values()]
ok("Títulos distintos", len(set(titulos)) == len(titulos))
ok("Vista previa al compartir", all('property="og:image"' in x and 'rel="canonical"' in x for p, x in html.items() if p != "404.html") and (WEB / "compartir.png").is_file())
doc = s["documentacion-api.html"]
ok("Documentación de la API: todas las direcciones", all(f'data-ruta="{r}"' in doc for r in api["paths"]))
ok("Estilos con versión en todas las páginas", all("estilo.css?v=" in x for x in html.values()))
# Municipios, novedades, evolución y personas
muni = {r: x for r, x in s.items() if r.startswith("municipio/")}
ok("Una página para cada uno de los 88 municipios", len(muni) == 88 == a.cityTown.nunique() + len(analisis.sin_registro()) and sum(m["accidentes"] for m in analisis.municipios().values()) == a.cityTown.notna().sum(), f"{len(muni)}")
m_api = json.loads(s["v1/municipios.json"])["municipios"]
ok("API de municipios: suma y códigos", sum(m["accidentes"] for m in m_api) == a.cityTown.notna().sum() and len({m["codigo"] for m in m_api}) == 88
   and all(sum(m["por_carretera"].values()) == sum(m["por_tipo"].values()) == m["accidentes"] for m in m_api))
nov = analisis.novedades()["semanas"]
ok("Novedades: semanas completas y seguidas", all(date.fromisoformat(x["desde"]).weekday() == 0 and (date.fromisoformat(x["hasta"]) - date.fromisoformat(x["desde"])).days == 6 for x in nov)
   and all(date.fromisoformat(x["desde"]) - date.fromisoformat(y["hasta"]) == timedelta(days=1) for x, y in zip(nov, nov[1:])) and nov[0]["hasta"] <= tools.FIN)
ok("Novedades: accidentes de cada semana", all(x["accidentes"] == ((a.fecha >= x["desde"]) & (a.fecha <= x["hasta"])).sum() for x in nov))
canal = ElementTree.fromstring(s["novedades.xml"])
ok("Canal de novedades: XML válido con una entrada por semana", len(canal.findall("{http://www.w3.org/2005/Atom}entry")) == len(nov))
# la razón de la N-1, vuelta a calcular de otra manera
dias = [str(f)[:10] for f in pd.date_range(tools.PERIODOS[0][0], tools.FIN) if tools._observado(pd.Series([str(f)[:10]])).iloc[0]]
n1, corte = a[a.road == "N-1"].fecha.tolist(), tools.PERIODOS[-1][0]
num = den = 0
for mes in {f[5:7] for f in dias}:
    d0, d1 = (sum(f[5:7] == mes and (f >= corte) == p for f in dias) for p in (False, True))
    n0, n1m = (sum(f[5:7] == mes and (f >= corte) == p for f in n1) for p in (False, True))
    num += n1m * d0 / (d0 + d1)
    den += n0 * d1 / (d0 + d1)
c = next(x for x in analisis.evolucion()["carreteras"] if x["road"] == "N-1")
ok("Evolución de la N-1, por otro camino", abs(num / den - c["razon"]) < .006 and c["ic"][0] <= c["razon"] <= c["ic"][1] and c["antes"] + c["ahora"] == len(n1), f"{num / den:.3f}")
ok("Evolución: el resultado concuerda con el intervalo", all((x["sentido"] == "igual") == (x["ic"][0] <= 1 <= x["ic"][1]) for k in ("carreteras", "tramos") for x in analisis.evolucion()[k]))
p = analisis.personas()
ok("Personas: sexo y tipo suman lo mismo", sum(x["implicadas"] for x in p["sexo"]) == sum(x["implicadas"] for x in p["persona"]), f"{sum(x['implicadas'] for x in p['sexo'])}")
ok("Icono en todas las páginas", all('href="/icono.svg"' in x for x in html.values()))
# en la documentación, /{carretera}.json es la forma de escribir la dirección
ok("Ningún valor sin rellenar", not [p for p, x in html.items() if re.search(r"\bnan\b|\bNone\b|\binf\b|\{[a-z_]+\}", x if p != "documentacion-api.html" else x.replace("/{carretera}.json", ""))])

print(f"\n{'TODO OK' if not fallos else 'FALLAN ' + str(len(fallos))}: {len(fallos)} fallos")
sys.exit(1 if fallos else 0)
