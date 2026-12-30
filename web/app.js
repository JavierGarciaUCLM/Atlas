import {calcularTramos, accidentesPorMunicipio} from './calculo.js';
import {iniciarChat} from './chat.js';

const UDALMAP = 'https://api.euskadi.eus/udalmap/indicators/';
const FILAS = 15;
const $ = id => document.getElementById(id);
const num = (v, decimales = 0) => v.toLocaleString('es-ES',
  {minimumFractionDigits: decimales, maximumFractionDigits: decimales, useGrouping: 'always'});
const celda = (texto, clase, etiqueta = 'td') => {
  const c = document.createElement(etiqueta);
  if (clase) c.className = clase;
  c.textContent = texto;
  return c;
};
const SIN_TASA = {sin_imd: 'sin dato de tráfico', lluvia: 'no se calcula con filtro de lluvia',
                  pocos: 'no se calcula con menos de 5 accidentes'};

const CLASES = {alta: 'Por encima', baja: 'Por debajo', no_concluyente: 'No se distingue'};
const ORDEN_CLASE = {alta: 3, no_concluyente: 2, baja: 1};
const DIAS_SEMANA = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo'];
// Cinco pasos de la escala de color en los que el texto mantiene contraste suficiente (tinta en los claros, papel en los oscuros)
const PASOS = [0, .2, .4, .75, 1];
let D, mapa, capa, leyenda, todos = false, municipiosTodos = false, udalmap = null;

// Orden de las tablas: el valor por el que se ordena cada columna. Sin orden elegido, cada tabla sale como llega.
const COLUMNAS = {
  'tabla': [t => `${t.road} ${String(t.km).padStart(4, '0')}`, t => t.municipio || null, t => t.n, t => t.tasa, t => t.clase ? ORDEN_CLASE[t.clase] : null, t => t.imd,
            t => t.hospital ? t.minHospital : null, t => t.hospital ? t.minDonostia : null],
  'tabla-lluvia': [r => r.carretera, r => r.acc_lluvia, r => r.acc_seco, r => r.razon, r => r.ajustada, r => r.emparejada],
  'tabla-corredores': [c => `${c.road} ${String(c.km_ini).padStart(4, '0')}`, c => c.km, c => c.n, c => c.tasa,
                       c => ORDEN_CLASE[c.clase], c => c.imd, c => c.min_max],
  'tabla-udalmap': [m => m.municipio, m => m.accidentes, m => m.valor, m => Number(m.anio)],
};
const orden = {};

function ordenar(id, filas) {
  const o = orden[id];
  if (!o) return filas;
  const valor = COLUMNAS[id][o.col];
  return [...filas].sort((a, b) => {
    const x = valor(a), y = valor(b);
    if (x === null || x === undefined) return (y === null || y === undefined) ? 0 : 1;  // sin dato, siempre al final
    if (y === null || y === undefined) return -1;
    return (typeof x === 'string' ? x.localeCompare(y, 'es', {numeric: true}) : x - y) * o.dir;
  });
}

// Convierte cada cabecera en un botón que ordena por esa columna, alternando ascendente y descendente
function iniciarOrden(repintar) {
  for (const id of Object.keys(COLUMNAS)) {
    [...$(id).tHead.rows[0].cells].forEach((th, col) => {
      const boton = document.createElement('button');
      boton.type = 'button';
      boton.className = 'orden';
      boton.textContent = th.textContent;
      boton.title = 'Ordenar por esta columna';
      th.replaceChildren(boton);
      boton.addEventListener('click', () => {
        const texto = col === 0 || (id === 'tabla' && col === 1);  // las columnas de texto empiezan en ascendente
        const actual = orden[id];
        orden[id] = {col, dir: actual && actual.col === col ? -actual.dir : (texto ? 1 : -1)};
        [...th.parentNode.cells].forEach(c => c.removeAttribute('aria-sort'));
        th.setAttribute('aria-sort', orden[id].dir === 1 ? 'ascending' : 'descending');
        repintar[id]();
      });
    });
  }
}

