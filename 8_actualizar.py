"""Pone al día los accidentes y la lluvia sin tocar el histórico. Lo lanza cada semana .github/workflows/actualizar.yml.
Solo cambia los accidentes de los últimos 30 días y los posteriores; la lluvia, cuando Euskalmet publica un mes nuevo.
No recalcula los cruces con el tráfico medido (5_cruces.py), que llevan sus propias fechas.
Uso: python 8_actualizar.py [AAAA-MM-DD]   (último día que se incluye; por defecto, ayer)
Después: python 3_generar_web.py y python pruebas_datos.py"""
import json, os, sys, time, urllib.error, urllib.request
from datetime import date, datetime, timedelta
from importlib import import_module
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

DATOS = Path(os.environ.get("ATLAS_DATOS") or "datos")
MARGEN = 30   # días hacia atrás que se vuelven a leer, por si la fuente corrige o completa algo


def descargar(url):
    for intento in range(4):
        try:
            with urllib.request.urlopen(url, timeout=300) as r:
                return r.read()
        except Exception:
            if intento == 3:
                raise
            time.sleep(20 * (intento + 1))


def incidencias(desde, hasta):
    """Todas las incidencias de tráfico entre dos fechas, de los años que hagan falta."""
    d1 = import_module("1_descargar_accidentes")
    filas = []
    for y in range(int(desde[:4]), int(hasta[:4]) + 1):
        j = json.loads(descargar(d1.URL.format(y=y)))
        if j["totalPages"] != 1:
            raise SystemExit(f"{y}: la API ha devuelto {j['totalPages']} páginas; se esperaba el año entero en una")
        filas += j["incidences"]
    d = pd.DataFrame(filas).drop_duplicates("incidenceId")
    return d[(d.startDate.str[:10] >= desde) & (d.startDate.str[:10] <= hasta)].reset_index(drop=True)


def sin_registro(d, desde, hasta):
    """Días sin ningún accidente ni aviso de seguridad vial en todo el entorno de Gipuzkoa: la fuente no registró.
    En 2023-2026 esta regla da exactamente los huecos conocidos y ningún día con registro."""
    con = set(d[d.incidenceType.isin(["Accidente", "Seguridad vial"])].startDate.str[:10])
    tramos = []
    for f in pd.date_range(desde, hasta).strftime("%Y-%m-%d"):
        if f in con:
            continue
        if tramos and str(date.fromisoformat(tramos[-1][1]) + timedelta(days=1)) == f:
            tramos[-1][1] = f
        else:
            tramos.append([f, f])
    return tramos


def meteo_nueva(p, hasta):
    """Lecturas de Euskalmet si hay algún fichero anual más reciente que el último usado; si no, None."""
    prep = import_module("2_preparar_datos")
    siguiente = str(date.fromisoformat(p["lluvia_hasta"]) + timedelta(days=1))
    anios, versiones = [], dict(p.get("meteo", {}))
    for y in range(int(siguiente[:4]), int(hasta[:4]) + 1):
        try:
            peticion = urllib.request.Request(f"{prep.OD}/met_stations_ds_{y}/opendata/{y}.zip", method="HEAD")
            with urllib.request.urlopen(peticion, timeout=60) as r:
                version = r.headers.get("Last-Modified")
        except urllib.error.HTTPError as e:
            if e.code == 404:   # el fichero del año nuevo todavía no existe
                continue
            raise
        anios.append(y)
        if versiones.get(str(y)) != version:
            versiones[str(y)] = version
    if versiones == p.get("meteo", {}):
        return None
    Path("datos_brutos").mkdir(exist_ok=True)
    for y in anios:         # se descarga siempre: la copia guardada puede ser de otra versión
        Path(f"datos_brutos/meteo_{y}.zip").unlink(missing_ok=True)
    p["meteo"] = versiones
    return prep.leer_meteo(anios)


