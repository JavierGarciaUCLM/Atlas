"""Páginas por carretera y datos abiertos en formatos estándar, a partir de los mismos cálculos que usa el asistente.
Son ficheros estáticos dentro de web/. Los escribe 3_generar_web.py; pruebas_sitio.py los comprueba. Sin red ni claves."""
import hashlib
import json
import re
from datetime import date, timedelta
from html import escape
from pathlib import Path

import pandas as pd

import analisis
import tools
from analisis import direccion
from tools import ANUARIO, DIAS, FIN, MIN_TASA, PERIODO, SUMAS, TRAFICO, fecha_texto

WEB = Path(__file__).parent / "web"
A_MANO = ["index.html", "datos-abiertos.html", "404.html"]   # páginas escritas a mano: aquí solo se les pone la versión
SITIO = "https://atlas.javiergarciatercero.es"
CC, ODBL = "https://creativecommons.org/licenses/by/4.0/", "https://opendatacommons.org/licenses/odbl/1-0/"
IMD = "https://www.gipuzkoairekia.eus"
NOMBRE = re.compile(r"[A-Z]+-\d+[A-Z]?")   # deja fuera los ramales de enlace del anuario (GI-636-H, N-1-445)
MIN_LLUVIA = 40     # accidentes para comparar días con y sin lluvia, el mismo mínimo que por tipo de accidente
MIN_VICTIMAS = 5    # accidentes con víctimas para dar página a una carretera que el registro no cubre
CLASES = {"alta": "Por encima", "baja": "Por debajo", "no_concluyente": "No se distingue"}
CAMBIOS_API = {"menos": "baja", "mas": "sube", "igual": "no_se_distingue"}
CLASES_API = {"alta": "por_encima", "baja": "por_debajo", "no_concluyente": "no_se_distingue"}


def num(v, dec=0):
    return f"{v:,.{dec}f}".replace(",", " ").replace(".", ",").replace(" ", ".")


def cuantos(n, uno, varios):
    return f"{num(n)} {uno if n == 1 else varios}"


def tramos():
    """Una fila por km con accidentes: las mismas cifras que el mapa sin filtros."""
    a = tools._accidentes().dropna(subset=["road", "km"])
    ind = tools._tramos().set_index(["road", "km"])
    filas = []
    for (road, km), g in a.groupby(["road", "km"]):
        i, n = ind.loc[(road, km)], len(g)
        imd = None if pd.isna(i.imd) else float(i.imd)
        f = {"carretera": road, "km": int(km), "accidentes": n, "imd": imd, "tasa": None, "ic": None, "clase": None,
             "lat": round(float(g.latitude.mean()), 5), "lon": round(float(g.longitude.mean()), 5),
             "municipio": None, "hospital": i.hospital, "min": float(i.min_hospital)}
        m = g.cityTown.dropna().value_counts()
        if len(m):
            f["municipio"] = sorted(m[m == m.max()].index)[0]   # el más frecuente; en empate, por orden alfabético
        if imd and n >= MIN_TASA:
            t, lo, hi = tools._tasa(n, imd)
            f["tasa"], f["ic"] = round(t, 2), [round(lo, 2), round(hi, 2)]
            f["clase"] = tools._clase(imd, f["ic"])
        filas.append(f)
    return filas


# ---------- datos abiertos ----------

def publico(t):
    """Los campos de un tramo que se publican. Sin minutos al hospital: derivan de OpenStreetMap y van aparte, con ODbL."""
    return {"km": t["km"], "municipio": t["municipio"], "accidentes": t["accidentes"],
            "vehiculos_dia": None if t["imd"] is None else round(t["imd"]), "tasa": t["tasa"], "tasa_ic95": t["ic"],
            "comparacion": CLASES_API.get(t["clase"]), "latitud": t["lat"], "longitud": t["lon"]}


def cabecera():
    return {"periodos": [list(p) for p in tools.PERIODOS], "dias_observados": DIAS, "actualizado": PERIODO["actualizado"],
            "licencia": CC, "atribucion": "ATLAS (GIE Labs), con datos de Open Data Euskadi y Gipuzkoa Irekia"}


def ficha(road, filas):
    a = tools._accidentes()
    a = a[a.road == road]
    r = tools._lluvia(road) if len(a) >= MIN_LLUVIA else ""
    return {"carretera": road, **cabecera(), "accidentes": len(a),
            "por_anio": {k: int(v) for k, v in a.fecha.str[:4].value_counts().sort_index().items()},
            "por_tipo": {k: int(v) for k, v in a.cause.value_counts().sort_index().sort_values(ascending=False, kind="stable").items()},
            "lluvia": resumen_lluvia(r),
            "tramos": [publico(t) for t in filas]}


def cambio_api(c):
    return c and {"accidentes_antes": c["antes"], "accidentes_ahora": c["ahora"], "razon": c["razon"], "ic95": c["ic"], "resultado": CAMBIOS_API[c["sentido"]]}


def evolucion_api():
    e = analisis.evolucion()
    return {**cabecera(), "dias_antes": e["total"]["dias_antes"], "dias_ahora": e["total"]["dias_ahora"], "total": cambio_api(e["total"]),
            "carreteras": [{"carretera": c["road"], **cambio_api(c)} for c in e["carreteras"]],
            "tramos": [{"carretera": c["road"], "km": c["km"], **cambio_api(c)} for c in e["tramos"]]}


def municipios_api():
    a, filas = tools._accidentes(), []
    for cod, nombre in {**{c: m["nombre"] for c, m in analisis.municipios().items()}, **analisis.sin_registro()}.items():
        g = a[a.cityTown == nombre]
        filas.append({"codigo": cod, "municipio": nombre, "accidentes": len(g),
                      "por_carretera": {k: int(v) for k, v in g.road.value_counts().sort_index().sort_values(ascending=False, kind="stable").items()},
                      "por_tipo": {k: int(v) for k, v in g.cause.value_counts().sort_index().sort_values(ascending=False, kind="stable").items()},
                      "evolucion": cambio_api(analisis.cambio(g)), "pagina": f"{SITIO}/municipio/{direccion(nombre)}"})
    return {**cabecera(), "municipios": sorted(filas, key=lambda f: direccion(f["municipio"]))}


COLUMNAS_CAMBIO = ["accidentes_antes", "accidentes_ahora", "razon", "ic95_inf", "ic95_sup", "resultado"]


def csv(columnas, filas):
    return pd.DataFrame(filas, columns=columnas).to_csv(index=False, lineterminator="\n")


def fila_cambio(c):
    return [c["accidentes_antes"], c["accidentes_ahora"], c["razon"], *c["ic95"], c["resultado"]] if c else [None] * 6


def geojson(ts):
    return {"type": "FeatureCollection", **cabecera(), "features": [
        {"type": "Feature", "id": f"{t['carretera']}_{t['km']}", "geometry": {"type": "Point", "coordinates": [t["lon"], t["lat"]]},
         "properties": {"carretera": t["carretera"], **{k: v for k, v in publico(t).items() if k not in ("latitud", "longitud")}}} for t in ts]}


