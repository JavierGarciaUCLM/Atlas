"""Ficha física de cada kilómetro de las carreteras de ATLAS: coordenadas del punto kilométrico oficial (b5m, Diputación
Foral de Gipuzkoa), túneles, puentes, rotondas, enlaces y doble calzada (Base Topográfica Armonizada, geoEuskadi),
curvatura, pendiente (MDT LiDAR 2017 de 25 m, geoEuskadi) y radares fijos (Dirección de Tráfico del Gobierno Vasco).
Escribe datos/kilometros.csv.   Uso: python 7_kilometros.py   (descarga unos 125 MB la primera vez, en datos_brutos/red)"""
import importlib.util, json, os, re, struct, urllib.request, zipfile
import numpy as np
import pandas as pd
from PIL import Image

from tools import _tramos, _victimas

R = "datos_brutos/red/"
WFS = ("https://b5m.gipuzkoa.eus/ogc/wfs/gipuzkoa_wfs?service=WFS&version=2.0.0&request=GetFeature&typeNames="
       "ms:kp_kilometre_points&outputFormat=application/json;%20subtype=geojson&srsName=EPSG:")
BTA = ("https://www.geo.euskadi.eus/cartografia/DatosDescarga/Cartografia_Basica/BTA/RED_DE_TRANSPORTES/"
       "BTA_TRA_EJES_RED_VIARIA_L_5000_DICIEMBRE_2025.zip")
MDT = "ftp://ftp.geo.euskadi.eus/lidar/MDE/MAX_ACTUALIDAD/MDT_LIDAR_2017_ETRS89/mdt_lidar_2017_25m_etrs89.zip"
RADARES = "https://apps.trafikoa.euskadi.eus/lfr/web/trafikoa/cabinas-de-radar-fijo"
EJES = R + "BTA_TRA_EJES_RED_VIARIA_L_5000"
NOMBRE = {"N-I": "N-1", "N-121-A": "N-121A"}          # así los llama la fuente de accidentes
PASO = 50                                             # metros entre muestras del eje para la pendiente


def bajar(url, ruta):
    if not os.path.exists(ruta):
        os.makedirs(R, exist_ok=True)
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "ATLAS"}), timeout=900) as r:
            open(ruta + ".tmp", "wb").write(r.read())
        os.replace(ruta + ".tmp", ruta)
    return ruta


def marcadores():
    """Un punto por carretera y km entero: el punto kilométrico oficial más cercano a ese km (como mucho a 350 m)."""
    utm = json.load(open(bajar(WFS + "25830", R + "pk_25830.json"), encoding="utf-8"))["features"]
    geo = {f["properties"]["b5mcode"]: f["geometry"]["coordinates"]
           for f in json.load(open(bajar(WFS + "4326", R + "pk_4326.json"), encoding="utf-8"))["features"]}
    p = pd.DataFrame([{"road": f["properties"]["road_name_es"], "kp": float(f["properties"]["kp"]), "ida": f["properties"]["way_es"] == "ida",
                       "x": f["geometry"]["coordinates"][0], "y": f["geometry"]["coordinates"][1],
                       "lon": geo[f["properties"]["b5mcode"]][0], "lat": geo[f["properties"]["b5mcode"]][1]} for f in utm])
    p["road"] = p.road.replace(NOMBRE)
    p["km"] = p.kp.round().astype(int)
    p["d"] = (p.kp - p.km).abs()
    p = p[p.d <= 0.35].sort_values(["road", "km", "d", "ida"], ascending=[True, True, True, False])
    return p.drop_duplicates(["road", "km"])[["road", "km", "x", "y", "lat", "lon"]]


