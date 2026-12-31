"""Comprueba las herramientas contra las cifras de referencia (2023-2026, sin duplicados y con 1.165 días observados). Uso: python pruebas.py
No usa ningún LLM. Las tres últimas comprobaciones consultan Udalmap y necesitan red.
Termina con código 1 si alguna falla."""
import os
import sys

os.environ["ATLAS_DATOS"] = "datos_prueba"   # copia fija de los datos: las cifras de referencia no cambian con las actualizaciones
from tools import *

sys.stdout.reconfigure(encoding="utf-8")
fallos = []


def ok(nombre, texto, *esperado, ausente=()):
    faltan = [e for e in esperado if e not in texto] + [f"(sobra) {e}" for e in ausente if e in texto]
    if faltan:
        fallos.append(nombre)
    print("OK   " if not faltan else "FALLA", nombre, "" if not faltan else f"→ {faltan}\n{texto[:900]}")


sql = lambda q: consultar_accidentes.invoke({"sql": q})
ok("Accidentes por año", sql("select substr(fecha,1,4) y, count(*) from accidentes group by y"), "2023\t1009", "2024\t959", "2025\t375", "2026\t987")
ok("Carreteras", sql("select road, count(*) n from accidentes group by road order by n desc limit 5"),
   "N-1\t1042", "N-634\t592", "GI-631\t244", "GI-627\t220", "AP-1\t147")
ok("Hora punta", sql("select strftime('%H',startDate) h, count(*) n from accidentes group by h order by n desc limit 1"), "14\t239")
ok("Jueves", sql("select strftime('%w',startDate) d, count(*) n from accidentes group by d order by n desc limit 1"), "4\t538")
ok("SQL solo lectura", sql("delete from accidentes"), "ERROR")
ok("SQL sin adjuntar ficheros", sql("attach database '/tmp/x.db' as x"), "ERROR")
ok("SQL sin blobs gigantes", sql("select length(zeroblob(300000000))"), "ERROR")
ok("SQL sin cadenas gigantes", sql("select length(hex(zeroblob(600000)))"), "ERROR")
ok("Lluvia N-1", comparar_lluvia_accidentes.invoke({"carretera": "N-1"}), "573", "376", "2.62", "2.27-3.04", "2.54", "2.47", "excluidos", "31 de octubre de 2026")
ok("Lluvia total", comparar_lluvia_accidentes.invoke({}), "3089", "1.83", "1.67-2.00", "1.81", "1.85")
ok("Lluvia 10 mm", comparar_lluvia_accidentes.invoke({"umbral_mm": 10}), "1.93", "1.89", "1.87")
ok("Prioridad", priorizar_tramos.invoke({}), "N-634\tkm 15\tAia\t17\t9\t14.9", "4\tALHR", "14.7")
ok("Tasa", priorizar_tramos.invoke({"orden": "tasa", "min_accidentes": 1}), "8.53 (2.77-19.91)", "5.50 (3.26-8.70)", "3.85 (1.99-6.72)")
ok("Mapa accidentes", generar_mapa()[0], "209 tramos", "2563", "N-1\tkm 445\tAduna\t65")
ok("Mapa tasa", generar_mapa(color_por="tasa")[0], "196 tramos", "GI-3920\tkm 1", "8.53 (2.77-19.91)", "5.50 (3.26-8.70)")
ok("Mapa tasa, mínimo 5", generar_mapa(1, color_por="tasa")[0], "196 tramos", "5+ accidentes", "se ha subido a 5",
   ausente=["GI-3391"])
ok("Mapa sin tasa con pocos casos", generar_mapa(1, "GI-3391")[0], "no se calcula con menos de 5")
ok("Mapa N-1 lluvia", generar_mapa(3, "N-1", lluvia_min_mm=10)[0], "36 tramos", "242", "no se calcula con filtro de lluvia")
ok("Mapa tasa con lluvia", generar_mapa(lluvia_min_mm=1, color_por="tasa")[0], "No se puede calcular la tasa")
ok("Atropellos", generar_mapa(causa="Atropello")[0], "Ningún tramo", "41 accidentes")
ok("Udalmap, ID no numérico", consultar_udalmap.invoke({"indicator_id": "paro"}), "ERROR", "debe ser un número")
ok("Cruce 43", cruzar_accidentes_udalmap.invoke({"indicator_id": "43"}), "Andoain\t20009\t179", "ninguno")
ok("Udalmap 104", consultar_udalmap.invoke({"indicator_id": "104"}), "Zestoa", "2007")
ok("Indicadores", cruzar_indicadores_udalmap.invoke({"indicator_ids": "90,43"}), "[90]", "[43]")