# Explicación de cada campo que no la lleva ya en su esquema
CAMPOS = {
    "actualizado": "Fecha de la última actualización.", "dias_observados": "Días con registro, sin contar los huecos de la fuente.",
    "licencia": "Licencia de estos datos.", "atribucion": "Cómo citarlos.", "carretera": "Nombre de la carretera.",
    "carreteras": "Una entrada por carretera, de más a menos accidentes.", "accidentes": "Accidentes registrados en todo el periodo.",
    "datos": "Dirección de los datos de esa carretera.", "pagina": "Dirección de su página en ATLAS.",
    "por_anio": "Accidentes de cada año. Los años no cubren los mismos meses.", "por_tipo": "Accidentes de cada tipo.",
    "dias_antes": "Días con registro del primer periodo.", "dias_ahora": "Días con registro del segundo.",
    "accidentes_antes": "Accidentes del primer periodo.", "accidentes_ahora": "Accidentes del segundo periodo, que no dura lo mismo.",
    "total": "Todas las carreteras juntas.", "municipios": "Los 88 municipios de Gipuzkoa, por orden alfabético.",
    "codigo": "Código INE del municipio, para cruzarlo con otras fuentes.", "por_carretera": "Accidentes en cada carretera del municipio.",
    "resultado": "sube o baja solo si el intervalo no incluye el 1.",
    "accidentes_con_lluvia": "Accidentes en días con 1 mm o más.", "accidentes_sin_lluvia": "Accidentes en el resto de días.",
    "latitud": "Latitud, en grados (WGS 84).", "longitud": "Longitud, en grados (WGS 84).",
    "type": "Tipo de objeto GeoJSON.", "features": "Una entrada por tramo de 1 km.", "id": "Carretera y km, por ejemplo N-1_445.",
    "geometry": "Posición del tramo.", "coordinates": "Longitud y latitud, en ese orden (WGS 84).", "properties": "Datos del tramo."}


def describir(esquema):
    for nombre, p in esquema.get("properties", {}).items():
        if "description" not in p:
            p["description"] = ("Un tramo de 1 km por entrada." if p.get("type") == "array" else "Número de tramos de 1 km con accidentes.") \
                if nombre == "tramos" else CAMPOS[nombre]
        describir(p)
        describir(p.get("items", {}))


def openapi():
    nulo = lambda tipo, **k: {"type": [tipo, "null"], **k}
    ic = {"type": ["array", "null"], "items": {"type": "number"}, "minItems": 2, "maxItems": 2, "description": "Intervalo de confianza del 95 %: límite inferior y superior."}
    tramo = {"km": {"type": "integer", "description": "Punto kilométrico: el tramo va de ese km al siguiente."},
             "municipio": nulo("string", description="Municipio más frecuente en los accidentes del tramo."),
             "accidentes": {"type": "integer"}, "vehiculos_dia": nulo("integer", description="Intensidad media diaria. null si no hay dato."),
             "tasa": nulo("number", description=f"Accidentes por millón de vehículos-km. null con menos de {MIN_TASA} accidentes o sin dato de tráfico."),
             "tasa_ic95": ic, "comparacion": {"type": ["string", "null"], "enum": [*CLASES_API.values(), None],
                                              "description": "El intervalo de la tasa frente a la tasa conjunta de las vías con tráfico parecido."}}
    comun = {"periodos": {"type": "array", "items": {"type": "array", "items": {"type": "string", "format": "date"}}, "description": "Fechas con registro en la fuente."},
             "dias_observados": {"type": "integer"}, "actualizado": {"type": "string", "format": "date"},
             "licencia": {"type": "string", "format": "uri"}, "atribucion": {"type": "string"}}
    obj = lambda p, req=None: {"type": "object", "required": req or list(p), "properties": p}
    lista = lambda x: {"type": "array", "items": x}
    contadores = {"type": "object", "additionalProperties": {"type": "integer"}}
    razon = {"accidentes_antes": {"type": "integer"}, "accidentes_ahora": {"type": "integer"}, "ic95": ic, "resultado": {"type": "string", "enum": list(CAMBIOS_API.values())},
             "razon": {"type": "number", "description": "Accidentes por día del segundo periodo divididos entre los del primero, comparando cada mes con el mismo mes."}}
    ref = lambda n: {"$ref": f"#/components/schemas/{n}"}
    ok = lambda n, tipo="application/json": {"200": {"description": "Correcto", "content": {tipo: {"schema": ref(n)}}}}
    api = {
        "openapi": "3.1.0",
        "info": {"title": "Datos abiertos de ATLAS", "version": "1.0.0", "license": {"name": "CC BY 4.0", "url": CC},
                 "description": "Accidentes registrados en las carreteras de Gipuzkoa por tramo de 1 km, con el tráfico y la tasa. Son ficheros "
                                "estáticos, sin clave ni registro, que se actualizan cada semana. El número de accidentes no mide el peligro, "
                                "y con intervalos solapados no se puede decir qué tramo es más peligroso."},
        "servers": [{"url": SITIO}],
        "paths": {
            "/v1/carreteras.json": {"get": {"operationId": "carreteras", "summary": "Carreteras con accidentes registrados", "responses": ok("Carreteras")}},
            "/v1/carreteras/{carretera}.json": {"get": {
                "operationId": "carretera", "summary": "Una carretera: accidentes por año y tipo, lluvia y tramos de 1 km",
                "parameters": [{"name": "carretera", "in": "path", "required": True, "schema": {"type": "string"}, "example": "N-1",
                                "description": "Nombre tal como aparece en /v1/carreteras.json, en mayúsculas."}],
                "responses": {**ok("Carretera"), "404": {"description": "La carretera no está en el registro"}}}},
            "/v1/tramos.geojson": {"get": {"operationId": "tramos", "summary": "Todos los tramos de 1 km con accidentes, en GeoJSON",
                                           "responses": ok("Tramos", "application/geo+json")}},
            "/v1/municipios.json": {"get": {"operationId": "municipios", "summary": "Los 88 municipios: accidentes por carretera y tipo, y si han cambiado",
                                            "responses": ok("Municipios")}},
            "/v1/evolucion.json": {"get": {"operationId": "evolucion", "summary": "Si hay más o menos accidentes que antes, por carretera y tramo",
                                           "responses": ok("Evolucion")}}},
        "components": {"schemas": {
            "Carreteras": obj({**comun, "carreteras": lista(obj({"carretera": {"type": "string"}, "accidentes": {"type": "integer"},
                               "tramos": {"type": "integer"}, "datos": {"type": "string", "format": "uri"}, "pagina": {"type": "string", "format": "uri"}}))}),
            "Carretera": obj({"carretera": {"type": "string"}, **comun, "accidentes": {"type": "integer"}, "por_anio": contadores, "por_tipo": contadores,
                              "lluvia": {"type": ["object", "null"], "description": "Veces más accidentes por día con 1 mm o más que sin lluvia. Asociación, no causa. null con menos de " + str(MIN_LLUVIA) + " accidentes.",
                                         "properties": {"razon": {"type": "number", "description": "Accidentes por día con lluvia, divididos entre los de un día sin lluvia."}, "ic95": ic, "accidentes_con_lluvia": {"type": "integer"},
                                                        "accidentes_sin_lluvia": {"type": "integer"}}},
                              "tramos": lista(obj({**tramo, "latitud": {"type": "number"}, "longitud": {"type": "number"}}))}),
            "Municipios": obj({**comun, "municipios": lista(obj({
                "codigo": {"type": "string"}, "municipio": {"type": "string", "description": "Nombre del municipio."},
                "accidentes": {"type": "integer", "description": "Accidentes registrados. Un 0 quiere decir que el registro no recoge ninguno, no que no los haya."},
                "por_carretera": contadores, "por_tipo": contadores,
                "evolucion": {"type": ["object", "null"], "description": f"El periodo más reciente frente al anterior. null con menos de {analisis.MIN_CAMBIO} accidentes.", "properties": razon},
                "pagina": {"type": "string", "format": "uri"}}))}),
            "Evolucion": obj({**comun, "dias_antes": {"type": "integer"}, "dias_ahora": {"type": "integer"}, "total": obj(razon),
                              "carreteras": lista(obj({"carretera": {"type": "string"}, **razon})),
                              "tramos": lista(obj({"carretera": {"type": "string"}, "km": tramo["km"], **razon}))}),
            "Tramos": obj({"type": {"const": "FeatureCollection"}, **comun, "features": lista(obj({
                "type": {"const": "Feature"}, "id": {"type": "string"},
                "geometry": obj({"type": {"const": "Point"}, "coordinates": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}}),
                "properties": obj({"carretera": {"type": "string"}, **tramo})}))})}}}
    api = json.loads(json.dumps(api))   # copia: varios esquemas comparten trozos
    for e in api["components"]["schemas"].values():
        describir(e)
    return api