def ejes(carreteras):
    """Tramos de la red viaria de esas carreteras: atributos y vértices (ETRS89 UTM 30N)."""
    if not os.path.exists(EJES + ".shp"):
        with zipfile.ZipFile(bajar(BTA, R + "ejes.zip")) as z:
            z.extractall(R, [n for n in z.namelist() if n.endswith((".shp", ".shx", ".dbf"))])
    with open(EJES + ".dbf", "rb") as f:
        n, cabecera, registro = struct.unpack("<4xIHH", f.read(12))
        f.seek(32)
        campos, pos = {}, 1
        while (c := f.read(32))[0] != 0x0D:
            campos[c[:11].split(b"\0")[0].decode()] = (pos, c[16])
            pos += c[16]
    d = np.memmap(EJES + ".dbf", dtype=np.uint8, mode="r", offset=cabecera, shape=(n, registro))
    campo = lambda k, ancho=None: np.char.strip(np.ascontiguousarray(d[:, campos[k][0]:campos[k][0] + (ancho or campos[k][1])]).view(f"S{ancho or campos[k][1]}").ravel())
    codigo = np.char.decode(campo("CODIGOC", 20), "latin1")
    inverso = {v: k for k, v in NOMBRE.items()}
    idx = np.flatnonzero(np.isin(codigo, [inverso.get(c, c) for c in carreteras]))
    sit, tramo = (np.char.decode(campo(k), "latin1") for k in ("SITUACION", "TTRAM_0027"))
    leyenda = np.char.decode(campo("LEY_SIMP_1", 60)[idx], "latin1")
    print("leyendas:", dict(zip(*np.unique(leyenda, return_counts=True))))
    tipo = dict(zip(idx, np.char.find(leyenda, "doble calzada") >= 0))
    shx = np.fromfile(EJES + ".shx", dtype=">i4", offset=100).reshape(-1, 2)
    salida = []
    with open(EJES + ".shp", "rb") as f:
        for i in idx:
            f.seek(int(shx[i, 0]) * 2 + 8)
            b = f.read(int(shx[i, 1]) * 2)
            partes, puntos = struct.unpack("<ii", b[36:44])
            ini = list(struct.unpack(f"<{partes}i", b[44:44 + 4 * partes])) + [puntos]
            xy = np.frombuffer(b, dtype="<f8", count=puntos * 2, offset=44 + 4 * partes).reshape(-1, 2)
            for a, z in zip(ini, ini[1:]):
                salida.append((NOMBRE.get(codigo[i], codigo[i]), sit[i], tramo[i], tipo[i], xy[a:z]))
    return salida


class Relieve:
    def __init__(self):
        if not os.path.exists(R + "mdt_lidar_2017_25m_etrs89.tif"):
            with zipfile.ZipFile(bajar(MDT, R + "mdt25.zip")) as z:
                z.extractall(R)
        Image.MAX_IMAGE_PIXELS = None
        self.z = np.asarray(Image.open(R + "mdt_lidar_2017_25m_etrs89.tif"))
        t = [float(v) for v in open(R + "mdt_lidar_2017_25m_etrs89.tfw").read().split()]
        self.paso, self.x0, self.y0 = t[0], t[4], t[5]

    def altura(self, xy):
        """Altura por interpolación bilineal; NaN fuera del modelo."""
        c, f = (xy[:, 0] - self.x0) / self.paso, (self.y0 - xy[:, 1]) / self.paso
        c0, f0 = np.floor(c).astype(int), np.floor(f).astype(int)
        ok = (c0 >= 0) & (f0 >= 0) & (c0 < self.z.shape[1] - 1) & (f0 < self.z.shape[0] - 1)
        c0, f0, dc, df = np.where(ok, c0, 0), np.where(ok, f0, 0), c - c0, f - f0
        v = (self.z[f0, c0] * (1 - dc) * (1 - df) + self.z[f0, c0 + 1] * dc * (1 - df)
             + self.z[f0 + 1, c0] * (1 - dc) * df + self.z[f0 + 1, c0 + 1] * dc * df)
        return np.where(ok & (v > -100), v, np.nan)


def km_de(xy, m):
    """Km al que pertenece cada punto: entre el punto kilométrico más cercano y su vecino más próximo al punto."""
    D = np.hypot(xy[:, None, 0] - m.x.values[None, :], xy[:, None, 1] - m.y.values[None, :])
    j = D.argmin(1)
    kms, pos = m.km.values, {k: i for i, k in enumerate(m.km.values)}
    dist = lambda k: np.array([D[n, pos[v]] if v in pos else np.inf for n, v in enumerate(k)])
    siguiente, anterior = dist(kms[j] + 1), dist(kms[j] - 1)
    km = np.where(siguiente <= anterior, kms[j], kms[j] - 1)
    return np.where((D.min(1) <= 1500) & np.isfinite(np.minimum(siguiente, anterior)), km, -1)


def radares():
    html = bajar(RADARES, R + "radares.html")
    r = re.findall(r'var popupValores = \["[^"]*","[^"]*","[^"]*","Gipuzkoa","([^"]*)","([\d.]+)","(\d+) km/h"', open(html, encoding="utf-8", errors="replace").read())
    d = pd.DataFrame(sorted(set(r)), columns=["road", "pk", "radar_kmh"])
    d["km"], d["radar_kmh"] = d.pk.astype(float).astype(int), d.radar_kmh.astype(int)
    return d.groupby(["road", "km"], as_index=False).radar_kmh.min()