# Lluvia por intensidad y por tipo, corredores y comparación con vías de tráfico parecido
import tools as _t
ok("Lluvia por bandas", "; ".join(f"{b['banda']} {b['acc']} {b['razon']:.2f}" for b in _t._lluvia_bandas()),
   "Sin lluvia 1084 1.00", "De 1 a 5 mm 571 1.48", "20 mm o más 342 2.68")
ok("Lluvia por bandas, N-1", "; ".join(f"{b['banda']} {b['razon']:.2f}" for b in _t._lluvia_bandas("N-1")), "20 mm o más 4.78")
ok("Lluvia por tipo", "; ".join(f"{c['causa']} {c['accidentes']} {c['razon']:.2f}" for c in _t._lluvia_causas()),
   "Vuelco 132 2.66", "Salida 979 2.65", "Alcance 1908 1.48", "Atropello 41 0.54")
ok("Referencia por tráfico", str(_t._referencia()), "1741.0, 6664.0", "1.759, 1.088, 0.549")
ok("Corredores", "; ".join(f"{c['road']} {c['km_ini']}-{c['km_fin']} {c['n']} {c['tasa']:.2f} {c['clase']}" for c in _t._corredores()),
   "GI-631 32-34 40 4.08 alta", "N-634 12-18 84 2.37 alta", "N-1 445-446 113 1.00 alta")
ok("Mapa por tasa: comparación", generar_mapa(color_por="tasa")[0], "Frente a tráfico parecido", "5.50 (3.26-8.70)\tpor encima",
   "8.53 (2.77-19.91)\tpor encima")

# Cruces precalculados por 5_cruces.py (datos/cruces.json): tráfico medido, lluvia por hora y otras incidencias
ok("Calzada", consultar_cruces.invoke({"tema": "calzada"}), "Seca\t1759", "Mojada, sin llover\t463\t43944\t2.01 (1.76-2.27)",
   "5 mm/h o más\t27\t1858\t2.94 (1.80-4.24)")
ok("Lluvia por vehículo-km", consultar_cruces.invoke({"tema": "lluvia_trafico"}), "2.33 veces", "2.08-2.61", "913 con lluvia",
   "702 sin lluvia", "0.96 veces el tráfico", "1762 de los 3223")
ok("Riesgo por franja", consultar_cruces.invoke({"tema": "hora"}), "Punta de mañana (7 a 9 h)\t310\t741.3\t0.42 (0.37-0.47)",
   "Tarde (17 a 21 h)\t315\t1277.7\t0.25 (0.22-0.28)", "unas 77 estaciones")
ok("Desprendimientos", consultar_cruces.invoke({"tema": "desprendimientos"}), "2516", "50 mm o más\t195\t121\t28.24 (16.50-42.18)",
   "50 mm o más\t33\t121\t1.09 (0.72-1.44)", "GI-3361 km 1 (Hondarribia): 81")
ok("Retraso", consultar_cruces.invoke({"tema": "retraso"}), "1758 accidentes", "15.3 %", "3.5 %", "11.2 horas", "N-1\t948\t20.1\t17.4")
ok("Gravedad por tipo de vía", consultar_cruces.invoke({"tema": "gravedad"}), "229\t1021\t13.14 (12.34-13.97)\t102\t1.31 (1.07-1.59)",
   "N-1\tdoble calzada\t48\t", "N-634\tcalzada única\t66\t", "10.0 (8.1-12.1)", "20.9 (18.5-23.5)", "779\t1310\t47.32 (44.79-49.95)\t274\t9.90 (8.76-11.14)", "GI-636\tcalzada única, salvo 5 km de doble calzada\t17\t263\t44\t6.57 (4.77-8.81)")
ok("Rasgos del km", consultar_cruces.invoke({"tema": "rasgos"}), "Curvas: muchas (83 a 271 grados por km)\t29\t614\t0.61 (0.56-0.66)",
   "Con túnel (100 m o más)\t16\t137\t1.17 (0.98-1.38)", "no significa que el radar la cause", "https://www.geo.euskadi.eus")
ok("Tráfico denso", consultar_cruces.invoke({"tema": "trafico_denso"}), "Denso (del 70 al 90 %)\t91\t71.7\t1.27 (1.02-1.56)",
   "Congestión (menos del 70 %)\t20\t6.0\t3.36 (2.05-5.19)")