def dcat():
    """Catálogo DCAT 3 en JSON-LD, con el vocabulario europeo de temas, frecuencias y formatos."""
    ue = "http://publications.europa.eu/resource/authority/"
    es = lambda t: {"@language": "es", "@value": t}
    fecha = lambda f: {"@type": "xsd:date", "@value": f}
    tipos = {"csv": ("text/csv", "CSV"), "geojson": ("application/geo+json", "GEOJSON"), "json": ("application/json", "JSON")}

    def dist(ruta, titulo, licencia=CC):
        mime, formato = tipos[ruta.rsplit(".", 1)[1]]
        return {"@type": "dcat:Distribution", "@id": f"{SITIO}{ruta}", "dct:title": es(titulo), "dcat:accessURL": {"@id": f"{SITIO}/datos-abiertos"},
                "dcat:downloadURL": {"@id": f"{SITIO}{ruta}"}, "dct:license": {"@id": licencia},
                "dcat:mediaType": {"@id": f"https://www.iana.org/assignments/media-types/{mime}"}, "dct:format": {"@id": f"{ue}file-type/{formato}"}}

    def conjunto(ident, titulo, texto, claves, fuentes, dists, desde, hasta, frecuencia="WEEKLY"):
        return {"@type": "dcat:Dataset", "@id": f"{SITIO}/datos-abiertos#{ident}", "dct:identifier": ident, "dct:title": es(titulo),
                "dct:description": es(texto), "dcat:keyword": [es(c) for c in claves], "dcat:theme": {"@id": f"{ue}data-theme/TRAN"},
                "dct:publisher": {"@id": f"{SITIO}/#gie-labs"}, "dct:language": {"@id": f"{ue}language/SPA"},
                "dct:spatial": {"@id": "http://data.europa.eu/nuts/code/ES212"}, "dct:accrualPeriodicity": {"@id": f"{ue}frequency/{frecuencia}"},
                "dct:temporal": {"@type": "dct:PeriodOfTime", "dcat:startDate": fecha(desde), "dcat:endDate": fecha(hasta)},
                "dct:modified": fecha(PERIODO["actualizado"]), "dct:source": [{"@id": f} for f in fuentes], "dcat:distribution": dists}

    inicio = tools.PERIODOS[0][0]
    return {
        "@context": {"dcat": "http://www.w3.org/ns/dcat#", "dct": "http://purl.org/dc/terms/", "foaf": "http://xmlns.com/foaf/0.1/", "xsd": "http://www.w3.org/2001/XMLSchema#"},
        "@type": "dcat:Catalog", "@id": f"{SITIO}/datos-abiertos", "dct:title": es("Datos abiertos de ATLAS"),
        "dct:description": es("Accidentes registrados en las carreteras de Gipuzkoa cruzados con tráfico, lluvia y hospitales."),
        "dct:publisher": {"@type": "foaf:Agent", "@id": f"{SITIO}/#gie-labs", "foaf:name": "GIE Labs"}, "foaf:homepage": {"@id": f"{SITIO}/"},
        "dct:license": {"@id": CC}, "dct:language": {"@id": f"{ue}language/SPA"}, "dct:modified": fecha(PERIODO["actualizado"]),
        "dcat:service": {"@type": "dcat:DataService", "@id": f"{SITIO}/v1/openapi.json", "dct:title": es("API de datos de ATLAS"),
                         "dcat:endpointURL": {"@id": f"{SITIO}/v1/"}, "dcat:endpointDescription": {"@id": f"{SITIO}/v1/openapi.json"}, "foaf:page": {"@id": f"{SITIO}/documentacion-api"},
                         "dct:license": {"@id": CC}, "dcat:servesDataset": [{"@id": f"{SITIO}/datos-abiertos#tramos"}]},
        "dcat:dataset": [
            conjunto("tramos", "Tramos de 1 km: accidentes, tráfico y tasa",
                     "Accidentes registrados por tramo de 1 km, vehículos al día y accidentes por millón de vehículos-km con su intervalo de confianza.",
                     ["accidentes", "carreteras", "tráfico", "seguridad vial"], [TRAFICO, IMD],
                     [dist("/v1/tramos.geojson", "Tramos (GeoJSON)"), dist("/v1/carreteras.json", "Lista de carreteras (JSON)"),
                      dist("/datos/tramos_trafico_tasa.csv", "Tráfico y tasa por tramo (CSV)")], inicio, FIN),
            conjunto("municipios", "Accidentes por municipio", "Accidentes registrados en cada uno de los 88 municipios de Gipuzkoa, con su código INE, por carretera y tipo.",
                     ["accidentes", "municipios", "seguridad vial"], [TRAFICO], [dist("/v1/municipios.json", "Municipios (JSON)"), dist("/datos/municipios.csv", "Municipios (CSV)")], inicio, FIN),
            conjunto("evolucion", "Evolución de los accidentes",
                     f"Accidentes por día del periodo más reciente frente al anterior, con su intervalo de confianza, en las carreteras y los tramos con {analisis.MIN_CAMBIO} accidentes o más.",
                     ["accidentes", "evolución", "seguridad vial"], [TRAFICO], [dist("/v1/evolucion.json", "Evolución (JSON)"), dist("/datos/evolucion.csv", "Evolución (CSV)")], inicio, FIN),
            conjunto("accidentes", "Accidentes registrados, con la lluvia de su estación más cercana",
                     "Un accidente por fila: fecha y hora, tipo, carretera, km, municipio, coordenadas, lluvia y estado estimado de la calzada.",
                     ["accidentes", "carreteras", "lluvia"], [TRAFICO, "https://opendata.euskadi.eus"], [dist("/datos/accidentes_gipuzkoa.csv", "Accidentes (CSV)")], inicio, FIN),
            conjunto("lluvia", "Lluvia diaria por estación", "Precipitación diaria de las estaciones de Euskalmet más cercanas a los accidentes.",
                     ["lluvia", "meteorología"], ["https://opendata.euskadi.eus"], [dist("/datos/lluvia_diaria_gipuzkoa.csv", "Lluvia diaria (CSV)")],
                     inicio, tools.LLUVIA_HASTA, "MONTHLY"),
            conjunto("hospitales", "Minutos en coche al hospital", "Minutos hasta el hospital más cercano y hasta el H. U. Donostia. No son tiempos de ambulancia.",
                     ["hospitales", "carreteras"], ["https://www.openstreetmap.org"],
                     [dist("/datos/tramos_minutos_hospital.csv", "Desde los tramos con accidentes (CSV)", ODBL),
                      dist("/datos/kilometros_minutos_hospital.csv", "Desde cada kilómetro (CSV)", ODBL)], inicio, FIN, "IRREG"),
            conjunto("kilometros", "Ficha de cada kilómetro", "Túneles, puentes, rotondas, enlaces, curvas, pendiente y tráfico de cada kilómetro.",
                     ["carreteras", "trazado"], [IMD], [dist("/datos/kilometros_ficha.csv", "Ficha por kilómetro (CSV)")], inicio, FIN, "IRREG")]}


# ---------- páginas ----------

def con_version(texto):
    """Añade a los estilos y programas una marca de su contenido (?v=...): al cambiar, ningún navegador usa la copia vieja."""
    def poner(m):
        contenido = (WEB / m[2]).read_text(encoding="utf-8")
        return f'{m[1]}{m[2]}?v={hashlib.sha256(contenido.encode()).hexdigest()[:8]}"'
    return re.sub(r'((?:href|src)="/?)(estilo\.css|app\.js|documentacion-api\.js|ficha\.js|lista\.js)(?:\?v=\w+)?"', poner, texto)