function filtros() {
  return {
    color: document.querySelector('input[name=vista]:checked').value,
    carretera: $('f-carretera').value, causa: $('f-causa').value, anio: Number($('f-anio').value),
    lluvia: Number($('f-lluvia').value), min: Math.min(50, Math.max(1, Math.round(Number($('f-min').value)) || 1)),
  };
}

// Aplica al mapa y a la tabla los filtros que propone el asistente, ignorando los valores que no existan
function verMapa(f) {
  const elegir = (id, valor) => { if ([...$(id).options].some(o => o.value === String(valor))) $(id).value = String(valor); };
  document.querySelector(`input[name=vista][value=${f.vista === 'tasa' ? 'tasa' : 'accidentes'}]`).checked = true;
  elegir('f-carretera', f.carretera || '');
  elegir('f-causa', D.causas.find(c => c.toLowerCase() === String(f.causa).toLowerCase()) || '');
  elegir('f-anio', f.anio || 0);
  elegir('f-lluvia', f.vista === 'tasa' ? -1 : f.lluvia >= 10 ? 10 : f.lluvia >= 0 ? 1 : -1);
  $('f-min').value = Math.min(50, Math.max(1, Math.round(Number(f.min)) || 5));
  todos = false;
  pintar();
  $('decisiones').scrollIntoView();
  $('resumen').focus();
}

function color(f) {
  const a = [244, 222, 190], b = [112, 36, 10];
  return 'rgb(' + a.map((x, i) => Math.round(x + (b[i] - x) * f)).join(',') + ')';
}

function pintar() {
  const f = filtros();
  const tasa = f.color === 'tasa';
  const r = calcularTramos(D, f);
  const cuerpo = $('tabla').tBodies[0];
  cuerpo.replaceChildren();
  if (mapa) capa.clearLayers();
  if (leyenda) leyenda.remove();
  leyenda = null;
  $('ver-todos').hidden = true;
  if (mapa) $('leyenda').textContent = '';
  $('nota-vista').textContent = tasa
    ? 'Con pocos accidentes el intervalo es amplio. Si los intervalos de dos tramos se solapan, los datos no permiten '
      + 'decir cuál de los dos es más peligroso.'
    : 'El número de accidentes indica dónde se concentran, no qué tramo es más peligroso: para eso hay que tener en '
      + 'cuenta el tráfico (vista «Dónde prevenir»).';

  if (r.error) {
    $('resumen').textContent = 'No se puede calcular la tasa solo para días de lluvia: el tráfico disponible es una '
      + 'media anual. Quita el filtro de lluvia o cambia a «Dónde responder».';
    return;
  }
  if (!r.tramos.length) {
    $('resumen').textContent = `Ningún tramo tiene ${r.min} accidentes o más con estos filtros `
      + `(${num(r.accidentes)} accidentes en total). Prueba a bajar el mínimo.`;
    return;
  }
  const enTramos = r.tramos.reduce((s, t) => s + t.n, 0);
  $('resumen').textContent = `${num(r.tramos.length)} tramos con ${r.min} accidentes o más. Reúnen ${num(enTramos)} de los `
    + `${num(r.accidentes)} accidentes que cumplen los filtros.`
    + (tasa && f.min < r.min ? ` El mínimo se ha subido a ${r.min}: con menos accidentes la tasa no se calcula.` : '');

  if (mapa) pintarMapa(r, tasa);
  pintarTabla(r, tasa);
}

