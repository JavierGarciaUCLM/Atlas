"""Cruces que no caben en la página ni en el contenedor porque usan datos grandes: tráfico medido cada 30 minutos,
meteorología por hora y el resto de incidencias. Calcula los resultados y los deja en datos/cruces.json.
Antes: 1_descargar_accidentes.py, 2_preparar_datos.py y 4_descargar_trafico.py.   Uso: python 5_cruces.py"""
import glob, json
import numpy as np
import pandas as pd
from scipy.stats import chi2

from tools import DATOS, _accidentes, _observado, _razon_ic

REPETICIONES = 1000
FRANJAS = [("Noche (22 a 6 h)", lambda h: (h >= 22) | (h < 6)), ("Punta de mañana (7 a 9 h)", lambda h: (h >= 7) & (h <= 9)),
           ("Centro del día (10 a 16 h)", lambda h: (h >= 10) & (h <= 16)), ("Tarde (17 a 21 h)", lambda h: (h >= 17) & (h <= 21))]
BANDAS_DIA = [(0, 0.1, "Sin lluvia"), (0.1, 5, "Menos de 5 mm"), (5, 20, "De 5 a 20 mm"), (20, 50, "De 20 a 50 mm"),
              (50, float("inf"), "50 mm o más")]
ESTADOS = [("Mojada, sin llover", lambda h: (h.lluvia_hora_mm == 0) & (h.lluvia_3h_previas_mm > 0)),
           ("Lloviendo, menos de 0,5 mm/h", lambda h: (h.lluvia_hora_mm > 0) & (h.lluvia_hora_mm < 0.5)),
           ("Lloviendo, de 0,5 a 2 mm/h", lambda h: (h.lluvia_hora_mm >= 0.5) & (h.lluvia_hora_mm < 2)),
           ("Lloviendo, de 2 a 5 mm/h", lambda h: (h.lluvia_hora_mm >= 2) & (h.lluvia_hora_mm < 5)),
           ("Lloviendo, 5 mm/h o más", lambda h: h.lluvia_hora_mm >= 5)]
r2 = lambda x: None if x is None or pd.isna(x) else round(float(x), 2)


def poisson(n, e):
    """Tasa n/e con su IC95 exacto de Poisson."""
    return r2(n / e), r2(chi2.ppf(.025, 2 * n) / 2 / e if n else 0), r2(chi2.ppf(.975, 2 * (n + 1)) / 2 / e)


def trafico():
    """Tráfico medido por estación y media hora (todos los sentidos juntos), solo en días con registro de accidentes."""
    d = pd.concat(pd.read_parquet(f) for f in sorted(glob.glob("datos_brutos/trafico/*.parquet")))
    d = d[_observado(d.fecha)].rename(columns={"estacion": "etd"})
    e = d.groupby(["road", "etd", "pk_ini", "pk_fin", "fecha", "media_hora"], as_index=False)[["veh", "pesados", "vel_veh"]].sum()
    e = e[e.veh > 0]   # una media hora sin ningún vehículo en todo el tramo es un detector parado, no una carretera vacía
    e["hora"], e["km"] = e.media_hora.str[:2].astype(int), e.pk_fin - e.pk_ini
    e["vkm"], e["dow"] = e.veh * e.km, pd.to_datetime(e.fecha).dt.dayofweek
    return e


def accidentes_medidos(e):
    """Accidentes del periodo con tráfico que caen en el tramo de una estación."""
    a = _accidentes()
    a = a[(a.fecha >= e.fecha.min()) & (a.fecha <= e.fecha.max())].copy()
    a["pk"], a["hora"] = pd.to_numeric(a.pkStart), a.startDate.str[11:13].astype(int)
    est = e[["road", "etd", "pk_ini", "pk_fin"]].drop_duplicates()
    m = a.merge(est, on="road")
    m = m[(m.pk >= m.pk_ini) & (m.pk <= m.pk_fin)]
    t = pd.to_datetime(m.startDate, format="ISO8601").dt.floor("30min")          # solo cuenta si la estación medía en ese momento
    m = m.assign(fecha_t=t.dt.strftime("%Y-%m-%d"), media_hora=t.dt.strftime("%H:%M"))
    m = m.merge(e[["etd", "fecha", "media_hora"]].rename(columns={"fecha": "fecha_t"}).drop_duplicates(), on=["etd", "fecha_t", "media_hora"])
    return a, m.drop(columns=["fecha_t", "media_hora"]).drop_duplicates("incidenceId")