def pagina(ruta, titulo, descripcion, cuerpo, encabezado, entrada, programa="", cabeza=""):
    t, d = escape(titulo), escape(descripcion)
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{t}</title>
<meta name="description" content="{d}">
<meta name="theme-color" content="#131211">
<link rel="canonical" href="{SITIO}{ruta}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="ATLAS">
<meta property="og:locale" content="es_ES">
<meta property="og:title" content="{t}">
<meta property="og:description" content="{d}">
<meta property="og:url" content="{SITIO}{ruta}">
<meta property="og:image" content="{SITIO}/compartir.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="ATLAS: ¿Dónde hay que actuar en las carreteras de Gipuzkoa?">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="/favicon.ico" sizes="32x32">
<link rel="icon" href="/icono.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/icono-180.png">
{cabeza}<link rel="stylesheet" href="/estilo.css">
</head>
<body>
<a class="saltar" href="#contenido">Saltar al contenido</a>
<header class="cabecera">
  <div class="ancho">
    <p class="marca"><a href="/">ATLAS</a> <span lang="en">Accident Trends and Location Analysis System</span></p>
    <h1>{escape(encabezado)}</h1>
    <p class="entrada">{entrada}</p>
  </div>
</header>
<nav class="indice indice-corto" aria-label="ATLAS">
  <ul class="ancho">
    <li><a href="/">Mapa y asistente</a></li>
    <li><a href="/municipios">Municipios</a></li>
    <li><a href="/carreteras">Carreteras</a></li>
    <li><a href="/novedades">Novedades</a></li>
    <li><a href="/datos-abiertos">Datos abiertos</a></li>
  </ul>
</nav>
<main class="ancho" id="contenido" tabindex="-1">
{cuerpo}
</main>
<footer class="pie">
  <div class="ancho">
    <p>Datos actualizados el {fecha_texto(PERIODO['actualizado'])}, con accidentes hasta el {fecha_texto(FIN)}. Fuentes: Open Data Euskadi,
      Gipuzkoa Irekia y © colaboradores de OpenStreetMap.</p>
    <p>© 2026 GIE Labs. Textos y datos elaborados con licencia <a href="{CC}deed.es">CC BY 4.0</a>, salvo los minutos al hospital,
      que derivan de OpenStreetMap y van con licencia ODbL 1.0.</p>
  </div>
