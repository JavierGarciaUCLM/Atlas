// Cálculo de tramos a partir de datos.json. Debe dar las mismas cifras que generar_mapa (tools.py):
// pruebas.py compara los dos. No toca el DOM, así que también se ejecuta con Node.

const redondear = x => Math.round(x * 100) / 100;

// El IC95 de un tramo frente a la tasa conjunta de los tramos con tráfico parecido (tercil de IMD)
export function clase(D, imd, ic) {
  const ref = D.meta.referencia;
  const r = ref.tasas[ref.cortes.filter(c => c <= imd).length];
  return ic[0] > r ? 'alta' : ic[1] < r ? 'baja' : 'no_concluyente';
}

// filtros: {min, carretera, causa, anio (0 = ambos), lluvia (mm mínimos; -1 = sin filtro), color}
export function calcularTramos(D, f) {
  const conTasa = f.color === 'tasa';
  if (conTasa && f.lluvia >= 0) return {error: 'tasa_lluvia', tramos: [], min: f.min, accidentes: 0};
  const min = conTasa ? Math.max(f.min, D.meta.min_tasa) : f.min;
  const dias = D.meta.dias[String(f.anio)];
  const grupos = new Map();
  let accidentes = 0;
  for (const [r, km, anio, c, lat, lon, mm, m] of D.accidentes) {
    if (f.carretera && D.carreteras[r] !== f.carretera) continue;
    if (f.causa && D.causas[c] !== f.causa) continue;
    if (f.anio && anio !== f.anio) continue;
    if (f.lluvia >= 0 && !(mm !== null && mm >= f.lluvia)) continue;
    accidentes++;
    const clave = D.carreteras[r] + '|' + km;
    if (!grupos.has(clave)) grupos.set(clave, {road: D.carreteras[r], km, n: 0, lat: 0, lon: 0, causas: {}, munis: {}});
    const g = grupos.get(clave);
    g.n++; g.lat += lat; g.lon += lon;
    g.causas[D.causas[c]] = (g.causas[D.causas[c]] || 0) + 1;
    if (m >= 0) g.munis[D.municipios[m]] = (g.munis[D.municipios[m]] || 0) + 1;
  }
  const tramos = [];
  for (const [clave, g] of grupos) {
    if (g.n < min) continue;
    const ind = D.tramos[clave];
    const imd = ind && ind[0] !== null ? ind[0] : null;
    let tasa = null, ic = null, sinTasa = null, cl = null;
    if (imd === null) sinTasa = 'sin_imd';
    else if (f.lluvia >= 0) sinTasa = 'lluvia';
    else if (g.n < D.meta.min_tasa) sinTasa = 'pocos';
    else {
      const e = imd * dias / 1e6;
      tasa = redondear(g.n / e);
      ic = D.poisson[g.n].map(x => redondear(x / e));
      cl = clase(D, imd, ic);
    }
    const v = {accidentes: g.n, trafico: imd === null ? null : Math.round(imd), tasa}[f.color];
    if (v === null) continue;
    // municipio más frecuente; en empate, el primero por orden alfabético
    const municipio = Object.entries(g.munis).sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : 1))[0];
    tramos.push({
      road: g.road, km: g.km, n: g.n, v, imd: imd === null ? null : Math.round(imd), tasa, ic, sinTasa, clase: cl,
      lat: g.lat / g.n, lon: g.lon / g.n,
      causas: Object.entries(g.causas).sort((a, b) => b[1] - a[1]),
      municipio: municipio ? municipio[0] : null,
      hospital: ind ? D.hospitales[ind[1]] : null, minHospital: ind ? ind[2] : null, minDonostia: ind ? ind[3] : null,
    });
  }
  tramos.sort((a, b) => b.v - a.v);
  return {error: null, tramos, min, accidentes};
}

// Accidentes por municipio de la vía, para cruzarlos con un indicador de Udalmap
export function accidentesPorMunicipio(D) {
  const n = {};
  for (const fila of D.accidentes) if (fila[7] >= 0) {
    const codigo = D.codigos[D.municipios[fila[7]]];
    n[codigo] = (n[codigo] || 0) + 1;
  }
  return n;
}