def riesgo_hora(e, m):
    h = e.groupby(["etd", "fecha", "hora", "dow"], as_index=False)[["vkm", "veh", "pesados"]].sum()
    h = h.merge(m.groupby(["etd", "fecha", "hora"]).size().rename("n").reset_index(), on=["etd", "fecha", "hora"], how="left").fillna({"n": 0})
    franjas = []
    for dia, md in (("De lunes a viernes", h.dow < 5), ("Sábados y domingos", h.dow >= 5)):
        for nombre, f in FRANJAS + [("Todo el día", lambda x: x >= 0)]:
            s = h[md & f(h.hora)]
            tasa, lo, hi = poisson(int(s.n.sum()), s.vkm.sum() / 1e6)
            franjas.append({"dia": dia, "franja": nombre, "acc": int(s.n.sum()), "vkm_millones": round(s.vkm.sum() / 1e6, 1),
                            "tasa": tasa, "ic": [lo, hi], "pct_trafico": round(100 * s.vkm.sum() / h.vkm[md].sum(), 1),
                            "pct_pesados": round(100 * s.pesados.sum() / s.veh.sum(), 1)})
    horas = {}
    for clave, md in (("laborables", h.dow < 5), ("finde", h.dow >= 5)):
        g = h[md].groupby("hora").agg(n=("n", "sum"), vkm=("vkm", "sum")).reindex(range(24), fill_value=0)
        horas[clave] = [{"acc": int(n), "tasa": r2(n / v * 1e6) if v else None} for n, v in zip(g.n, g.vkm)]
    return {"franjas": franjas, "horas": horas, "accidentes": int(h.n.sum())}


def lluvia_trafico(e, m):
    """Días con lluvia frente a días secos, por vehículo-km medido ese día en ese tramo."""
    a = _accidentes().dropna(subset=["road", "km"])
    meteo = a.groupby(["road", "km"]).estacion.agg(lambda s: s.mode().iloc[0]).reset_index()
    est = e[["road", "etd", "pk_ini", "pk_fin"]].drop_duplicates()
    est["medio"] = (est.pk_ini + est.pk_fin) / 2
    cerca = est.merge(meteo, on="road")          # la estación meteorológica del km con accidentes más próximo al tramo
    cerca = cerca.loc[(cerca.km + 0.5 - cerca.medio).abs().groupby(cerca.etd).idxmin(), ["etd", "estacion"]]
    dia = e.groupby(["etd", "fecha"], as_index=False).agg(vkm=("vkm", "sum"), medias_horas=("media_hora", "nunique"))
    dia = dia[dia.medias_horas >= 46].merge(cerca, on="etd")     # días medidos casi enteros
    dia = dia.merge(m.groupby(["etd", "fecha"]).size().rename("n").reset_index(), on=["etd", "fecha"], how="left").fillna({"n": 0})
    ll = pd.read_csv(DATOS / "lluvia_diaria_gipuzkoa.csv")
    dia = dia.merge(ll, on=["estacion", "fecha"]).dropna(subset=["precipitacion_mm"])
    dia["lluvia"] = dia.precipitacion_mm >= 1
    por = dia.groupby(["fecha", "lluvia"])[["n", "vkm"]].sum().unstack(fill_value=0)
    A = por[[("n", True), ("vkm", True), ("n", False), ("vkm", False)]].values
    razon = lambda s: (s[..., 0] / s[..., 1]) / (s[..., 2] / s[..., 3])
    i = np.random.default_rng(0).integers(0, len(A), (REPETICIONES, len(A)))
    lo, hi = np.nanpercentile(razon(A[i].sum(1)), [2.5, 97.5])
    por_dia = dia.groupby("lluvia").n.mean()
    dia["dow"] = pd.to_datetime(dia.fecha).dt.dayofweek
    x = dia.groupby(["etd", "dow", "lluvia"]).vkm.mean().unstack().dropna()
    return {"estaciones": int(dia.etd.nunique()), "dias_estacion": int(len(dia)), "acc_lluvia": int(A[:, 0].sum()),
            "acc_seco": int(A[:, 2].sum()), "vkm_lluvia_millones": round(A[:, 1].sum() / 1e6, 1),
            "vkm_seco_millones": round(A[:, 3].sum() / 1e6, 1), "razon_vkm": r2(razon(A.sum(0))), "ic": [r2(lo), r2(hi)],
            "razon_dia": r2(por_dia[True] / por_dia[False]), "trafico_lluvia_sobre_seco": r2((x[True] / x[False]).median())}