</footer>
{programa}</body>
</html>
"""


def tabla(ident, titulo, columnas, filas, atributos=None):
    """columnas: [(texto, es_numero)]; la primera celda de cada fila es su cabecera. Las celdas llegan ya escapadas."""
    cab = "".join(f'<th scope="col"{" class=num" if n else ""}>{c}</th>' for c, n in columnas)
    cuerpo = "\n".join(f"<tr{a}>" + f'<th scope="row">{f[0]}</th>' + "".join(
        f'<td{" class=num" if columnas[i][1] else ""}>{v}</td>' for i, v in enumerate(f) if i) + "</tr>"
        for f, a in zip(filas, atributos or [""] * len(filas)))
    return (f'<h2 id="{ident}">{titulo}</h2>\n<div class="tabla-caja" tabindex="0" role="region" aria-labelledby="{ident}">\n<table>\n'
            f"<thead><tr>{cab}</tr></thead>\n<tbody>\n{cuerpo}\n</tbody>\n</table>\n</div>")


def barras(filas):
    """Accidentes km a km a lo largo de la carretera. La tabla que sigue lleva las mismas cifras."""
    ini, fin = filas[0]["km"], filas[-1]["km"]
    total, tope = fin - ini + 1, max(f["accidentes"] for f in filas)
    ancho, alto, base = max(900, total * 12), 190, 160
    paso, y = (ancho - 40) / total, lambda n: round(base - 135 * n / tope, 1)
    cada = next(c for c in (1, 2, 5, 10, 20, 50) if total / c <= 14)
    s = [f'<line x1="34" x2="{ancho}" y1="{y(v)}" y2="{y(v)}"/><text x="28" y="{y(v) + 4}" text-anchor="end">{v}</text>' for v in sorted({0, tope})]
    s += [f'<rect x="{34 + (f["km"] - ini) * paso + 1:.1f}" y="{y(f["accidentes"])}" width="{min(paso - 2, 40):.1f}" height="{base - y(f["accidentes"]):.1f}">'
          f'<title>km {f["km"]}: {cuantos(f["accidentes"], "accidente", "accidentes")}</title></rect>' for f in filas]
    s += [f'<text x="{34 + (k - ini) * paso + min(paso, 42) / 2:.1f}" y="{base + 18}" text-anchor="middle">{k}</text>' for k in range(ini, fin + 1) if k % cada == 0 or total == 1]
    return (f'<div class="tabla-caja barras" tabindex="0" role="region" aria-label="Gráfico de accidentes por kilómetro. La tabla lleva las mismas cifras.">'
            f'<svg viewBox="0 0 {ancho} {alto}" width="{ancho}" height="{alto}" aria-hidden="true">{"".join(s)}</svg></div>'
            '<p class="nota">Accidentes registrados en cada punto kilométrico.</p>')


MAPA = ('<div id="mapa-ficha" class="mapa-ficha" role="region" aria-label="Mapa de los kilómetros con accidentes. La misma información está en la tabla que sigue." hidden></div>')
CON_MAPA = {"programa": '<script src="/leaflet/leaflet.js"></script>\n<script type="module" src="/ficha.js"></script>\n',
            "cabeza": '<link rel="stylesheet" href="/leaflet/leaflet.css">\n'}
def descargar(*cifras):
    """Botón del informe en PDF (informe.js). cifras: las que abren el informe, como (valor, qué es)."""
    return f'<button type="button" class="boton" id="descargar" data-cifras="{escape(json.dumps(cifras, ensure_ascii=False))}" hidden>Descargar informe en PDF</button>'



PARTES = f"{tools.PERIODOS[0][0][:4]}-{tools.PERIODOS[0][1][:4]}"


def punto(t, nombre):
    """Lo que ficha.js necesita para dibujar en el mapa la fila de un km."""
    return f' data-lat="{t["lat"]}" data-lon="{t["lon"]}" data-n="{t["accidentes"]}" data-nombre="{escape(nombre)}"'


def texto_cambio(a):
    """¿Hay más o menos accidentes que antes? Las dos partes del registro, comparadas mes a mes."""
    c = analisis.cambio(a)
    if not c:
        return (f'<h2 id="cambio">¿Ha cambiado?</h2>\n<p>Con menos de {analisis.MIN_CAMBIO} accidentes no se puede comparar un periodo con otro.</p>')
    fin = {"menos": "Se registran <strong>menos accidentes que antes</strong>.", "mas": "Se registran <strong>más accidentes que antes</strong>.",
           "igual": "Con estos datos <strong>no se distingue un cambio</strong>."}[c["sentido"]]
    return (f'<h2 id="cambio">¿Ha cambiado?</h2>\n<p>{fin} Desde el {fecha_texto(tools.PERIODOS[-1][0])} hay {num(c["razon"], 2)} veces los accidentes por día de {PARTES}, '
            f'comparando los mismos meses (IC95 {num(c["ic"][0], 2)}-{num(c["ic"][1], 2)}). Son {c["antes"]} accidentes en {c["dias_antes"]} días y {c["ahora"]} en {c["dias_ahora"]}.</p>\n'
            '<p class="nota">No dice por qué: puede influir el tiempo, el tráfico, una obra o cómo se registran los accidentes.</p>')


def resumen_lluvia(r):
    return None if isinstance(r, str) else {"razon": round(r["razon"], 2), "ic95": [round(r["ic_inf"], 2), round(r["ic_sup"], 2)],
                                            "accidentes_con_lluvia": r["acc_lluvia"], "accidentes_sin_lluvia": r["acc_seco"]}


def texto_lluvia(ll):
    return (f'<h2 id="lluvia">Con lluvia</h2>\n<p>Por día con 1 mm de lluvia o más se registran <strong>{num(ll["razon"], 2)} veces</strong> los accidentes de un día '
            f'sin lluvia (IC95 {num(ll["ic95"][0], 2)}-{num(ll["ic95"][1], 2)}): {ll["accidentes_con_lluvia"]} con lluvia y {ll["accidentes_sin_lluvia"]} sin ella.'
            + (" El intervalo incluye el 1, así que con estos datos no se distingue una diferencia." if ll["ic95"][0] <= 1 <= ll["ic95"][1] else "")
            + f' Es una asociación, no una causa. Lluvia medida hasta el {fecha_texto(tools.LLUVIA_HASTA)}.</p>')


def victimas(road):
    v = tools._victimas()
    v = v[v.road == road]
    if v.empty:
        return ""
    t, anios = v.groupby("anio")[SUMAS].sum(), f"{tools._victimas().anio.min()} a {tools._victimas().anio.max()}"
    filas = [[str(a), *(num(x) for x in r)] for a, r in zip(t.index, t.values.tolist())] + [["Total", *(num(x) for x in t.sum())]]
    return tabla("victimas", "Accidentes con víctimas", [("Año", 0), ("Accidentes con víctimas", 1), ("Fallecidas", 1), ("Heridas graves", 1), ("Heridas leves", 1)], filas) + \
        (f'\n<p class="nota">De {anios}, según el <a href="{ANUARIO}">Anuario Estadístico de Accidentes de Tráfico de Euskadi</a>. Es otra fuente y otro '
         "periodo que el registro de incidencias, así que las dos cifras no se pueden restar ni sumar.</p>")


def pagina_carretera(road, f, filas):
    r, n = escape(road), f["accidentes"]
    peor = sorted(filas, key=lambda t: (-t["accidentes"], t["km"]))[0]
    desde = tools.PERIODOS[0][0][:4]
    entrada = (f"<strong>{cuantos(n, 'accidente registrado', 'accidentes registrados')}</strong> desde {desde}, en {cuantos(len(filas), 'kilómetro distinto', 'kilómetros distintos')}."
               + (f" El kilómetro con más accidentes es el <strong>{peor['km']}</strong>, con {peor['accidentes']}." if peor["accidentes"] >= MIN_TASA else ""))
    unico = peor["accidentes"] >= MIN_TASA and sum(t["accidentes"] == peor["accidentes"] for t in filas) == 1
    boton = descargar((num(n), f"accidentes registrados desde {desde}" if n > 1 else f"accidente registrado desde {desde}"),
                      (num(len(filas)), "kilómetros con accidentes" if len(filas) > 1 else "kilómetro con accidentes"),
                      *([(f"km {peor['km']}", f"donde más se registran: {peor['accidentes']}")] if unico and len(filas) > 1 else []))
    p = [f'<p class="acciones"><a class="boton" href="/?carretera={r}&amp;min=1#t-decisiones">Ver la {r} en el mapa</a> '
         f'<a class="boton" href="/v1/carreteras/{r}.json">Descargar sus datos (JSON)</a> {boton}</p>', MAPA]
    if len(filas) > 1:
        p.append('<h2 id="kilometros">Dónde ocurren</h2>\n' + barras(filas))
    corredores = [c for c in tools._corredores() if c["road"] == road]
    p.append(tabla("tramos", "Kilómetro a kilómetro", [("Km", 0), ("Municipio de la vía", 0), ("Accidentes", 1), ("Tasa por millón de vehículos-km (IC95)", 1),
                   ("Frente a vías con tráfico parecido", 0), ("Vehículos al día", 1), ("Minutos al hospital más cercano", 1)],
                   [[f"{r} km {t['km']}", escape(t["municipio"] or "sin dato"), num(t["accidentes"]),
                     f"{num(t['tasa'], 2)} ({num(t['ic'][0], 2)}-{num(t['ic'][1], 2)})" if t["ic"] else
                     "sin dato de tráfico" if t["imd"] is None else f"no se calcula con menos de {MIN_TASA} accidentes",
                     CLASES.get(t["clase"], "—"), "sin dato" if t["imd"] is None else num(t["imd"]),
                     f"{num(t['min'], 1)}<small>{escape(t['hospital'])}</small>"] for t in filas], [punto(t, f"{road} km {t['km']}") for t in filas]))
    p.append('<p class="nota">El número de accidentes indica dónde se concentran, no qué tramo es más peligroso: para eso hay que tener en cuenta el tráfico. '
             "Si los intervalos de dos tramos se solapan, los datos no permiten decir cuál es más peligroso. Los minutos son en coche y sin tráfico: "
             "no son tiempos de ambulancia.</p>")
    for c in corredores:
        p.append(f"<p>Del km {c['km_ini']} al {c['km_fin']}, seguidos: {c['n']} accidentes y una tasa de <strong>{num(c['tasa'], 2)}</strong> por millón de "
                 f"vehículos-km (IC95 {num(c['ic'][0], 2)}-{num(c['ic'][1], 2)}). Frente a vías con tráfico parecido: {CLASES[c['clase']].lower()}.</p>")
    a = tools._accidentes()
    p.append(texto_cambio(a[a.road == road]))
    if f["lluvia"]:
        p.append(texto_lluvia(f["lluvia"]))
    p.append(tabla("tipos", "Tipos de accidente", [("Tipo", 0), ("Accidentes", 1)], [[escape(k), num(v)] for k, v in f["por_tipo"].items()]))
    p.append(victimas(road))
    p.append(f'<p class="nota">Registro de incidencias de la <a href="{TRAFICO}">API de tráfico de Open Data Euskadi</a>, con '
             f'<a href="/#t-metodo">estos límites</a>. Por año: ' + "; ".join(f"{k}, {num(v)}" for k, v in f["por_anio"].items())
             + ". Los años no cubren los mismos meses, así que no son comparables.</p>")
    return pagina(f"/carretera/{road}", f"Accidentes en la {road} · ATLAS",
                  f"{cuantos(n, 'accidente registrado', 'accidentes registrados')} en la {road} (Gipuzkoa) desde {desde}, kilómetro a kilómetro, con el tráfico y los minutos al hospital.",
                  "\n".join(x for x in p if x), f"Accidentes en la {road}", entrada, **CON_MAPA)


FRANJAS = [("De 0 a 6 h", 0, 6), ("De 6 a 12 h", 6, 12), ("De 12 a 18 h", 12, 18), ("De 18 a 24 h", 18, 24)]


def pagina_municipio(m, a, ts):
    """a: accidentes del municipio; ts: {(carretera, km): tramo entero}."""
    nombre, n = escape(m["nombre"]), len(a)
    por_km = a.dropna(subset=["km"]).groupby(["road", "km"]).agg(n=("incidenceId", "size"), lat=("latitude", "mean"), lon=("longitude", "mean")).reset_index()
    por_km = por_km.sort_values(["n", "road", "km"], ascending=[False, True, True])
    vias = a.road.value_counts().sort_index().sort_values(ascending=False, kind="stable")
    desde = tools.PERIODOS[0][0][:4]
    entrada = f"<strong>{cuantos(n, 'accidente registrado', 'accidentes registrados')}</strong> desde {desde} en {cuantos(len(vias), 'carretera', 'carreteras')} del municipio."
    unico = len(por_km) > 1 and por_km.n.iloc[0] >= MIN_TASA and por_km.n.iloc[0] > por_km.n.iloc[1]
    boton = descargar((num(n), f"accidentes registrados desde {desde}" if n > 1 else f"accidente registrado desde {desde}"),
                      *([(f"{por_km.road.iloc[0]} km {int(por_km.km.iloc[0])}", f"donde más se registran: {por_km.n.iloc[0]}")] if unico else []),
                      (f"{num(m['min'], 1)} min", "en coche al hospital más cercano (mediana)"),
                      *([(f"{num(m['mayores_75'], 1)} %", "de la población tiene 75 años o más")] if m["mayores_75"] is not None else []))
    p = [f'<p class="acciones">{boton} <a class="boton" href="/municipios">Ver otro municipio</a></p>', MAPA]
    filas, atributos = [], []
    for x in por_km.itertuples():
        t = ts[(x.road, int(x.km))]
        filas.append([f'<a href="/carretera/{x.road}">{x.road}</a> km {int(x.km)}', num(x.n), num(t["accidentes"]),
                      f"{num(t['tasa'], 2)} ({num(t['ic'][0], 2)}-{num(t['ic'][1], 2)})" if t["ic"] else "sin dato de tráfico" if t["imd"] is None
                      else f"no se calcula con menos de {MIN_TASA} accidentes", CLASES.get(t["clase"], "—"), f"{num(t['min'], 1)}<small>{escape(t['hospital'])}</small>"])
        atributos.append(punto({"lat": round(x.lat, 5), "lon": round(x.lon, 5), "accidentes": x.n}, f"{x.road} km {int(x.km)}"))
    p.append(tabla("tramos", "Dónde ocurren", [("Tramo", 0), ("Accidentes en el municipio", 1), ("En todo el km", 1), ("Tasa del km por millón de vehículos-km (IC95)", 1),
                   ("Frente a vías con tráfico parecido", 0), ("Minutos al hospital más cercano", 1)], filas, atributos))
    p.append('<p class="nota">El número de accidentes indica dónde se concentran, no qué tramo es más peligroso. La tasa es la de todo el kilómetro, que puede '
             "pasar por más de un municipio. Los minutos son en coche y sin tráfico: no son tiempos de ambulancia.</p>")
    p.append(texto_cambio(a))
    r = tools._lluvia(municipio=m["nombre"]) if n >= MIN_LLUVIA else ""
    if r and (ll := resumen_lluvia(r)):
        p.append(texto_lluvia(ll))
    p.append(tabla("tipos", "Tipos de accidente", [("Tipo", 0), ("Accidentes", 1)],
                   [[escape(k), num(v)] for k, v in a.cause.value_counts().sort_index().sort_values(ascending=False, kind="stable").items()]))
    h = pd.to_datetime(a.startDate).dt
    p.append(tabla("horas", "A qué horas", [("Hora", 0), ("De lunes a viernes", 1), ("Fin de semana", 1)],
                   [[f, num(((h.hour >= i) & (h.hour < j) & (h.dayofweek < 5)).sum()), num(((h.hour >= i) & (h.hour < j) & (h.dayofweek >= 5)).sum())] for f, i, j in FRANJAS]))
    if m["mayores_75"] is not None:
        media = mediana_75()
        p.append(f'<h2 id="poblacion">Población mayor y hospital</h2>\n<p>El <strong>{num(m["mayores_75"], 1)} %</strong> de la población tiene 75 años o más, y entre las mujeres el '
                 f'{num(m["mujeres_75"], 1)} % ({m["anio"]}). La mediana de los municipios de Gipuzkoa con accidentes registrados es el {num(media, 1)} %. Desde los kilómetros con accidentes del municipio hay una '
                 f'mediana de <strong>{num(m["min"], 1)} minutos</strong> en coche al hospital más cercano.</p>\n<p class="nota">Población: Udalmap, Gobierno Vasco.</p>')
    p.append(f'<p class="nota">Solo cuenta los accidentes de carretera que recoge el registro de incidencias de la <a href="{TRAFICO}">API de tráfico de Open Data Euskadi</a>: '
             'no están los de las calles ni los de algunas vías, como la AP-8, la GI-20 o la A-15. Lee <a href="/#t-metodo">el método y los límites</a>.</p>')
    return pagina(f"/municipio/{direccion(m['nombre'])}", f"Accidentes de carretera en {m['nombre']} · ATLAS",
                  f"{cuantos(n, 'accidente registrado', 'accidentes registrados')} desde {desde} en las carreteras de {m['nombre']}: dónde, cuándo, con lluvia y a cuántos minutos del hospital.",
                  "\n".join(p), f"Accidentes de carretera en {m['nombre']}", entrada, **CON_MAPA)


def pagina_sin_registro(nombre, p):
    """Municipio sin ningún accidente en el registro: se dice por qué puede ser y qué se sabe de él."""
    n, vias = escape(nombre), [r for r in ("AP-8", "GI-20", "A-15", "GI-636") if (tools._victimas().road == r).any()]
    cuerpo = (f'<h2 id="por-que">Por qué no hay datos</h2>\n<p>El registro de incidencias de la <a href="{TRAFICO}">API de tráfico de Open Data Euskadi</a> no recoge ningún accidente en {n} '
              f"desde {tools.PERIODOS[0][0][:4]}. <strong>No significa que no haya habido ninguno</strong>.</p>\n"
              "<p>El registro no incluye los accidentes de las calles ni los de algunas carreteras. De estas, que tampoco cubre, el anuario oficial sí publica las víctimas: "
              + ", ".join(f'<a href="/carretera/{r}">{r}</a>' for r in vias) + ".</p>\n"
              f'<h2 id="poblacion">Población mayor</h2>\n<p>El <strong>{num(p["mayores_75"], 1)} %</strong> de la población tiene 75 años o más, y entre las mujeres el {num(p["mujeres_75"], 1)} % ({p["anio"]}).</p>\n'
              '<p class="nota">Población: Udalmap, Gobierno Vasco.</p>\n<p class="acciones"><a class="boton" href="/municipios">Ver otro municipio</a></p>')
    return pagina(f"/municipio/{direccion(nombre)}", f"Accidentes de carretera en {nombre} · ATLAS", f"El registro de tráfico no recoge accidentes en {nombre}. Por qué puede ser y qué datos hay.",
                  cuerpo, f"Accidentes de carretera en {nombre}", "El registro no recoge <strong>ningún accidente</strong> en las carreteras de este municipio.")


def mediana_75():
    return float(pd.Series([x["mayores_75"] for x in analisis.municipios().values()]).dropna().median())


def semana(s):
    a, b = s["desde"], s["hasta"]
    return f"del {int(a[8:])} al {fecha_texto(b)}" if a[:7] == b[:7] else f"del {fecha_texto(a)} al {fecha_texto(b)}"


def resumen_semana(s, media):
    """Una semana en un párrafo de texto sin formato, que vale para la página y para el canal."""
    t = f"{cuantos(s['accidentes'], 'accidente registrado', 'accidentes registrados')}; la media es de {num(media)} por semana."
    if s["dias"] < 7:
        t += f" La fuente solo tuvo registro {s['dias']} de los 7 días."
    if len(s["carreteras"]):
        t += " Carreteras con más: " + ", ".join(f"{r} ({n})" for r, n in s["carreteras"].head(3).items()) + "."
    if s["nuevos"]:
        t += f" Han llegado a {MIN_TASA} accidentes desde {tools.PERIODOS[0][0][:4]}: " + ", ".join(f"{r} km {k}" for r, k in s["nuevos"]) + "."
    return t


def paginas_novedades():
    n = analisis.novedades()
    partes, entradas = [], []
    for i, s in enumerate(n["semanas"]):
        ident, texto = f"semana-{s['desde']}", resumen_semana(s, n["media"])
        filas = [[f"{int(x.fecha[8:])}/{int(x.fecha[5:7])}, {x.startDate[11:16]}", escape(x.cause), f'<a href="/carretera/{x.road}">{x.road}</a>' + (f" km {int(x.km)}" if x.km == x.km else ""),
                  escape(x.cityTown) if isinstance(x.cityTown, str) else "sin dato"] for x in s["filas"].itertuples()]
        t = tabla(f"{ident}-tabla", "Accidentes", [("Cuándo", 0), ("Tipo", 0), ("Dónde", 0), ("Municipio", 0)], filas).replace("<h2", '<h3', 1).replace("</h2>", "</h3>", 1) if filas else ""
        partes.append(f'<h2 id="{ident}">Semana {semana(s)}</h2>\n<p>{escape(texto)}</p>\n<details class="semana"{" open" if not i else ""}>\n<summary>Ver los accidentes</summary>\n{t}\n</details>')
        publicada = date.fromisoformat(s["hasta"]) + timedelta(days=1)
        entradas.append(f"<entry><id>{SITIO}/novedades#{ident}</id><title>Semana {escape(semana(s))}: {s['accidentes']} accidentes</title>"
                        f'<link href="{SITIO}/novedades#{ident}"/><updated>{publicada}T06:00:00Z</updated><summary>{escape(texto)}</summary></entry>')
    ultima = date.fromisoformat(n["semanas"][0]["hasta"]) + timedelta(days=1)
    canal = (f'<?xml version="1.0" encoding="UTF-8"?>\n<feed xmlns="http://www.w3.org/2005/Atom" xml:lang="es"><id>{SITIO}/novedades</id><title>ATLAS: accidentes de la semana en Gipuzkoa</title>'
             f'<link href="{SITIO}/novedades"/><link rel="self" href="{SITIO}/novedades.xml"/><updated>{ultima}T06:00:00Z</updated><author><name>GIE Labs</name></author>'
             f'<rights>CC BY 4.0</rights>\n' + "\n".join(entradas) + "\n</feed>\n")
    html = pagina("/novedades", "Novedades de la semana · ATLAS", "Los accidentes registrados cada semana en las carreteras de Gipuzkoa y los tramos que se suman a la lista.",
                  '<p class="acciones"><a class="boton" href="/novedades.xml">Seguir por RSS</a></p>\n' + "\n".join(partes)
                  + f'\n<p class="nota">Semanas completas, de lunes a domingo. Una semana con más o menos accidentes que la media no indica por sí sola un cambio. Un tramo que llega a {MIN_TASA} accidentes no es '
                    "un tramo peligroso: es el mínimo con el que ATLAS calcula su tasa.</p>",
                  "Novedades de la semana", "Lo que se ha registrado en las últimas semanas. Se actualiza cada lunes.",
                  cabeza='<link rel="alternate" type="application/atom+xml" href="/novedades.xml" title="Novedades de ATLAS">\n')
    return html, canal


def buscador(etiqueta, ejemplo):
    """Filtra las tablas de la página según se escribe (lista.js). Sin JavaScript no aparece y queda la lista entera."""
    return (f'<div id="buscador" hidden><label class="suelto">{etiqueta} <input type="search" id="buscar" placeholder="Por ejemplo: {ejemplo}" autocomplete="off"></label>'
            '<p class="nota" id="encontrados" role="status"></p></div>\n')


CON_BUSCADOR = {"programa": '<script type="module" src="/lista.js"></script>\n'}


def pagina_solo_anuario(road):
    v = tools._victimas()
    n = int(v[v.road == road].accidentes_victimas.sum())
    return pagina(f"/carretera/{road}", f"Accidentes con víctimas en la {road} · ATLAS",
                  f"{num(n)} accidentes con víctimas en la {road} (Gipuzkoa) de {v.anio.min()} a {v.anio.max()}, según el anuario oficial.",
                  f'<p>El registro de incidencias que usa el mapa de ATLAS <strong>no cubre la {escape(road)}</strong>. No significa que no tenga accidentes: '
                  "el anuario oficial de tráfico recoge los que tuvieron víctimas.</p>\n" + victimas(road),
                  f"Accidentes en la {road}", f"<strong>{num(n)} accidentes con víctimas</strong> de {v.anio.min()} a {v.anio.max()}.")


TIPOS = {"integer": "entero", "number": "número", "string": "texto", "array": "lista", "object": "objeto"}


def campos(esquema, prefijo=""):
    """Los campos de un esquema en filas (nombre, tipo, explicación), con los de dentro a continuación."""
    for nombre, p in esquema.get("properties", {}).items():
        tipos = p.get("type", "string")
        tipos = [tipos] if isinstance(tipos, str) else tipos
        tipo = TIPOS[tipos[0]] + (" o null" if "null" in tipos else "")
        valores = [v for v in p.get("enum", []) if v] or ([p["const"]] if "const" in p else [])
        texto = escape(p["description"]) + (" Valores: " + ", ".join(f"<code>{v}</code>" for v in valores) + "." if valores else "")
        yield f"<code>{prefijo}{nombre}</code>", tipo, texto
        yield from campos(p, f"{prefijo}{nombre}.")
        yield from campos(p.get("items", {}), f"{prefijo}{nombre}[].")


def pagina_api(carreteras):
    """La documentación de la API, escrita a partir de openapi.json, con un botón para probar cada dirección."""
    api, partes = openapi(), []
    for i, (ruta, metodo) in enumerate(api["paths"].items()):
        op = metodo["get"]
        ident, params = op["operationId"], op.get("parameters", [])
        esquema = next(iter(op["responses"]["200"]["content"].values()))["schema"]["$ref"].rsplit("/", 1)[1]
        ejemplo = ruta
        for x in params:
            ejemplo = ejemplo.replace("{" + x["name"] + "}", x["example"])
        url = f'<span class="url">{SITIO}{ejemplo}</span>'
        control = "".join(
            f'<label class="suelto">Carretera <select class="parametro" name="{x["name"]}">'
            + "".join(f'<option{" selected" if c == x["example"] else ""}>{c}</option>' for c in carreteras) + "</select></label>" for x in params)
        codigos = [("Terminal", f"curl {url}"), ("Python", f'import requests\ndatos = requests.get("{url}").json()'),
                   ("JavaScript", f'const datos = await (await fetch("{url}")).json();')]
        filas = "\n".join(f'<tr><th scope="row">{a}</th><td>{b}</td><td>{c}</td></tr>' for a, b, c in campos(api["components"]["schemas"][esquema]))
        partes.append(f"""<details class="operacion" data-ruta="{ruta}"{" open" if not i else ""}>
