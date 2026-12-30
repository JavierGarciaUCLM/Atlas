"""Comprueba las herramientas contra las cifras de referencia (2023-2026, sin duplicados y con 1.165 días observados). Uso: python pruebas.py
No usa ningún LLM. Las tres últimas comprobaciones consultan Udalmap y necesitan red.
Termina con código 1 si alguna falla."""
import sys

from tools import *

sys.stdout.reconfigure(encoding="utf-8")
fallos = []


def ok(nombre, texto, *esperado, ausente=()):
    faltan = [e for e in esperado if e not in texto] + [f"(sobra) {e}" for e in ausente if e in texto]
    if faltan:
        fallos.append(nombre)
    print("OK   " if not faltan else "FALLA", nombre, "" if not faltan else f"→ {faltan}\n{texto[:900]}")


sql = lambda q: consultar_accidentes.invoke({"sql": q})
ok("Accidentes por año", sql("select substr(fecha,1,4) y, count(*) from accidentes group by y"), "2023\t1009", "2024\t959", "2025\t375", "2026\t988")
ok("Carreteras", sql("select road, count(*) n from accidentes group by road order by n desc limit 5"),
   "N-1\t1042", "N-634\t593", "GI-631\t244", "GI-627\t220", "AP-1\t147")
ok("Hora punta", sql("select strftime('%H',startDate) h, count(*) n from accidentes group by h order by n desc limit 1"), "14\t239")
ok("Jueves", sql("select strftime('%w',startDate) d, count(*) n from accidentes group by d order by n desc limit 1"), "4\t538")
ok("SQL solo lectura", sql("delete from accidentes"), "ERROR")
ok("SQL sin adjuntar ficheros", sql("attach database '/tmp/x.db' as x"), "ERROR")
ok("SQL sin blobs gigantes", sql("select length(zeroblob(300000000))"), "ERROR")
ok("SQL sin cadenas gigantes", sql("select length(hex(zeroblob(600000)))"), "ERROR")
ok("Lluvia N-1", comparar_lluvia_accidentes.invoke({"carretera": "N-1"}), "575", "374", "2.63", "2.28-3.06", "2.56", "2.50", "excluidos", "31 oct 2026")
ok("Lluvia total", comparar_lluvia_accidentes.invoke({}), "3090", "1.81", "1.66-1.98", "1.80")
ok("Lluvia 10 mm", comparar_lluvia_accidentes.invoke({"umbral_mm": 10}), "1.94", "1.90", "1.89")
ok("Prioridad", priorizar_tramos.invoke({}), "N-634\tkm 15\tAia\t17\t9\t14.9", "4\tALHR", "14.7")
ok("Tasa", priorizar_tramos.invoke({"orden": "tasa", "min_accidentes": 1}), "8.53 (2.77-19.91)", "5.50 (3.26-8.70)", "3.85 (1.99-6.72)")
ok("Mapa accidentes", generar_mapa()[0], "209 tramos", "2563", "N-1\tkm 445\tAduna\t65")
ok("Mapa tasa", generar_mapa(color_por="tasa")[0], "196 tramos", "GI-3920\tkm 1", "8.53 (2.77-19.91)", "5.50 (3.26-8.70)")
ok("Mapa tasa, mínimo 5", generar_mapa(1, color_por="tasa")[0], "196 tramos", "5+ accidentes", "se ha subido a 5",
   ausente=["GI-3391"])
ok("Mapa sin tasa con pocos casos", generar_mapa(1, "GI-3391")[0], "no se calcula con menos de 5")
ok("Mapa N-1 lluvia", generar_mapa(3, "N-1", lluvia_min_mm=10)[0], "36 tramos", "245", "no se calcula con filtro de lluvia")
ok("Mapa tasa con lluvia", generar_mapa(lluvia_min_mm=1, color_por="tasa")[0], "No se puede calcular la tasa")
ok("Atropellos", generar_mapa(causa="Atropello")[0], "Ningún tramo", "41 accidentes")
ok("Udalmap, ID no numérico", consultar_udalmap.invoke({"indicator_id": "paro"}), "ERROR", "debe ser un número")
ok("Cruce 43", cruzar_accidentes_udalmap.invoke({"indicator_id": "43"}), "Andoain\t20009\t179", "ninguno")
ok("Udalmap 104", consultar_udalmap.invoke({"indicator_id": "104"}), "Zestoa", "2007")
ok("Indicadores", cruzar_indicadores_udalmap.invoke({"indicator_ids": "90,43"}), "[90]", "[43]")

# Lluvia por intensidad y por tipo, corredores y comparación con vías de tráfico parecido
import tools as _t
ok("Lluvia por bandas", "; ".join(f"{b['banda']} {b['acc']} {b['razon']:.2f}" for b in _t._lluvia_bandas()),
   "Sin lluvia 1082 1.00", "De 1 a 5 mm 575 1.48", "20 mm o más 329 2.63")