def calzada():
    """Accidentes por estación y hora según el estado de la calzada, frente a calzada seca. Cada estado se compara
    dentro de la misma hora del día y el mismo día de la semana (Mantel-Haenszel), con IC95 remuestreando fechas."""
    h = pd.read_parquet("datos_brutos/meteo_horaria.parquet").dropna(subset=["lluvia_hora_mm", "lluvia_3h_previas_mm"])
    h = h[_observado(h.fecha)]
    a = _accidentes()
    n = a.assign(hora=a.startDate.str[11:13].astype(int)).groupby(["estacion", "fecha", "hora"]).size().rename("n").reset_index()
    h = h.merge(n, on=["estacion", "fecha", "hora"], how="left").fillna({"n": 0})
    h["estrato"] = pd.to_datetime(h.fecha).dt.dayofweek * 24 + h.hora
    seca = (h.lluvia_hora_mm == 0) & (h.lluvia_3h_previas_mm == 0)
    fechas = {f: i for i, f in enumerate(sorted(h.fecha.unique()))}
    rng = np.random.default_rng(0).integers(0, len(fechas), (REPETICIONES, len(fechas)))
    pesos = np.stack([np.bincount(r, minlength=len(fechas)) for r in rng])        # veces que sale cada fecha
    filas = [{"estado": "Seca", "acc": int(h.n[seca].sum()), "horas": int(seca.sum()), "razon": 1.0, "ic": None}]
    for nombre, f in ESTADOS:
        g = f(h)
        x = h[g | seca]
        M = np.zeros((len(fechas), 168, 4))                                     # a1, d1, a0, d0 por fecha y estrato
        fi, es, gi = x.fecha.map(fechas).values, x.estrato.values, g[x.index].values
        np.add.at(M, (fi, es, np.where(gi, 0, 2)), x.n.values)
        np.add.at(M, (fi, es, np.where(gi, 1, 3)), 1)

        def mh(S):
            T = S[..., 1] + S[..., 3]
            with np.errstate(divide="ignore", invalid="ignore"):
                num, den = np.nan_to_num(S[..., 0] * S[..., 3] / T), np.nan_to_num(S[..., 2] * S[..., 1] / T)
            return num.sum(-1) / den.sum(-1)
        boot = mh(np.einsum("rf,fsk->rsk", pesos, M))
        lo, hi = np.nanpercentile(boot, [2.5, 97.5])
        filas.append({"estado": nombre, "acc": int(h.n[g].sum()), "horas": int(g.sum()), "razon": r2(mh(M.sum(0))), "ic": [r2(lo), r2(hi)]})
    return {"filas": filas, "accidentes": int(h.n.sum())}