<summary><span class="metodo">GET</span> <code>{ruta}</code> <span class="operacion-texto">{escape(op["summary"])}</span></summary>
<div class="operacion-cuerpo">
{control}
<p class="acciones"><button type="button" class="boton boton-principal probar" hidden>Probar</button>
  <a class="boton abrir" href="{ejemplo}">Abrir la respuesta</a></p>
<div class="respuesta" hidden>
<p class="respuesta-estado" role="status"></p>
<div class="codigo" hidden><div class="codigo-barra"><span>Respuesta</span></div>
<pre tabindex="0" role="region" aria-label="Respuesta de {ruta}"></pre></div>
</div>
<h3>Cómo llamarla</h3>
{"".join(f'<div class="codigo"><div class="codigo-barra"><span>{n}</span><button type="button" class="copiar" aria-label="Copiar el ejemplo de {n}" hidden>Copiar</button></div>'
         f'<pre tabindex="0" role="region" aria-label="Ejemplo en {n} de {ident}"><code>{c}</code></pre></div>' for n, c in codigos)}
<h3 id="campos-{ident}">Qué devuelve</h3>
<div class="tabla-caja" tabindex="0" role="region" aria-labelledby="campos-{ident}">
<table>
<thead><tr><th scope="col">Campo</th><th scope="col">Tipo</th><th scope="col">Qué es</th></tr></thead>
<tbody>
{filas}
</tbody>
</table>
</div>
</div>
</details>""")
    cuerpo = f"""<h2 id="direcciones">Direcciones</h2>
