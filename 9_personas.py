"""Descarga a quién afectan los accidentes y cómo es la población de cada municipio, y escribe datos/personas.json:
- Anuario Estadístico de Accidentes de Tráfico de Euskadi, tablas 1.3, 1.4, 1.5 y 5.2: personas implicadas en Gipuzkoa por
  tipo de persona, edad, sexo y vehículo, según la lesividad.
- Udalmap: población de 75 años o más, en total y mujeres, por municipio.
Uso: python 9_personas.py   (una vez al año, cuando salga el anuario)"""
import html, json, re, urllib.request
from pathlib import Path

ANUARIO = ("https://www.trafikoa.euskadi.eus/contenidos/recurso_tecnico/trafikoa_estadisticas_anual_25/es_def/web/docs/"
           "{anio}/es/html/T_{tabla}.htm")
ANIOS = [2023, 2024, 2025]
TABLAS = {"persona": "1_3", "edad": "1_4", "sexo": "1_5", "vehiculo": "5_2"}
UDALMAP = "https://api.euskadi.eus/udalmap/indicators/"
INDICADORES = {"mayores_75": "44", "mujeres_75": "176"}
CAMPOS = ["fallecidas", "graves", "leves", "ilesas", "total"]


def bajar(url):
    with urllib.request.urlopen(url, timeout=60) as r:
        return r.read()


def gipuzkoa(texto):
    """{grupo: {fallecidas, graves, leves, ilesas, total}} del bloque de Gipuzkoa. Cada cifra va seguida de su porcentaje."""
    dentro, filas = False, {}
    for tr in re.findall(r"<tr.*?</tr>", texto, re.S):
        c = [" ".join(html.unescape(re.sub(r"<[^>]+>", " ", x)).split()) for x in re.findall(r"<t[dh].*?</t[dh]>", tr, re.S)]
        c = [x for x in c if x]
        if len(c) == 1:
            dentro = c[0].upper() == "GIPUZKOA"
        elif dentro and len(c) == 11:
            # unos años pone «Viandante» y otros «Viandantes»
            filas["Viandantes" if c[0] == "Viandante" else c[0]] = dict(zip(CAMPOS, (int(x.replace(".", "")) for x in c[1::2])))
    total = filas.pop("TOTAL")
    for campo in CAMPOS:   # la tabla tiene que cuadrar consigo misma
        if sum(f[campo] for f in filas.values()) != total[campo]:
            raise SystemExit(f"La suma de {campo} no coincide con el total de la tabla")
    if any(sum(f[x] for x in CAMPOS[:4]) != f["total"] for f in filas.values()):
        raise SystemExit("Una fila no suma su total")
    return filas, total


def main():
    grupos, totales = {}, {}
    for clave, tabla in TABLAS.items():
        for anio in ANIOS:
            filas, total = gipuzkoa(bajar(ANUARIO.format(anio=anio, tabla=tabla)).decode("cp1252"))
            if totales.setdefault(anio, total) != total:
                raise SystemExit(f"{anio}: los totales de las tablas no coinciden")
            for g, f in filas.items():
                d = grupos.setdefault(clave, {}).setdefault(g, dict.fromkeys(CAMPOS, 0))
                for campo in CAMPOS:
                    d[campo] += f[campo]
    municipios = {}
    for clave, i in INDICADORES.items():
        for m in json.loads(bajar(UDALMAP + i))["municipalities"]:
            if m["id"].startswith("20") and m["years"]:
                anio, valor = max(m["years"][0].items())
                municipios.setdefault(m["id"], {"nombre": m["name"]}).update({clave: valor, "anio": int(anio)})
    salida = {"anios": [ANIOS[0], ANIOS[-1]], "grupos": grupos, "municipios": dict(sorted(municipios.items()))}
    Path("datos/personas.json").write_text(json.dumps(salida, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    print(json.dumps(grupos, ensure_ascii=False, indent=1), len(municipios), "municipios")


if __name__ == "__main__":
    main()