def peligros():
    """Otras incidencias de la misma fuente (desprendimientos, balsas de agua, averías) según la lluvia del día."""
    d = pd.concat(pd.DataFrame(json.load(open(f, encoding="utf-8"))["incidences"]) for f in sorted(glob.glob("datos_brutos/anual/*.json")))
    d = d.drop_duplicates("incidenceId")
    g = d[(d.province.fillna("").str.strip().str.upper() == "GIPUZKOA") & (d.sourceId == "1")
          & d.incidenceType.isin(["Seguridad vial", "Meteorológica"])].copy()
    g["fecha"], g["road"] = g.startDate.str[:10], g.road.str.strip()
    g = g[_observado(g.fecha)].drop_duplicates(["startDate", "road", "pkStart", "cause", "direction"])
    g["lat"], g["lon"] = pd.to_numeric(g.latitude), pd.to_numeric(g.longitude)
    est = pd.read_csv("estaciones_lluvia.csv")
    la1, lo1 = np.radians(g.lat.values)[:, None], np.radians(g.lon.values)[:, None]
    la2, lo2 = np.radians(est.latitude.values)[None, :], np.radians(est.longitude.values)[None, :]
    dist = np.sin((la2 - la1) / 2) ** 2 + np.cos(la1) * np.cos(la2) * np.sin((lo2 - lo1) / 2) ** 2
    g["estacion"] = est.estacion.values[dist.argmin(1)]
    ll = pd.read_csv(DATOS / "lluvia_diaria_gipuzkoa.csv")
    ll = ll[_observado(ll.fecha)].dropna()
    salida = {"recuento": {k: int(v) for k, v in g.cause.value_counts().items()}}
    for clave, causa in (("desprendimientos", "Desprendimiento"), ("averias", "Avería")):
        n = g[g.cause == causa].groupby(["estacion", "fecha"]).size().rename("n").reset_index()
        t = ll.merge(n, on=["estacion", "fecha"], how="left").fillna({"n": 0}).reset_index(drop=True)
        base = t.precipitacion_mm < BANDAS_DIA[0][1]
        filas = [{"banda": BANDAS_DIA[0][2], "casos": int(t.n[base].sum()), "dias": int(base.sum()), "razon": 1.0, "ic": None}]
        for lo, hi, nombre in BANDAS_DIA[1:]:
            r = _razon_ic(t, (t.precipitacion_mm >= lo) & (t.precipitacion_mm < hi), base)
            if r:
                filas.append({"banda": nombre, "casos": r["acc"], "dias": r["dias"], "razon": r2(r["razon"]), "ic": [r2(r["ic_inf"]), r2(r["ic_sup"])]})
        salida[clave] = filas
    x = g[g.cause == "Desprendimiento"].copy()
    x["km"] = pd.to_numeric(x.pkStart).astype(int)
    top = x.groupby(["road", "km"]).agg(n=("km", "size"), lat=("lat", "mean"), lon=("lon", "mean"),
                                        municipio=("cityTown", lambda s: s.mode().iloc[0] if s.notna().any() else None)).reset_index()
    top = top.sort_values("n", ascending=False).head(30)
    salida["tramos"] = [{"road": r.road, "km": int(r.km), "n": int(r.n), "lat": round(r.lat, 5), "lon": round(r.lon, 5),
                         "municipio": r.municipio} for r in top.itertuples()]
    return salida