function pintarMapa(r, tasa) {
  // Mapa: el tamaño y el color crecen con el valor; el borde oscuro distingue los círculos claros del fondo
  const max = r.tramos[0].v, min = r.tramos[r.tramos.length - 1].v;
  const escala = v => max === min ? 1 : Math.log(v / min) / Math.log(max / min);
  for (const t of [...r.tramos].reverse()) {
    const p = document.createElement('div');
    const linea = (texto, fuerte) => {
      const e = document.createElement(fuerte ? 'strong' : 'span');
      e.textContent = texto;
      p.append(e, document.createElement('br'));
    };
    linea(`${t.road} km ${t.km}` + (t.municipio ? ` · ${t.municipio}` : ''), true);
    linea(`${num(t.n)} accidentes (${t.causas.map(([c, n]) => `${c}: ${n}`).join(', ')})`);
    linea('Tasa: ' + (t.tasa === null ? SIN_TASA[t.sinTasa]
      : `${num(t.tasa, 2)} por millón de vehículos-km (IC95 ${num(t.ic[0], 2)}-${num(t.ic[1], 2)})`));
    if (t.clase) linea(`Frente a vías con tráfico parecido: ${CLASES[t.clase].toLowerCase()}`);
    if (t.imd !== null) linea(`Tráfico: ${num(t.imd)} vehículos al día`);
    if (t.hospital) linea(`Hospital más cercano: ${num(t.minHospital, 1)} min (${t.hospital})`);
    L.circleMarker([t.lat, t.lon], {
      radius: 6 + 18 * Math.sqrt(t.v / max), color: '#131211', weight: 1, fillColor: color(escala(t.v)), fillOpacity: .85,
    }).bindPopup(p).addTo(capa);
  }
  mapa.fitBounds(capa.getBounds(), {padding: [24, 24], maxZoom: 13});
  const unidad = tasa ? 'Accidentes por millón de vehículos-km' : 'Accidentes por tramo';
  leyenda = L.control({position: 'bottomright'});
  leyenda.onAdd = () => {
    const d = L.DomUtil.create('div', 'leyenda');
    d.setAttribute('aria-hidden', 'true');
    d.innerHTML = '<b></b><i></i><div><span></span><span></span></div>';
    d.querySelector('i').style.background = `linear-gradient(to right,${color(0)},${color(1)})`;
    d.querySelector('b').textContent = unidad;
    const [a, b] = d.querySelectorAll('span');
    a.textContent = num(min, tasa ? 2 : 0);
    b.textContent = num(max, tasa ? 2 : 0);
    return d;
  };
  leyenda.addTo(mapa);
  $('leyenda').textContent = `En el mapa, cuanto más grande y más oscuro es el círculo, mayor es el valor (${unidad.toLowerCase()}). `
    + 'Pulsa un círculo para ver el detalle. La tabla recoge los mismos tramos, de mayor a menor.';
}

function pintarTabla(r, tasa) {
  const cuerpo = $('tabla').tBodies[0];
  const tramos = ordenar('tabla', r.tramos);
  for (const t of todos ? tramos : tramos.slice(0, FILAS)) {
    const tr = document.createElement('tr');
    const tramo = celda(`${t.road} km ${t.km}`, '', 'th');
    tramo.scope = 'row';
    const hospital = celda(t.hospital ? num(t.minHospital, 1) : 'sin dato', 'num' + (tasa ? '' : ' destacada'));
    if (t.hospital) hospital.append(celda(t.hospital, '', 'small'));
    tr.append(
      tramo, celda(t.municipio || 'sin dato'), celda(num(t.n), 'num' + (tasa ? '' : ' destacada')),
      celda(t.tasa === null ? SIN_TASA[t.sinTasa] : `${num(t.tasa, 2)} (${num(t.ic[0], 2)}-${num(t.ic[1], 2)})`,
        'num' + (tasa ? ' destacada' : '')),
      celda(t.clase ? CLASES[t.clase] : '—', t.clase === 'alta' ? 'clase-alta' : ''),
      celda(t.imd === null ? 'sin dato' : num(t.imd), 'num'), hospital,
      celda(t.hospital ? num(t.minDonostia, 1) : 'sin dato', 'num'));
    cuerpo.append(tr);
  }
  if (r.tramos.length > FILAS) {
    $('ver-todos').hidden = false;
    $('ver-todos').textContent = todos ? `Ver solo los ${FILAS} primeros` : `Ver los ${num(r.tramos.length)} tramos`;
  }
}