def main():
    carreteras = sorted(set(_tramos().road) | set(_victimas().road))
    m = marcadores()
    m = m[m.road.isin(carreteras)]
    relieve, filas = Relieve(), []
    for road, sit, tramo, tipo, xy in ejes(sorted(m.road.unique())):
        mr = m[m.road == road]
        if len(xy) < 2 or len(mr) < 2:
            continue
        medio, largo = (xy[1:] + xy[:-1]) / 2, np.hypot(*(xy[1:] - xy[:-1]).T)
        km = km_de(medio, mr)
        rumbo = np.degrees(np.arctan2(*(xy[1:] - xy[:-1]).T[::-1]))
        giro = np.abs((np.diff(rumbo) + 180) % 360 - 180) if len(rumbo) > 1 else np.array([])
        giro = np.append(giro, 0)                                  # el giro en cada vértice se apunta al tramo que llega a él
        sube = np.zeros(len(largo))
        maxima = np.zeros(len(largo))
        if tramo == "TRO" and sit == "SUP" and largo.sum() >= 2 * PASO:
            s = np.concatenate([[0], np.cumsum(largo)])
            t = np.arange(0, s[-1], PASO)
            z = relieve.altura(np.column_stack([np.interp(t, s, xy[:, 0]), np.interp(t, s, xy[:, 1])]))
            pend = np.abs(z[2:] - z[:-2]) / (2 * PASO) * 100               # pendiente en ventanas de 100 m
            if len(pend) and np.isfinite(pend).any():
                en = np.clip(np.searchsorted(s, t[1:-1]) - 1, 0, len(largo) - 1)
                for e, p in zip(en, pend):
                    if np.isfinite(p):
                        sube[e] += p * PASO
                        maxima[e] = max(maxima[e], p)
        for k, l, g, sb, mx in zip(km, largo, giro, sube, maxima):
            if k >= 0:
                filas.append((road, k, sit, tramo, tipo, l, g, sb, mx))
    f = pd.DataFrame(filas, columns=["road", "km", "sit", "tramo", "tipo", "largo", "giro", "sube", "maxima"])
    tro = f[f.tramo == "TRO"]
    g = tro.groupby(["road", "km"])
    k = pd.DataFrame({"longitud_m": g.largo.sum(), "tunel_m": tro[tro.sit == "SUB"].groupby(["road", "km"]).largo.sum(),
                      "puente_m": tro[tro.sit == "ELE"].groupby(["road", "km"]).largo.sum(),
                      "curvatura_grados_km": g.giro.sum() / g.largo.sum() * 1000,
                      "pendiente_media_pct": g.sube.sum() / tro[(tro.sit == "SUP")].groupby(["road", "km"]).largo.sum(),
                      "pendiente_max_pct": g.maxima.max(),
                      "doble_calzada": g.apply(lambda s: s.largo[s.tipo].sum() > s.largo.sum() / 2, include_groups=False),
                      "rotonda": f[f.tramo == "ROT"].groupby(["road", "km"]).largo.sum() > 0,
                      "enlace": f[f.tramo == "ENL"].groupby(["road", "km"]).largo.sum() > 0}).reset_index()
    k = m[["road", "km", "lat", "lon"]].merge(k, on=["road", "km"], how="left").merge(radares(), on=["road", "km"], how="left")
    k = k[k.longitud_m.notna()]
    for c in ("tunel_m", "puente_m"):
        k[c] = k[c].fillna(0).round().astype(int)
    for c in ("doble_calzada", "rotonda", "enlace"):
        k[c] = k[c].fillna(False).astype(int)
    k["longitud_m"] = k.longitud_m.round().astype(int)
    k = k.round({"lat": 5, "lon": 5, "curvatura_grados_km": 0, "pendiente_media_pct": 1, "pendiente_max_pct": 1})
    spec = importlib.util.spec_from_file_location("preparar", "2_preparar_datos.py")      # mismo IMD y mismos tiempos que los tramos
    preparar = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(preparar)
    aforos = preparar.imd()

    def imd(road, km):
        ov = [(min(km + 1, r.pkf) - max(km, r.pki), r.imd) for r in aforos[aforos.road == road].itertuples()]
        ov = [(o, v) for o, v in ov if o > 0]
        L = sum(o for o, _ in ov)
        return round(sum(o * v for o, v in ov) / L) if L >= 0.5 else np.nan
    k["imd"] = [imd(r.road, r.km) for r in k.itertuples()]
    k = preparar.tiempos(k.reset_index(drop=True)).drop(columns=["km_hospital"])
    k.sort_values(["road", "km"]).to_csv("datos/kilometros.csv", index=False)
    print(len(k), "km de", k.road.nunique(), "carreteras | con túnel:", int((k.tunel_m > 0).sum()), "| con puente:", int((k.puente_m > 0).sum()),
          "| rotonda:", int(k.rotonda.sum()), "| enlace:", int(k.enlace.sum()), "| doble calzada:", int(k.doble_calzada.sum()), "| radar:", int(k.radar_kmh.notna().sum()), "| con IMD:", int(k.imd.notna().sum()))
    print(k.describe().round(1).to_string())
    print(k[k.road == "N-1"].head(12).to_string())


if __name__ == "__main__":
    main()