def main(hasta):
    ruta = DATOS / "periodo.json"
    p = json.loads(ruta.read_text(encoding="utf-8"))
    fin = p["periodos"][-1][1]
    desde = str(date.fromisoformat(fin) - timedelta(days=MARGEN - 1))
    d = incidencias(desde, hasta)

    # periodo observado: hasta el último día con registro, apuntando los huecos nuevos
    dia_nuevo = str(date.fromisoformat(fin) + timedelta(days=1))
    huecos = sin_registro(d, dia_nuevo, hasta) if dia_nuevo <= hasta else []
    if huecos and huecos[-1][1] == hasta:
        hasta = str(date.fromisoformat(huecos.pop()[0]) - timedelta(days=1))
    p["periodos"][-1][1] = max(fin, hasta)
    p["huecos"] += huecos
    p["actualizado"] = str(datetime.now(ZoneInfo("Europe/Madrid")).date())
    # tools.py lee el periodo al importarse, así que se guarda antes
    ruta.write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    d1, prep = import_module("1_descargar_accidentes"), import_module("2_preparar_datos")
    from tools import DIAS

    est = pd.read_csv("estaciones_lluvia.csv")
    ll = pd.read_csv(DATOS / "lluvia_diaria_gipuzkoa.csv")
    a = pd.read_csv(DATOS / "accidentes_gipuzkoa.csv")
    m = meteo_nueva(p, hasta)
    hor = pd.DataFrame(columns=["estacion", "fecha", "hora", "lluvia_hora_mm", "lluvia_3h_previas_mm"])
    volver = desde
    if m is not None:
        nueva = prep.lluvia(m)
        nueva = nueva[(nueva.fecha > p["lluvia_hasta"]) & (nueva.fecha <= hasta)]
        if len(nueva):
            volver = min(desde, nueva.fecha.min())   # también se completan los accidentes que esperaban su lluvia
            ll = pd.concat([ll, nueva]).sort_values(["estacion", "fecha"])
            p["lluvia_hasta"] = nueva.fecha.max()
            hor = prep.horaria(m)
            hor = hor[hor.fecha <= p["lluvia_hasta"]]

    # accidentes: los de siempre hasta 'volver', y desde ahí los de la fuente
    brutos = d1.accidentes(d)
    reciente = pd.concat([a[(a.startDate.str[:10] >= volver) & (a.startDate.str[:10] < desde)][d1.CAMPOS], brutos])
    reciente["startDate"] = pd.to_datetime(reciente.startDate, format="ISO8601").dt.strftime("%Y-%m-%d %H:%M:%S")
    for c in ("incidenceId", "pkStart", "latitude", "longitude"):
        reciente[c] = pd.to_numeric(reciente[c])
    r = prep.accidentes(reciente, ll, hor.astype({"hora": "int32"}), est)
    # si la lluvia por hora de un accidente ya se conocía y ahora no se ha vuelto a leer, se conserva
    previa = a.set_index("incidenceId")
    for c in ("lluvia_hora_mm", "lluvia_3h_previas_mm", "calzada"):
        r[c] = r[c].astype(object).where(r[c].notna(), r.incidenceId.map(previa[c]))
    a2 = pd.concat([a[a.startDate.str[:10] < volver], r], ignore_index=True)[list(a.columns)]
    a2 = a2.drop_duplicates("incidenceId").sort_values("incidenceId")
    a2["codigo_municipio"] = pd.to_numeric(a2.codigo_municipio).astype("Int64")   # sin decimales aunque falte alguno

    # tramos: solo se piden los minutos al hospital y el tráfico de los kilómetros que no estaban
    t0 = pd.read_csv(DATOS / "tramos_indicadores.csv")
    b = a2.dropna(subset=["road", "pkStart"]).copy()
    b["km"] = b.pkStart.astype(float).astype(int)
    t = b.groupby(["road", "km"]).agg(acc=("incidenceId", "size"), lat=("latitude", "mean"), lon=("longitude", "mean")).reset_index()
    t = t.merge(t0.drop(columns=["tasa", "ic_inf", "ic_sup"]), on=["road", "km"], how="left", indicator=True)
    nuevo = t._merge == "left_only"
    if nuevo.any():
        Path("datos_brutos/osrm").mkdir(parents=True, exist_ok=True)
        n = prep.tiempos(t.loc[nuevo, ["road", "km", "acc", "lat", "lon"]].copy())
        aforos = prep.imd()
        n["imd"] = [prep.imd_km(aforos, x.road, x.km) for x in n.itertuples()]
        t = pd.concat([t[~nuevo], n]).sort_values(["road", "km"])
    t = prep.tasas(t, DIAS)[list(t0.columns)].round(3)

    a2.to_csv(DATOS / "accidentes_gipuzkoa.csv", index=False, lineterminator="\n")
    ll.to_csv(DATOS / "lluvia_diaria_gipuzkoa.csv", index=False, lineterminator="\n")
    t.to_csv(DATOS / "tramos_indicadores.csv", index=False, lineterminator="\n")
    ruta.write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")

    # las tasas según cómo es cada km dependen de los accidentes y de los días observados
    c = json.loads((DATOS / "cruces.json").read_text(encoding="utf-8"))
    c["perfil"] = import_module("5_cruces").perfil()
    (DATOS / "cruces.json").write_text(json.dumps(c, ensure_ascii=False, indent=1, allow_nan=False), encoding="utf-8", newline="\n")
    print(f"Accidentes: {len(a)} -> {len(a2)} | hasta {p['periodos'][-1][1]} | lluvia hasta {p['lluvia_hasta']} | "
          f"huecos nuevos: {huecos} | tramos nuevos: {int(nuevo.sum())}")


if __name__ == "__main__":
    ayer = str(datetime.now(ZoneInfo("Europe/Madrid")).date() - timedelta(days=1))
    main(min(sys.argv[1], ayer) if len(sys.argv) > 1 else ayer)