function pintarLluvia() {
  const cuerpo = $('tabla-lluvia').tBodies[0];
  cuerpo.replaceChildren();
  for (const r of ordenar('tabla-lluvia', D.lluvia)) {
    const tr = document.createElement('tr');
    const ambito = celda(r.carretera || 'Todas las carreteras', '', 'th');
    ambito.scope = 'row';
    tr.append(ambito, celda(`${num(r.acc_lluvia)} en ${num(r.dias_lluvia)} días-estación`, 'num'),
      celda(`${num(r.acc_seco)} en ${num(r.dias_seco)} días-estación`, 'num'),
      celda(`${num(r.razon, 2)} (${num(r.ic_inf, 2)}-${num(r.ic_sup, 2)})`, 'num destacada'),
      celda(r.ajustada === null ? 'no calculable' : num(r.ajustada, 2), 'num'),
      celda(r.emparejada === null ? 'no calculable' : num(r.emparejada, 2), 'num'));
    cuerpo.append(tr);
  }
}

function barra(valor, max) {
  const td = document.createElement('td');
  td.className = 'barra';
  td.setAttribute('aria-hidden', 'true');
  const b = document.createElement('span');
  b.style.width = `${Math.round(100 * valor / max)}%`;
  td.append(b);
  return td;
}

const veces = f => f.ic_inf === null ? '1 (referencia)' : `${num(f.razon, 2)} (${num(f.ic_inf, 2)}-${num(f.ic_sup, 2)})`;

function pintarLluviaDetalle() {
  const todas = D.lluvia_bandas.todas, n1 = D.lluvia_bandas['N-1'];
  const max = Math.max(...todas.map(f => f.razon));
  $('tabla-bandas').tBodies[0].replaceChildren(...todas.map((f, i) => {
    const tr = document.createElement('tr');
    const th = celda(f.banda, '', 'th');
    th.scope = 'row';
    tr.append(th, celda(num(f.dias), 'num'), celda(num(f.acc), 'num'), celda(veces(f), 'num destacada'), barra(f.razon, max),
      celda(n1[i] && n1[i].banda === f.banda ? veces(n1[i]) : 'sin dato', 'num'));
    return tr;
  }));
  const maxCausa = Math.max(...D.lluvia_causas.map(f => f.razon));
  $('tabla-causas').tBodies[0].replaceChildren(...D.lluvia_causas.map(f => {
    const tr = document.createElement('tr');
    const th = celda(f.causa, '', 'th');
    th.scope = 'row';
    tr.append(th, celda(num(f.accidentes), 'num'), celda(veces(f), 'num destacada'), barra(f.razon, maxCausa));
    return tr;
  }));
}

function pintarHoras() {
  const max = Math.max(...D.horas.flat());
  const fila = $('tabla-horas').tHead.rows[0];
  for (let h = 0; h < 24; h++) {
    const th = celda(String(h), 'num', 'th');
    th.scope = 'col';
    fila.append(th);
  }
  const total = celda('Total', 'num', 'th');
  total.scope = 'col';
  fila.append(total);
  $('tabla-horas').tBodies[0].replaceChildren(...D.horas.map((horas, d) => {
    const tr = document.createElement('tr');
    const th = celda(DIAS_SEMANA[d], '', 'th');
    th.scope = 'row';
    tr.append(th, ...horas.map(v => {
      const paso = Math.min(4, Math.floor(5 * v / max));
      const td = celda(String(v), 'num calor');
      td.style.background = color(PASOS[paso]);
      td.style.color = paso > 2 ? '#fbf8f1' : '#131211';
      return td;
    }), celda(num(horas.reduce((s, v) => s + v, 0)), 'num destacada'));
    return tr;
  }));
  const [d, h] = D.horas.flatMap((horas, d) => horas.map((v, h) => [v, d, h])).sort((a, b) => b[0] - a[0])[0].slice(1);
  const laborables = D.horas.slice(0, 5).flat().reduce((s, v) => s + v, 0) / 5;
  const finde = D.horas.slice(5).flat().reduce((s, v) => s + v, 0) / 2;
  $('resumen-horas').textContent = `La casilla con más accidentes es ${DIAS_SEMANA[d].toLowerCase()} a las ${h} h (${max}). `
    + `En los dos años, cada día de lunes a viernes suma de media ${num(laborables)} accidentes; sábado y domingo, ${num(finde)}.`;
}

