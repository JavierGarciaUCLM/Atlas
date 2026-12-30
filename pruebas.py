"""Comprueba las herramientas contra las cifras validadas en el hackathon. Uso: python pruebas.py"""
from tools import *

def ok(nombre, texto, *esperado):
    faltan = [e for e in esperado if e not in texto]
    print("OK   " if not faltan else "FALLA", nombre, "" if not faltan else f"→ no aparece {faltan}\n{texto[:900]}")

sql = lambda q: consultar_accidentes.invoke({"sql": q})
ok("Accidentes por año", sql("select substr(fecha,1,4) y, count(*) from accidentes group by y"), "2023\t1014", "2024\t960")
ok("Carreteras", sql("select road, count(*) n from accidentes group by road order by n desc limit 5"),
   "N-1\t652", "N-634\t334", "GI-631\t152", "GI-627\t132", "AP-1\t85")
ok("Hora punta", sql("select strftime('%H',startDate) h, count(*) n from accidentes group by h order by n desc limit 1"), "13\t153")
ok("Jueves", sql("select strftime('%w',startDate) d, count(*) n from accidentes group by d order by n desc limit 1"), "4\t329")
ok("SQL solo lectura", sql("delete from accidentes"), "ERROR")
ok("SQL sin adjuntar ficheros", sql("attach database '/tmp/x.db' as x"), "ERROR")
ok("Lluvia N-1", comparar_lluvia_accidentes.invoke({"carretera": "N-1"}), "393", "254", "2.47", "2.03-3.02", "2.41")
ok("Lluvia total", comparar_lluvia_accidentes.invoke({}), "1.82", "1.79")
ok("Lluvia 10 mm", comparar_lluvia_accidentes.invoke({"umbral_mm": 10}), "1.97", "1.88")
ok("Prioridad", priorizar_tramos.invoke({}), "GI-631\tkm 1\tZestoa\t11\t6\t16.8", "4\tALHR", "14.5")
ok("Tasa", priorizar_tramos.invoke({"orden": "tasa", "min_accidentes": 1}), "5.52 (1.79-12.89)", "5.01 (2.40-9.21)", "4.20 (2.24-7.19)")
ok("Mapa accidentes", generar_mapa()[0], "134 tramos", "1297", "N-1\tkm 445\tAduna\t45")
ok("Mapa tasa", generar_mapa(color_por="tasa")[0], "127 tramos")
ok("Mapa N-1 lluvia", generar_mapa(3, "N-1", lluvia_min_mm=10)[0], "25 tramos", "188")
ok("Atropellos", generar_mapa(causa="Atropello")[0], "Ningún tramo", "23 accidentes")
ok("Cruce 43", cruzar_accidentes_udalmap.invoke({"indicator_id": "43"}), "Andoain\t20009\t111", "ninguno")
ok("Udalmap 104", consultar_udalmap.invoke({"indicator_id": "104"}), "Zestoa", "2007")
ok("Indicadores", cruzar_indicadores_udalmap.invoke({"indicator_ids": "90,43"}), "[90]", "[43]")