<p>Pulsa una para ver qué devuelve y probarla aquí mismo.</p>
{chr(10).join(partes)}
<h2 id="uso">Antes de usarla</h2>
<ul>
<li>No hace falta clave ni registro, y se puede leer desde cualquier web. Solo hay consultas: nada se puede modificar.</li>
<li>Los datos se actualizan cada semana, así que basta con pedirlos una vez al día como mucho.</li>
<li><code>null</code> quiere decir que no hay dato o que no se puede calcular, no que valga cero.</li>
<li>Una dirección que no existe devuelve un error 404. Los nombres de carretera van en mayúsculas.</li>
<li>Licencia <a href="{CC}deed.es">CC BY 4.0</a>, citando «ATLAS (GIE Labs), con datos de Open Data Euskadi y Gipuzkoa Irekia».</li>
<li>La descripción completa está en <a href="/v1/openapi.json">openapi.json</a>, en el estándar OpenAPI 3.1, para programas como Swagger o Postman.</li>
</ul>"""
    return pagina("/documentacion-api", "Documentación de la API · ATLAS",
                  "API abierta de accidentes en las carreteras de Gipuzkoa: direcciones, campos, ejemplos de código y un botón para probarla. Sin clave.",
                  cuerpo, "API de ATLAS", "Accidentes, tráfico y tasa por tramo de 1 km, en JSON. Sin clave ni registro.",
                  '<script type="module" src="/documentacion-api.js"></script>\n')


def generar():
    """Todos los ficheros del sitio que se calculan: {ruta dentro de web/: texto}."""
    ts, js = tramos(), lambda x: json.dumps(x, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    por = {}
    for t in ts:
        por.setdefault(t["carretera"], []).append(t)
    if malos := [r for r in por if not NOMBRE.fullmatch(r)]:
        raise SystemExit(f"Nombres de carretera que no valen como dirección: {malos}")
    v = tools._victimas().groupby("road").accidentes_victimas.sum()
    solo_anuario = [r for r in v[v >= MIN_VICTIMAS].index if NOMBRE.fullmatch(r) and r not in por]
    fichas = {r: ficha(r, filas) for r, filas in por.items()}
    orden = sorted(por, key=lambda r: (-fichas[r]["accidentes"], r))
    s = {f"v1/carreteras/{r}.json": js(f) for r, f in fichas.items()}
    s["v1/carreteras.json"] = js({**cabecera(), "carreteras": [{"carretera": r, "accidentes": fichas[r]["accidentes"], "tramos": len(por[r]),
                                                              "datos": f"{SITIO}/v1/carreteras/{r}.json", "pagina": f"{SITIO}/carretera/{r}"} for r in orden]})
    m_api, e_api = municipios_api(), evolucion_api()
    s["v1/municipios.json"], s["v1/evolucion.json"] = js(m_api), js(e_api)
    s["datos/municipios.csv"] = csv(["codigo", "municipio", "accidentes", *COLUMNAS_CAMBIO], [[m["codigo"], m["municipio"], m["accidentes"], *fila_cambio(m["evolucion"])] for m in m_api["municipios"]])
    s["datos/evolucion.csv"] = csv(["ambito", "carretera", "km", *COLUMNAS_CAMBIO], [["total", "", "", *fila_cambio(e_api["total"])]]
                                   + [["carretera", c["carretera"], "", *fila_cambio(c)] for c in e_api["carreteras"]] + [["tramo", c["carretera"], c["km"], *fila_cambio(c)] for c in e_api["tramos"]])
    s["v1/tramos.geojson"], s["v1/openapi.json"] = js(geojson(ts)), json.dumps(openapi(), ensure_ascii=False, indent=1)
    s["catalogo.jsonld"] = json.dumps(dcat(), ensure_ascii=False, indent=1)
    s |= {f"carretera/{r}.html": pagina_carretera(r, fichas[r], por[r]) for r in por}
    s |= {f"carretera/{r}.html": pagina_solo_anuario(r) for r in solo_anuario}
    enlace = lambda r: f'<a href="/carretera/{r}">{r}</a>'
    s["carreteras.html"] = pagina(
        "/carreteras", "Todas las carreteras · ATLAS", "Accidentes registrados en cada carretera de Gipuzkoa, con una página para cada una.",
        buscador("Busca una carretera", "GI-631") + tabla("registro", "Con accidentes en el registro", [("Carretera", 0), ("Accidentes registrados", 1), ("Kilómetros con accidentes", 1)],
              [[enlace(r), num(fichas[r]["accidentes"]), num(len(por[r]))] for r in orden])
        + '\n<p class="nota">Una carretera larga o con mucho tráfico tiene más accidentes sin ser por eso más peligrosa.</p>\n'
        + tabla("anuario", "Solo en el anuario oficial", [("Carretera", 0), (f"Accidentes con víctimas, {tools._victimas().anio.min()}-{tools._victimas().anio.max()}", 1)],
                [[enlace(r), num(int(v[r]))] for r in sorted(solo_anuario, key=lambda r: (-v[r], r))])
        + '\n<p class="nota">El registro de incidencias no cubre estas carreteras. Las dos columnas de accidentes vienen de fuentes distintas y no se pueden comparar.</p>',
        "Carretera a carretera", f"{len(por) + len(solo_anuario)} carreteras de Gipuzkoa, cada una con su página.", **CON_BUSCADOR)
    s["documentacion-api.html"] = pagina_api(orden)
    a, muni = tools._accidentes(), analisis.municipios()
    por_tramo = {(t["carretera"], t["km"]): t for t in ts}
    s |= {f"municipio/{direccion(m['nombre'])}.html": pagina_municipio(m, a[a.cityTown == m["nombre"]], por_tramo) for m in muni.values()}
    vacios = {n: analisis._personas()["municipios"][c] for c, n in analisis.sin_registro().items()}
    s |= {f"municipio/{direccion(n)}.html": pagina_sin_registro(n, p) for n, p in vacios.items()}
    lista = sorted([*muni.values(), *({"nombre": n, "accidentes": 0, "min": None, "mayores_75": p["mayores_75"]} for n, p in vacios.items())], key=lambda m: direccion(m["nombre"]))
    s["municipios.html"] = pagina(
        "/municipios", "Todos los municipios · ATLAS", "Accidentes de carretera registrados en cada municipio de Gipuzkoa, con una página para cada uno y su informe en PDF.",
        buscador("Busca tu municipio", "Tolosa") + tabla("lista", "Municipios", [("Municipio", 0), ("Accidentes registrados", 1), ("Minutos al hospital (mediana)", 1), ("Población de 75 años o más", 1)],
              [[f'<a href="/municipio/{direccion(m["nombre"])}">{escape(m["nombre"])}</a>', num(m["accidentes"]), "sin dato" if m["min"] is None else num(m["min"], 1),
                "sin dato" if m["mayores_75"] is None else f'{num(m["mayores_75"], 1)} %'] for m in lista])
        + '\n<p class="nota">Un municipio con más carretera o más tráfico tiene más accidentes sin ser por eso más peligroso. Un 0 quiere decir que el registro no recoge ninguno, no que no los haya. '
          "Los minutos son en coche, sin tráfico, desde los kilómetros con accidentes del municipio.</p>",
        "Municipio a municipio", f"{len(lista)} municipios de Gipuzkoa, cada uno con su página y su informe en PDF.", **CON_BUSCADOR)
    s["novedades.html"], s["novedades.xml"] = paginas_novedades()
    s |= {f: (WEB / f).read_text(encoding="utf-8") for f in A_MANO}
    rutas = ["/", "/carreteras", "/municipios", "/novedades", "/datos-abiertos", "/documentacion-api"] + [f"/municipio/{direccion(m['nombre'])}" for m in lista] + [f"/carretera/{r}" for r in sorted(list(por) + solo_anuario)]
    s["sitemap.xml"] = ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                        + "".join(f"<url><loc>{SITIO}{r}</loc><lastmod>{PERIODO['actualizado']}</lastmod></url>\n" for r in rutas) + "</urlset>\n")
    return {r: con_version(t) if r.endswith(".html") else t for r, t in s.items()}


def escribir(web):
    s = generar()
    for carpeta in ("carretera", "municipio", "v1/carreteras"):    # fuera las de carreteras que ya no salen
        for f in (web / carpeta).glob("*"):
            if f"{carpeta}/{f.name}" not in s:
                f.unlink()
    for ruta, texto in s.items():
        (web / ruta).parent.mkdir(parents=True, exist_ok=True)
        (web / ruta).write_text(texto, encoding="utf-8", newline="\n")
    return len(s)