function pintarCorredores() {
  $('tabla-corredores').tBodies[0].replaceChildren(...ordenar('tabla-corredores', D.corredores).map(c => {
    const tr = document.createElement('tr');
    const th = celda(`${c.road} km ${c.km_ini}-${c.km_fin}`, '', 'th');
    th.scope = 'row';
    tr.append(th, celda(num(c.km), 'num'), celda(num(c.n), 'num'),
      celda(`${num(c.tasa, 2)} (${num(c.ic[0], 2)}-${num(c.ic[1], 2)})`, 'num destacada'),
      celda(CLASES[c.clase], c.clase === 'alta' ? 'clase-alta' : ''), celda(num(c.imd), 'num'),
      celda(c.min_min === c.min_max ? num(c.min_max, 1) : `${num(c.min_min, 1)}-${num(c.min_max, 1)}`, 'num'));
    return tr;
  }));
}

async function cargarUdalmap() {
  const id = $('indicador').value, nombre = $('indicador').selectedOptions[0].textContent;
  const estado = $('estado-udalmap');
  estado.className = 'resumen';
  estado.textContent = 'Consultando Udalmap…';
  udalmap = null;
  pintarUdalmap();
  try {
    const control = new AbortController();
    const reloj = setTimeout(() => control.abort(), 15000);
    const resp = await fetch(UDALMAP + id, {signal: control.signal});
    clearTimeout(reloj);
    if (!resp.ok) throw new Error(resp.status);
    const datos = await resp.json();
    if (id !== $('indicador').value) return;  // se ha elegido otro indicador mientras tanto
    const accidentes = accidentesPorMunicipio(D);
    const texto = document.createElement('textarea');  // los nombres llegan con entidades HTML
    udalmap = (datos.municipalities || []).filter(m => m.id.startsWith('20') && m.years && m.years[0]).map(m => {
      const anios = m.years[0], ultimo = Object.keys(anios).sort().pop();
      texto.innerHTML = m.name;
      return {municipio: texto.value, accidentes: accidentes[m.id] || 0, valor: anios[ultimo], anio: ultimo};
    }).sort((a, b) => b.accidentes - a.accidentes || a.municipio.localeCompare(b.municipio, 'es'));
    if (!udalmap.length) throw new Error('sin datos');
    ($('col-indicador').querySelector('button') || $('col-indicador')).textContent = nombre;
    estado.textContent = `${udalmap.length} municipios. Consultado en Udalmap a las `
      + new Date().toLocaleTimeString('es-ES', {hour: '2-digit', minute: '2-digit'}) + '.';
  } catch (e) {
    udalmap = null;
    estado.className = 'resumen error';
    estado.textContent = 'Udalmap no responde en este momento. El resto de la página no depende de esta consulta: '
      + 'vuelve a intentarlo eligiendo de nuevo el indicador.';
  }
  pintarUdalmap();
}

function pintarUdalmap() {
  const cuerpo = $('tabla-udalmap').tBodies[0];
  cuerpo.replaceChildren();
  $('ver-municipios').hidden = true;
  if (!udalmap) return;
  const municipios = ordenar('tabla-udalmap', udalmap);
  for (const m of municipiosTodos ? municipios : municipios.slice(0, FILAS)) {
    const tr = document.createElement('tr');
    const nombre = celda(m.municipio, '', 'th');
    nombre.scope = 'row';
    const decimales = Number.isInteger(m.valor) ? 0 : 2;
    tr.append(nombre, celda(num(m.accidentes), 'num'), celda(num(m.valor, decimales), 'num'), celda(m.anio, 'num'));
    cuerpo.append(tr);
  }
  $('ver-municipios').hidden = false;
  $('ver-municipios').textContent = municipiosTodos ? `Ver solo los ${FILAS} primeros` : `Ver los ${udalmap.length} municipios`;
}

function iniciarMapa() {
  // En pantallas táctiles el mapa no se arrastra con un dedo, para poder deslizar la página por encima
  const tactil = window.matchMedia('(pointer: coarse)').matches;
  mapa = L.map('mapa', {scrollWheelZoom: false, zoomControl: false, dragging: !tactil});
  if (tactil) $('ayuda-mapa').textContent = 'Para mover o ampliar el mapa, usa dos dedos. Todo lo que muestra está también en la tabla.';
  L.control.zoom({zoomInTitle: 'Acercar', zoomOutTitle: 'Alejar'}).addTo(mapa);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 17, attribution: '&copy; colaboradores de <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
  }).addTo(mapa);
  capa = L.featureGroup().addTo(mapa);
  mapa.on('focus', () => mapa.scrollWheelZoom.enable());
  mapa.on('blur', () => mapa.scrollWheelZoom.disable());
}