ok("Nieve", consultar_cruces.invoke({"tema": "nieve"}), "28 días", "1.80 veces (IC95 1.39-2.27)", "1.13 veces (IC95 0.87-1.45)")
ok("Encadenados", consultar_cruces.invoke({"tema": "encadenados"}), "91 ocurrieron", "19.2 de media", "145 accidentes repiten")
ok("Víctimas, Gipuzkoa", consultar_victimas.invoke({"carretera": ""}), "2023\t900\t22\t114\t1111", "2025\t836\t13\t125\t1065", "Total\t2581\t50\t348\t3209", "anuario-estadistico-de-accidentes-de-trafico",
   "GI-636\t267\t10\t34\t325", "GI-636\t7\t31\t4\t8\t32\tel registro no cubre esta carretera", "otra fuente")
ok("Víctimas, AP-8", consultar_victimas.invoke({"carretera": "ap-8"}), "2023\t77\t2\t11\t122", "AP-8\t15\t1\t1\t3\t1", "0.77 (IC95 0.48-1.16)", "75 km con dato")
ok("Víctimas, N-121A con el nombre del registro", consultar_victimas.invoke({"carretera": "N-121A"}), "Total\t21")
ok("Víctimas, carretera inexistente", consultar_victimas.invoke({"carretera": "ZZ-1"}), "no recoge")
ok("Víctimas en SQL", sql("select sum(fallecidas) from victimas where road='GI-636'"), "10")
ok("Ficha de km en SQL", sql("select count(*), sum(tunel_m>0) from kilometros"), "1142\t108")
from analisis import consultar_analisis as _ca
an = lambda tema, lugar="": _ca.invoke({"tema": tema, "lugar": lugar})
ok("Evolución, Gipuzkoa", an("evolucion"), "Toda Gipuzkoa\t", "no se distingue un cambio", "N-1\t", "menos que antes", "por azar", "No dice la causa")
ok("Evolución, carretera escrita de otra forma", an("evolucion", "n1"), "N-1\t", "N-1 km 434\t")
ok("Evolución, municipio por uno de sus nombres", an("evolucion", "mondragon"), "Arrasate/Mondragón\t")
ok("Evolución con pocos accidentes", an("evolucion", "Alkiza"), "menos de 20 accidentes")
ok("Nombre actual de Bidania-Goiatz", an("novedades", "Bidania"), "Bidania-Goiatz, del")
ok("Municipio sin registro", an("evolucion", "Urnieta"), "No significa que no los haya")
ok("Lugar desconocido", an("novedades", "Bilbao"), "no es una carretera ni un municipio de Gipuzkoa")
ok("Novedades", an("novedades"), "Semanas completas", "Accidentes de la última semana")
ok("Personas", an("personas"), "Viandantes\t133\t", "23.3 (16.9-31.2)", "Mujeres\t4546\t29.0", "no el riesgo de tenerlo")
ok("Mayores", an("mayores"), "Zegama\t26.7", "15 superan las dos")
ok("Análisis desconocido", an("clima"), "tema debe ser")
ok("Cruce desconocido", consultar_cruces.invoke({"tema": "niebla"}), "tema debe ser")
ok("Calzada en SQL", sql("select calzada, count(*) n from accidentes group by calzada order by n desc"), "seca\t1759", "lloviendo\t865",
   "mojada\t463", "se deducen de la lluvia")

# La página estática calcula los tramos en el navegador (web/calculo.js): debe coincidir con generar_mapa.
import json, re, shutil, subprocess, tempfile
from importlib import import_module

if shutil.which("node"):
    generado = json.loads(json.dumps(import_module("3_generar_web").generar(), ensure_ascii=False))
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as g:
        json.dump(generado, g)
    casos = [dict(min=m, carretera=r, causa=c, anio=y, lluvia=ll, color=col) for m, r, c, y, ll, col in [
        (5, "", "", 0, -1, "accidentes"), (5, "", "", 0, -1, "tasa"), (1, "", "", 0, -1, "tasa"),
        (5, "", "", 0, -1, "trafico"), (3, "N-1", "", 0, 10, "accidentes"), (5, "", "", 2024, -1, "tasa"), (3, "", "", 2026, -1, "tasa"), (1, "N-634", "", 2025, 1, "accidentes"),
        (2, "GI-631", "Salida", 2023, -1, "accidentes"), (1, "", "Atropello", 0, -1, "accidentes"),
        (1, "", "", 0, 1, "tasa")]]
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(casos, f)
    salida = json.loads(subprocess.run(["node", "pruebas_web.mjs", f.name, g.name], capture_output=True, text=True,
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
