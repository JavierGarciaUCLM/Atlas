"""Comprueba las herramientas contra las cifras validadas en el hackathon. Uso: python pruebas.py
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
ok("Accidentes por año", sql("select substr(fecha,1,4) y, count(*) from accidentes group by y"), "2023\t1014", "2024\t960")
ok("Carreteras", sql("select road, count(*) n from accidentes group by road order by n desc limit 5"),
   "N-1\t652", "N-634\t334", "GI-631\t152", "GI-627\t132", "AP-1\t85")
ok("Hora punta", sql("select strftime('%H',startDate) h, count(*) n from accidentes group by h order by n desc limit 1"), "13\t153")
ok("Jueves", sql("select strftime('%w',startDate) d, count(*) n from accidentes group by d order by n desc limit 1"), "4\t329")
ok("SQL solo lectura", sql("delete from accidentes"), "ERROR")
ok("SQL sin adjuntar ficheros", sql("attach database '/tmp/x.db' as x"), "ERROR")
ok("SQL sin blobs gigantes", sql("select length(zeroblob(300000000))"), "ERROR")
ok("SQL sin cadenas gigantes", sql("select length(hex(zeroblob(600000)))"), "ERROR")
ok("Lluvia N-1", comparar_lluvia_accidentes.invoke({"carretera": "N-1"}), "393", "254", "2.47", "2.03-3.02", "2.41")
ok("Lluvia total", comparar_lluvia_accidentes.invoke({}), "1.82", "1.79")
ok("Lluvia 10 mm", comparar_lluvia_accidentes.invoke({"umbral_mm": 10}), "1.97", "1.88")
ok("Prioridad", priorizar_tramos.invoke({}), "GI-631\tkm 1\tZestoa\t11\t6\t16.8", "4\tALHR", "14.5")
ok("Tasa", priorizar_tramos.invoke({"orden": "tasa", "min_accidentes": 1}), "5.52 (1.79-12.89)", "5.01 (2.40-9.21)", "4.20 (2.24-7.19)")
ok("Mapa accidentes", generar_mapa()[0], "134 tramos", "1297", "N-1\tkm 445\tAduna\t45")
ok("Mapa tasa", generar_mapa(color_por="tasa")[0], "127 tramos", "GI-2630\tkm 7", "5.52 (1.79-12.89)", "5.01 (2.40-9.21)")
ok("Mapa tasa, mínimo 5", generar_mapa(1, color_por="tasa")[0], "127 tramos", "5+ accidentes", "se ha subido a 5",
   ausente=["GI-3391"])
ok("Mapa sin tasa con pocos casos", generar_mapa(1, "GI-3391")[0], "no se calcula con menos de 5")
ok("Mapa N-1 lluvia", generar_mapa(3, "N-1", lluvia_min_mm=10)[0], "25 tramos", "188", "no se calcula con filtro de lluvia")
ok("Mapa tasa con lluvia", generar_mapa(lluvia_min_mm=1, color_por="tasa")[0], "No se puede calcular la tasa")
ok("Atropellos", generar_mapa(causa="Atropello")[0], "Ningún tramo", "23 accidentes")
ok("Udalmap, ID no numérico", consultar_udalmap.invoke({"indicator_id": "paro"}), "ERROR", "debe ser un número")
ok("Cruce 43", cruzar_accidentes_udalmap.invoke({"indicator_id": "43"}), "Andoain\t20009\t111", "ninguno")
ok("Udalmap 104", consultar_udalmap.invoke({"indicator_id": "104"}), "Zestoa", "2007")
ok("Indicadores", cruzar_indicadores_udalmap.invoke({"indicator_ids": "90,43"}), "[90]", "[43]")
print(f"\n{'TODO OK' if not fallos else 'FALLAN ' + str(len(fallos))}: {len(fallos)} fallos")
sys.exit(1 if fallos else 0)