async function iniciar() {
  D = await (await fetch('datos.json')).json();
  for (const c of D.carreteras) $('f-carretera').add(new Option(c, c));
  for (const c of D.causas) $('f-causa').add(new Option(c, c));

  const m = D.meta, total = D.lluvia.find(r => !r.carretera);
  const cifras = [
    [num(m.accidentes), 'accidentes registrados de 2023 a 2026'],
    [num(calcularTramos(D, {min: 5, carretera: '', causa: '', anio: 0, lluvia: -1, color: 'accidentes'}).tramos.length),
      'tramos de 1 km con 5 accidentes o más'],
    [num(total.razon, 2), 'veces más accidentes por día cuando llueve'],
  ];
  for (const [valor, texto] of cifras) {
    const li = document.createElement('li');
    li.append(celda(valor, '', 'b'), celda(texto, '', 'span'));
    $('cifras').append(li);
  }
  const dia = f => new Date(f + 'T12:00:00').toLocaleDateString('es-ES', {day: 'numeric', month: 'long', year: 'numeric'});
  $('limite-huecos').textContent = 'La fuente no registró ninguna incidencia en todo Euskadi '
    + m.huecos.map(([a, b]) => `del ${dia(a)} al ${dia(b)}`).join(' ni ')
    + '. No son días sin accidentes sino días sin registro, y no se cuentan al calcular las tasas ni al comparar días con y sin lluvia.';
  $('limite-fin').textContent = 'El registro tiene dos partes: ' + m.periodos.map(([a, b]) => `del ${dia(a)} al ${dia(b)}`).join(' y ')
    + `. Entre una y otra la fuente no tiene incidencias de ningún tipo. Quitando los huecos son ${num(m.dias[0])} días observados. `
    + 'Accidentes registrados por año: ' + Object.entries(m.por_anio).map(([a, n]) => `${a}, ${num(n)}`).join('; ')
    + '. Los años no son comparables entre sí: no cubren los mismos meses.';
  for (const a of Object.keys(m.por_anio)) $('f-anio').add(new Option(a, a));
  $('limite-imd').textContent = `Hay dato de tráfico para ${num(m.tramos_con_imd)} de los ${num(m.tramos)} tramos con `
    + 'accidentes; en el resto no se puede calcular la tasa.';

  if (new URLSearchParams(location.search).get('vista') === 'prevenir')
    document.querySelector('input[name=vista][value=tasa]').checked = true;

  if (window.L) iniciarMapa();
  else {
    $('mapa').hidden = true;
    $('leyenda').textContent = 'El mapa no se ha podido cargar. La tabla recoge los mismos tramos.';
  }

  document.querySelectorAll('input[name=vista], #filtros select, #f-min')
    .forEach(e => e.addEventListener('change', () => { todos = false; pintar(); }));
  $('filtros').addEventListener('submit', e => e.preventDefault());
  $('ver-todos').addEventListener('click', () => { todos = !todos; pintar(); });
  $('ver-municipios').addEventListener('click', () => { municipiosTodos = !municipiosTodos; pintarUdalmap(); });
  $('indicador').addEventListener('change', cargarUdalmap);

  pintar();
  iniciarOrden({'tabla': pintar, 'tabla-lluvia': pintarLluvia, 'tabla-corredores': pintarCorredores, 'tabla-udalmap': pintarUdalmap});
  pintarLluvia();
  pintarLluviaDetalle();
  pintarHoras();
  pintarCorredores();
  cargarUdalmap();
  iniciarChat(verMapa);
}

iniciar().catch(e => {
  console.error(e);
  $('resumen').className = 'resumen error';
  $('resumen').textContent = 'No se han podido cargar los datos. Recarga la página.';
});