def retraso(e, m):
    """Velocidad en las 3 horas siguientes a cada accidente frente a lo habitual en ese tramo, ese día de la semana y
    esa media hora. Como control, las mismas horas una y dos semanas antes y después."""
    e = e.assign(vel=e.vel_veh / e.veh, t=pd.to_datetime(e.fecha + " " + e.media_hora))
    base = e.groupby(["etd", "dow", "media_hora"]).agg(vel_b=("vel", "median")).reset_index()
    ei = e.merge(base, on=["etd", "dow", "media_hora"]).drop_duplicates(["etd", "t"]).set_index(["etd", "t"]).sort_index()

    def ventana(etd, t0):
        idx = [(etd, t0 + pd.Timedelta(minutes=30 * i)) for i in range(6)]
        if any(i not in ei.index for i in idx):
            return None
        w = ei.loc[idx]
        perdido = (w.veh * w.km * (1 / w.vel - 1 / w.vel_b)).clip(lower=0).sum()          # vehículos-hora
        return (w.vel - w.vel_b).min(), perdido
    filas = []
    for r in m.itertuples():
        t0 = pd.Timestamp(r.startDate).floor("30min")
        v = ventana(r.etd, t0)
        p = [x for x in (ventana(r.etd, t0 + pd.Timedelta(weeks=k)) for k in (-2, -1, 1, 2)) if x]
        if v and p:
            filas.append({"road": r.road, "caida": v[0], "perdido": v[1], "p_caida": [x[0] for x in p], "p_perdido": np.mean([x[1] for x in p])})
    f = pd.DataFrame(filas)
    control = np.concatenate(f.p_caida.values)
    res = lambda s: {"acc": int(len(s)), "pct_caida_15": round(100 * (s.caida < -15).mean(), 1),
                     "veh_hora_por_accidente": round((s.perdido - s.p_perdido).mean(), 1)}
    return {**res(f), "pct_caida_15_control": round(100 * (control < -15).mean(), 1),
            "caida_mediana": round(f.caida.median(), 1), "caida_mediana_control": round(float(np.median(control)), 1),
            "veh_hora_total": int((f.perdido - f.p_perdido).sum()),
            "carreteras": [{"road": k, **res(s)} for k, s in sorted(f.groupby("road"), key=lambda x: -len(x[1])) if len(s) >= 20]}


def denso(e, m):
    """Accidentes por vehículo-km según cómo iba el tráfico en la media hora anterior (para que no cuente el atasco que
    provoca el propio accidente). La velocidad se compara con la habitual de cada estación sin tráfico (percentil 85)."""
    e = e.assign(t=pd.to_datetime(e.fecha + " " + e.media_hora))
    n = m.assign(t=pd.to_datetime(m.startDate, format="ISO8601").dt.floor("30min")).groupby(["etd", "t"]).size().rename("n").reset_index()
    antes = e[["etd", "t", "veh", "vel_veh"]].assign(t=e.t + pd.Timedelta(minutes=30))
    z = e.merge(antes, on=["etd", "t"], suffixes=("", "_antes")).merge(n, on=["etd", "t"], how="left").fillna({"n": 0})
    z["vel"] = z.vel_veh_antes / z.veh_antes
    z["rel"] = z.vel / z.groupby("etd").vel.transform(lambda v: v.quantile(.85))
    estados = [("Fluido (90 % o más de la velocidad libre)", z.rel >= .9), ("Denso (del 70 al 90 %)", (z.rel >= .7) & (z.rel < .9)),
               ("Congestión (menos del 70 %)", z.rel < .7)]

    def tabla(f):
        filas = []
        for nombre, g in estados:
            x = z[g & f]
            tasa, lo, hi = poisson(int(x.n.sum()), x.vkm.sum() / 1e6)
            filas.append({"estado": nombre, "acc": int(x.n.sum()), "vkm_millones": round(x.vkm.sum() / 1e6, 1), "tasa": tasa, "ic": [lo, hi]})
        return filas
    return {"todas": tabla(z.rel.notna()), "N-1": tabla(z.road == "N-1")}


