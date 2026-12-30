// Incidencias de hoy en las carreteras de Gipuzkoa, leídas en vivo de la API de tráfico de Open Data Euskadi.
const API = 'https://api.euskadi.eus/traffic/v1.0/incidences/byDate/';
const ENTORNO = '/byLocation/43.15/-2.17/60';   // 60 km alrededor del centro de Gipuzkoa; después se filtra por provincia
const COLORES = {'Accidente': '#7d2510', 'Seguridad vial': '#d98a5b', 'Obras': '#f2dcb8'};
const $ = id => document.getElementById(id);

// Se queda con las incidencias de carretera de Gipuzkoa, sin repetidas y de la más reciente a la más antigua
export function filtrar(incidencias) {
  const vistas = new Set();
  return incidencias
    .filter(i => String(i.sourceId) === '1' && String(i.province).trim().toUpperCase() === 'GIPUZKOA'
      && i.incidenceType !== 'Puertos de montaña')
    .map(i => ({
      tipo: i.incidenceType, causa: i.cause && !/^(Desconocida|Otros)$/.test(i.cause) ? i.cause : '',
      road: String(i.road || '').trim(), km: Number.isFinite(parseFloat(i.pkStart)) ? Math.floor(parseFloat(i.pkStart)) : null,
      municipio: i.cityTown || '', sentido: String(i.direction || '').trim(), inicio: String(i.startDate),
      lat: parseFloat(i.latitude) || null, lon: parseFloat(i.longitude) || null,
    }))
    .sort((a, b) => b.inicio.localeCompare(a.inicio))
    .filter(i => {
      const clave = [i.tipo, i.causa, i.road, i.km, i.sentido, i.inicio.slice(0, 13)].join('|');
      return !vistas.has(clave) && vistas.add(clave);
    });
}

// Puertos cuyo último aviso del día no es «abierto» para todos los vehículos
export function puertosCerrados(incidencias) {
  const ultimo = new Map();
  for (const i of [...incidencias].sort((a, b) => String(a.startDate).localeCompare(String(b.startDate)))) {
    if (i.incidenceType === 'Puertos de montaña' && String(i.province).trim().toUpperCase() === 'GIPUZKOA')
      ultimo.set(`${String(i.road).trim()}|${i.pkStart}|${i.direction}`, i);
  }
  return [...new Set([...ultimo.values()].filter(i => /cadenas|cerrado/i.test(i.incidenceLevel || '')).map(i => String(i.road).trim()))].sort();
}

const hoy = () => new Date().toLocaleDateString('sv-SE', {timeZone: 'Europe/Madrid'});
const nombre = i => i.causa && i.causa !== i.tipo ? `${i.tipo}: ${i.causa.toLowerCase()}` : i.tipo;

export function iniciarAhora(D, nuevoMapa) {
  const historico = new Map();
  for (const [r, km] of D.accidentes) {
    const k = D.carreteras[r] + '|' + km;
    historico.set(k, (historico.get(k) || 0) + 1);
  }
  const cubiertas = new Set(D.carreteras);
  const antes = i => !cubiertas.has(i.road) ? 'no la cubre' : i.km === null ? 'sin km' : String(historico.get(`${i.road}|${i.km}`) || 0);
  const mapa = window.L ? nuevoMapa('mapa-ahora') : null;
  const capa = mapa && L.featureGroup().addTo(mapa);
  if (!mapa) $('mapa-ahora').hidden = true;
  else mapa.setView([43.14, -2.2], 9.5);

  function pintar(lista, cerrados) {
    const cuenta = t => lista.filter(i => i.tipo === t).length;
    const otras = lista.length - cuenta('Accidente') - cuenta('Seguridad vial') - cuenta('Obras');
    const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;
    const hora = new Date().toLocaleTimeString('es-ES', {hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Madrid'});
    $('texto-ahora').textContent = (lista.length
      ? `Hoy se han comunicado ${plural(lista.length, 'incidencia', 'incidencias')}: ${plural(cuenta('Accidente'), 'accidente', 'accidentes')}, `
        + `${plural(cuenta('Seguridad vial'), 'aviso', 'avisos')} de seguridad vial, ${plural(cuenta('Obras'), 'de obras', 'de obras')} y `
        + `${plural(otras, 'de otro tipo', 'de otro tipo')}.`
      : 'Hoy todavía no se ha comunicado ninguna incidencia.')
      + (cerrados.length ? ` Puertos con cadenas o cerrados según el último aviso: ${cerrados.join(', ')}.` : '')
      + ` Consultado a las ${hora}.`;
    $('tabla-ahora').tBodies[0].replaceChildren(...lista.map(i => {
      const tr = document.createElement('tr'), th = document.createElement('th');
      th.scope = 'row';
      th.textContent = i.inicio.slice(11, 16) || 'sin hora';
      tr.append(th, ...[[nombre(i)], [i.road + (i.km === null ? '' : ` km ${i.km}`)], [i.municipio || 'sin dato'], [i.sentido || 'sin dato'], [antes(i), 'num']]
        .map(([texto, clase]) => { const td = document.createElement('td'); td.textContent = texto; if (clase) td.className = clase; return td; }));
      return tr;
    }));
    $('caja-ahora').hidden = !lista.length;
    if (!capa) return;
    capa.clearLayers();
    for (const i of [...lista].reverse().filter(x => x.lat && x.lon)) {
      const caja = document.createElement('div'), titulo = document.createElement('strong');
      titulo.textContent = nombre(i);
      const previos = antes(i);
      caja.append(titulo, document.createElement('br'), `${i.road}${i.km === null ? '' : ` km ${i.km}`}, ${i.inicio.slice(11, 16)}`,
        document.createElement('br'), /^\d+$/.test(previos) ? `Accidentes registrados en ese km (${D.meta.anios}): ${previos}` : 'El registro no cubre este punto');
      L.circleMarker([i.lat, i.lon], {radius: i.tipo === 'Accidente' ? 10 : 7, color: '#131211', weight: 1.5,
        fillColor: COLORES[i.tipo] || '#ffffff', fillOpacity: .95}).bindPopup(caja).addTo(capa);
    }
  }

  async function cargar() {
    const boton = $('recargar-ahora');
    boton.disabled = true;
    $('texto-ahora').textContent = 'Consultando la API de tráfico…';
    try {
      const r = await fetch(API + hoy().replaceAll('-', '/') + ENTORNO, {signal: AbortSignal.timeout(15000)});
      if (!r.ok) throw new Error(r.status);
      const d = await r.json();
      pintar(filtrar(d.incidences || []), puertosCerrados(d.incidences || []));
    } catch (e) {
      console.error('incidencias de hoy:', e.name);
      $('caja-ahora').hidden = true;
      capa?.clearLayers();
      $('texto-ahora').textContent = 'La API de tráfico no responde ahora. El resto de la página no depende de ella.';
    }
    boton.disabled = false;
  }
  $('recargar-ahora').addEventListener('click', cargar);
  cargar();
}