ok("Lluvia por bandas, N-1", "; ".join(f"{b['banda']} {b['razon']:.2f}" for b in _t._lluvia_bandas("N-1")), "20 mm o más 4.62")
ok("Lluvia por tipo", "; ".join(f"{c['causa']} {c['accidentes']} {c['razon']:.2f}" for c in _t._lluvia_causas()),
   "Salida 979 2.66", "Vuelco 132 2.58", "Alcance 1909 1.47", "Atropello 41 0.54")
ok("Referencia por tráfico", str(_t._referencia()), "1741.0, 6664.0", "1.759, 1.088, 0.549")
ok("Corredores", "; ".join(f"{c['road']} {c['km_ini']}-{c['km_fin']} {c['n']} {c['tasa']:.2f} {c['clase']}" for c in _t._corredores()),
   "GI-631 32-34 40 4.08 alta", "N-634 12-18 84 2.37 alta", "N-1 445-446 113 1.00 alta")
ok("Mapa por tasa: comparación", generar_mapa(color_por="tasa")[0], "Frente a tráfico parecido", "5.50 (3.26-8.70)\tpor encima",
   "8.53 (2.77-19.91)\tpor encima")

# La página estática calcula los tramos en el navegador (web/calculo.js): debe coincidir con generar_mapa.
import json, re, shutil, subprocess, tempfile
from importlib import import_module

if shutil.which("node"):
    generado = json.loads(json.dumps(import_module("3_generar_web").generar(), ensure_ascii=False))
    en_disco = json.loads(open("web/datos.json", encoding="utf-8").read())
    ok("web/datos.json al día", "igual" if generado == en_disco else "distinto: ejecuta python 3_generar_web.py", "igual")
    casos = [dict(min=m, carretera=r, causa=c, anio=y, lluvia=ll, color=col) for m, r, c, y, ll, col in [
        (5, "", "", 0, -1, "accidentes"), (5, "", "", 0, -1, "tasa"), (1, "", "", 0, -1, "tasa"),
        (5, "", "", 0, -1, "trafico"), (3, "N-1", "", 0, 10, "accidentes"), (5, "", "", 2024, -1, "tasa"), (3, "", "", 2026, -1, "tasa"), (1, "N-634", "", 2025, 1, "accidentes"),
        (2, "GI-631", "Salida", 2023, -1, "accidentes"), (1, "", "Atropello", 0, -1, "accidentes"),
        (1, "", "", 0, 1, "tasa")]]
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(casos, f)
    salida = json.loads(subprocess.run(["node", "pruebas_web.mjs", f.name], capture_output=True, text=True,
                                       encoding="utf-8", check=True).stdout)
    for c, js in zip(casos, salida["casos"]):
        texto, pagina = generar_mapa(c["min"], c["carretera"], c["causa"], c["anio"], c["lluvia"], c["color"])
        py = json.loads(re.search(r"const T = (\[.*?\]);const NOMBRE", pagina).group(1)) if pagina else []
        cerca = lambda x, y: (x is None and y is None) or (x is not None and y is not None and abs(x - y) < 0.011)
        igual = len(py) == len(js["tramos"]) and all(
            (p["road"], p["km"], p["n"], p["imd"], p["municipio"]) == (j["road"], j["km"], j["n"], j["imd"], j["municipio"] or "sin dato")
            and p["clase"] == j["clase"] and cerca(p["tasa"], j["tasa"]) and cerca(p["v"], j["v"]) and abs(p["lat"] - j["lat"]) < 1e-4
            and all(cerca(x, y) for x, y in zip(p["ic"] or [], j["ic"] or []))
            for p, j in zip(sorted(py, key=lambda t: (t["road"], t["km"])), sorted(js["tramos"], key=lambda t: (t["road"], t["km"]))))
        orden = [t["v"] for t in js["tramos"]] == sorted((t["v"] for t in js["tramos"]), reverse=True)
        ok(f"Web = mapa {list(c.values())}", f"{len(py)} tramos, " + ("coinciden" if igual and orden else "NO coinciden"), "coinciden")
    por_municipio = import_module("tools")._accidentes()["codigo_municipio"].value_counts()
    ok("Web: accidentes por municipio", "igual" if salida["municipios"] == {k: int(v) for k, v in por_municipio.items()} else "distinto", "igual")
else:
    print("AVISO: no se ha encontrado Node; no se comprueba web/calculo.js")

print(f"\n{'TODO OK' if not fallos else 'FALLAN ' + str(len(fallos))}: {len(fallos)} fallos")
sys.exit(1 if fallos else 0)