def perfil():
    """Tasa de accidentes del registro y de víctimas del anuario según los rasgos físicos de cada km (datos/kilometros.csv)."""
    from tools import DIAS, _victimas
    k = pd.read_csv(DATOS / "kilometros.csv")
    a = _accidentes().dropna(subset=["km"])
    n = a.groupby(["road", "km"]).size().rename("acc").reset_index().astype({"km": int})
    vic = _victimas()
    v = vic.groupby(["road", "km"])[["accidentes_victimas", "fallecidas", "heridas_graves"]].sum().reset_index()
    k = k.merge(n, how="left").merge(v, how="left").fillna({"acc": 0, "accidentes_victimas": 0, "fallecidas": 0, "heridas_graves": 0})
    k = k[k.imd.notna()]
    k["graves"] = k.fallecidas + k.heridas_graves
    k["e"], k["ev"] = k.imd * DIAS / 1e6, k.imd * 365.25 * vic.anio.nunique() / 1e8   # millones y cientos de millones de veh-km
    r = k[k.road.isin(set(a.road))]                                            # carreteras que el registro sí cubre

    def fila(nombre, x, col="acc", e="e"):
        tasa, lo, hi = poisson(int(x[col].sum()), x[e].sum())
        return {"grupo": nombre, "km": int(len(x)), "casos": int(x[col].sum()), "tasa": tasa, "ic": [lo, hi]}
    rasgos = {}
    for dc, clave in ((1, "doble"), (0, "unica")):
        x = r[r.doble_calzada == dc]
        filas = [fila("Todos los km", x), fila("Con túnel (100 m o más)", x[x.tunel_m >= 100]), fila("Con rotonda", x[x.rotonda == 1]),
                 fila("Con enlace", x[x.enlace == 1]), fila("Con radar fijo", x[x.radar_kmh.notna()])]
        for col, nombre in (("curvatura_grados_km", "Curvas"), ("pendiente_media_pct", "Pendiente")):
            q = pd.qcut(x[col], 3, labels=["pocas", "intermedias", "muchas"] if nombre == "Curvas" else ["suave", "intermedia", "fuerte"])
            filas += [fila(f"{nombre}: {g} ({x[col][q == g].min():g} a {x[col][q == g].max():g}{' grados por km' if nombre == 'Curvas' else ' %'})".replace(".", ","), x[q == g]) for g in q.cat.categories]
        rasgos[clave] = [f for f in filas if f["km"] >= 5]
    gravedad = []
    for dc, nombre in ((1, "Doble calzada (autopistas, autovías)"), (0, "Calzada única")):
        x = k[k.doble_calzada == dc]
        gravedad.append({"calzada": nombre, "km": int(len(x)), "con_victimas": fila("", x, "accidentes_victimas", "ev"), "graves": fila("", x, "graves", "ev")})
    c = k.groupby("road").agg(km=("km", "size"), victimas=("accidentes_victimas", "sum"), graves=("graves", "sum"), ev=("ev", "sum"), doble=("doble_calzada", "sum")).reset_index()
    c = c[c.graves >= 10].sort_values("graves", ascending=False)
    carreteras = []
    for x in c.itertuples():
        tasa, lo, hi = poisson(int(x.graves), x.ev)
        carreteras.append({"road": x.road, "km": int(x.km), "doble": int(x.doble), "con_victimas": int(x.victimas), "graves": int(x.graves), "tasa": tasa, "ic": [lo, hi]})
    return {"km": int(len(k)), "anios_victimas": [int(vic.anio.min()), int(vic.anio.max())], "rasgos": rasgos, "gravedad": gravedad, "carreteras": carreteras}


def nieve():
    """Días con nieve, hielo, cadenas o cierre en algún puerto de Gipuzkoa frente al resto de días de noviembre a marzo."""
    d = pd.concat(pd.DataFrame(json.load(open(f, encoding="utf-8"))["incidences"]) for f in sorted(glob.glob("datos_brutos/anual/*.json")))
    p = d[(d.province.fillna("").str.strip().str.upper() == "GIPUZKOA") & (d.incidenceType == "Puertos de montaña")].drop_duplicates("incidenceId")
    malo = p[p.incidenceLevel.str.contains("Cadenas|Cerrado", na=False) | p.cause.isin(["Nevando", "Nieve", "Nieve / Hielo", "Hielo"])]
    con_nieve = set(malo.startDate.str[:10])
    a = _accidentes()
    ll = pd.read_csv(DATOS / "lluvia_diaria_gipuzkoa.csv").groupby("fecha").precipitacion_mm.mean()
    dias = pd.DataFrame({"fecha": ll.index, "mm": ll.values})
    dias = dias[_observado(dias.fecha) & dias.fecha.str[5:7].isin(["11", "12", "01", "02", "03"])]
    dias = dias.merge(a.groupby("fecha").size().rename("n").reset_index(), how="left").fillna({"n": 0})
    dias["nieve"] = dias.fecha.isin(con_nieve)

    def razon(x, base):
        i = np.random.default_rng(0).integers(0, len(x), (REPETICIONES, len(x)))
        j = np.random.default_rng(1).integers(0, len(base), (REPETICIONES, len(base)))
        b = x.n.values[i].mean(1) / base.n.values[j].mean(1)
        return {"razon": r2(x.n.mean() / base.n.mean()), "ic": [r2(v) for v in np.percentile(b, [2.5, 97.5])], "dias_base": int(len(base)), "por_dia_base": r2(base.n.mean())}
    x = dias[dias.nieve]
    return {"dias": int(len(x)), "acc": int(x.n.sum()), "por_dia": r2(x.n.mean()), "frente_al_resto": razon(x, dias[~dias.nieve]),
            "frente_a_lluvia": razon(x, dias[~dias.nieve & (dias.mm >= 5)]), "puertos": int(p.groupby(["road", "direction"]).ngroups)}


def encadenados():
    """Accidentes precedidos por otro en la misma carretera, a 1-3 km, entre 10 minutos y 2 horas antes. Como control, la
    misma cuenta con el accidente previo desplazado una y dos semanas. Los del mismo km no entran: pueden ser el mismo
    accidente anotado dos veces."""
    a = _accidentes()[["incidenceId", "road", "pkStart", "startDate", "cause", "direction"]].copy()
    a["pk"], a["t"] = pd.to_numeric(a.pkStart), pd.to_datetime(a.startDate, format="ISO8601")

    def pares(desfase):
        q = a.merge(a.assign(t=a.t + desfase), on="road", suffixes=("", "_o"))
        q = q[(q.incidenceId != q.incidenceId_o) & (q.t > q.t_o) & (q.t - q.t_o <= pd.Timedelta(hours=2))]
        return q.assign(dpk=(q.pk - q.pk_o).abs(), minutos=(q.t - q.t_o).dt.total_seconds() / 60)
    real = pares(pd.Timedelta(0))
    estricto = lambda q: q[(q.dpk >= 1) & (q.dpk <= 3) & (q.minutos >= 10)].incidenceId.nunique()
    control = [estricto(pares(pd.Timedelta(weeks=s))) for s in (-2, -1, 1, 2)]
    mismo = real[(real.dpk == 0) & (real.cause == real.cause_o) & (real.direction == real.direction_o)]
    return {"accidentes": int(len(a)), "encadenados": int(estricto(real)), "control_medio": round(float(np.mean(control)), 1), "control": [int(c) for c in control],
            "mismo_punto": int(mismo.incidenceId.nunique()), "mismo_punto_30min": int(mismo[mismo.minutos <= 30].incidenceId.nunique())}


def main():
    e = trafico()
    a, m = accidentes_medidos(e)
    e["semana"] = pd.to_datetime(e.fecha).dt.strftime("%G-%V")
    sem = e.drop_duplicates(["semana", "etd"]).groupby("semana").agg(estaciones=("etd", "size"), km=("km", "sum"), carreteras=("road", "nunique"))
    salida = {
        "trafico": {"desde": e.fecha.min(), "hasta": e.fecha.max(), "estaciones": int(sem.estaciones.median()), "km": round(float(sem.km.median()), 1),
                    "carreteras": int(sem.carreteras.median()), "semanas": int(len(sem)), "vkm_millones": round(e.vkm.sum() / 1e6),
                    "accidentes_periodo": int(len(a)), "accidentes_medidos": int(len(m)),
                    "por_carretera": {k: int(v) for k, v in m.road.value_counts().head(6).items()}},
        "riesgo_hora": riesgo_hora(e, m), "lluvia_trafico": lluvia_trafico(e, m), "calzada": calzada(),
        "peligros": peligros(), "retraso": retraso(e, m), "denso": denso(e, m), "perfil": perfil(),
        "nieve": nieve(), "encadenados": encadenados()}
    (DATOS / "cruces.json").write_text(json.dumps(salida, ensure_ascii=False, indent=1, allow_nan=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in salida.items() if k != "peligros"}, ensure_ascii=False)[:3000])


if __name__ == "__main__":
    main()
