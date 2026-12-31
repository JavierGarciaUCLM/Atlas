import {calcularTramos, accidentesPorMunicipio} from './calculo.js';
import {iniciarChat} from './chat.js';
import {iniciarAhora} from './ahora.js';
import {nuevoMapa} from './mapa.js';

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
  'tabla-cambio': [f => f.road, f => f.antes, f => f.ahora, f => f.razon, f => f.sentido === 'igual' ? 0 : f.razon],
  'tabla-mayores': [m => m.nombre, m => m.min, m => m.mayores_75, m => m.mujeres_75, m => m.accidentes],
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
function aplicar(f) {
  const elegir = (id, valor) => { if ([...$(id).options].some(o => o.value === String(valor))) $(id).value = String(valor); };
  document.querySelector(`input[name=vista][value=${f.vista === 'tasa' ? 'tasa' : 'accidentes'}]`).checked = true;
  elegir('f-carretera', f.carretera || '');
  elegir('f-causa', D.causas.find(c => c.toLowerCase() === String(f.causa).toLowerCase()) || '');
  elegir('f-anio', f.anio || 0);
  elegir('f-lluvia', f.vista === 'tasa' ? -1 : f.lluvia >= 10 ? 10 : f.lluvia >= 0 ? 1 : -1);
  $('f-min').value = Math.min(50, Math.max(1, Math.round(Number(f.min)) || 5));
}

function verMapa(f) {
  aplicar(f);
  todos = false;
  pintar();
  history.replaceState(null, '', enlace());
  $('decisiones').scrollIntoView();
  $('resumen').focus();
}

// La vista actual como dirección, para compartirla. Solo lleva lo que no es el valor por defecto.
function enlace() {
  const f = filtros(), p = new URLSearchParams();
  if (f.color === 'tasa') p.set('vista', 'prevenir');
  for (const k of ['carretera', 'causa']) if (f[k]) p.set(k, f[k]);
  if (f.anio) p.set('anio', f.anio);
  if (f.lluvia >= 0) p.set('lluvia', f.lluvia);
  if (f.min !== 5) p.set('min', f.min);
  return `/${p.size ? '?' + p : ''}#t-decisiones`;
}

async function copiarEnlace() {
  const url = location.origin + enlace();
  try {
    await navigator.clipboard.writeText(url);
    $('enlace-copiado').textContent = 'Enlace copiado: abre el mapa y la tabla con estos mismos filtros.';
  } catch {
    $('enlace-copiado').textContent = `No se ha podido copiar. El enlace es ${url}`;
  }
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
  $('enlace-copiado').textContent = '';
  $('ver-ficha').href = f.carretera ? `/carretera/${f.carretera}` : '/carreteras';
  $('ver-ficha').textContent = f.carretera ? `Ver la página de la ${f.carretera}` : 'Ver todas las carreteras';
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
  $('resumen').textContent = `${num(r.tramos.length)} ${r.tramos.length === 1 ? 'tramo' : 'tramos'} con ${r.min} accidentes o más. ${r.tramos.length === 1 ? 'Reúne' : 'Reúnen'} ${num(enTramos)} de los `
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
      radius: (window.innerWidth < 640 ? .6 : 1) * (6 + 18 * Math.sqrt(t.v / max)), color: '#131211', weight: 1, fillColor: color(escala(t.v)), fillOpacity: .85,
    }).bindPopup(p).addTo(capa);
  }
  mapa.fitBounds(capa.getBounds(), {padding: [14, 14], maxZoom: 13});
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
    + `En todo el periodo, cada día de lunes a viernes suma de media ${num(laborables)} accidentes; sábado y domingo, ${num(finde)}.`;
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

function fila(cabecera, ...celdas) {
  const tr = document.createElement('tr');
  const th = celda(cabecera, '', 'th');
  th.scope = 'row';
  tr.append(th, ...celdas);
  return tr;
}

const vecesIC = f => f.ic === null ? '1 (referencia)' : `${num(f.razon, 2)} (${num(f.ic[0], 2)}-${num(f.ic[1], 2)})`;
const fechaLarga = f => new Date(f + 'T12:00:00').toLocaleDateString('es-ES', {day: 'numeric', month: 'long', year: 'numeric'});

function pintarCruces() {
  const c = D.cruces, t = c.trafico;
  const medido = `Unas ${num(t.estaciones)} estaciones de la Diputación Foral de Gipuzkoa miden el tráfico cada 30 minutos en `
    + `unos ${num(Math.round(t.km))} km de ${num(t.carreteras)} carreteras. Del ${fechaLarga(t.desde)} al ${fechaLarga(t.hasta)}, `
    + `${num(t.accidentes_medidos)} de los ${num(t.accidentes_periodo)} accidentes registrados caen en un tramo que se estaba midiendo.`;
  const etiqueta = document.createElement('strong');
  etiqueta.textContent = 'Tráfico medido:';
  $('fuente-trafico-medido').replaceChildren(etiqueta, ' vehículos, pesados y velocidad cada 30 minutos. ' + medido
    + ' Fuente: datos de tráfico semanales de Gipuzkoa Irekia.');

  const maxCalzada = Math.max(...c.calzada.filas.map(f => f.razon));
  $('tabla-calzada').tBodies[0].replaceChildren(...c.calzada.filas.map(f => fila(f.estado, celda(num(f.acc), 'num'),
    celda(num(f.horas), 'num'), celda(vecesIC(f), 'num destacada'), barra(f.razon, maxCalzada))));

  const l = c.lluvia_trafico;
  $('texto-lluvia-trafico').textContent = `En los tramos con tráfico medido se puede contar cuántos vehículos pasaron cada día. `
    + `Los días de lluvia pasa un ${num(Math.round((1 - l.trafico_lluvia_sobre_seco) * 100))} % menos de tráfico que un día seco, y aun así `
    + `hay ${num(l.razon_vkm, 2)} veces más accidentes por vehículo-km (IC95 ${num(l.ic[0], 2)}-${num(l.ic[1], 2)}): `
    + `${num(l.acc_lluvia)} accidentes en ${num(l.vkm_lluvia_millones)} millones de vehículos-km con lluvia frente a ${num(l.acc_seco)} en `
    + `${num(l.vkm_seco_millones)} millones sin ella. Sigue siendo una asociación, no una causa. ${medido}`;

  const r = c.riesgo_hora, franjas = r.franjas.filter(f => f.franja !== 'Todo el día');
  const maxTasa = Math.max(...franjas.map(f => f.tasa));
  $('texto-franjas').textContent = 'La tabla anterior cuenta accidentes; esta los divide entre los vehículos que pasaban a esa hora. '
    + `Solo es posible en los tramos con tráfico medido (${num(r.accidentes)} accidentes).`;
  $('tabla-franjas').tBodies[0].replaceChildren(...franjas.map(f => fila(f.franja, celda(f.dia), celda(num(f.acc), 'num'),
    celda(`${num(f.tasa, 2)} (${num(f.ic[0], 2)}-${num(f.ic[1], 2)})`, 'num destacada'), barra(f.tasa, maxTasa),
    celda(`${num(f.pct_trafico, 1)} %`, 'num'), celda(`${num(f.pct_pesados, 1)} %`, 'num'))));

  const d = c.retraso;
  $('texto-retraso').textContent = `En las tres horas siguientes a un accidente, la velocidad del tramo baja más de 15 km/h respecto a lo `
    + `habitual en el ${num(d.pct_caida_15, 1)} % de los casos; en las mismas horas de otras semanas eso ocurre en el `
    + `${num(d.pct_caida_15_control, 1)} %. La mayoría de los accidentes registrados no se nota en la estación de medida. `
    + `De media se pierden unas ${num(d.veh_hora_por_accidente, 1)} horas de vehículo por accidente (${num(d.acc)} accidentes analizados).`;
  $('tabla-retraso').tBodies[0].replaceChildren(...d.carreteras.map(x => fila(x.road, celda(num(x.acc), 'num'),
    celda(`${num(x.pct_caida_15, 1)} %`, 'num'), celda(num(x.veh_hora_por_accidente, 1), 'num destacada'))));

  const p = c.peligros, maxD = Math.max(...p.desprendimientos.map(f => f.razon));
  $('texto-desprendimientos').textContent = `La misma fuente registra ${num(p.recuento.Desprendimiento)} desprendimientos sobre la `
    + 'calzada en el periodo. Se comparan los desprendimientos por día según la lluvia recogida ese día en la estación más cercana.';
  $('tabla-desprendimientos').tBodies[0].replaceChildren(...p.desprendimientos.map((f, i) => fila(f.banda, celda(num(f.casos), 'num'),
    celda(num(f.dias), 'num'), celda(vecesIC(f), 'num destacada'), barra(f.razon, maxD), celda(vecesIC(p.averias[i]), 'num'))));
  $('tabla-tramos-desprendimientos').tBodies[0].replaceChildren(...p.tramos.slice(0, 10).map(x =>
    fila(`${x.road} km ${x.km}`, celda(x.municipio || 'sin dato'), celda(num(x.n), 'num destacada'))));
}


const tasaIC = x => `${num(x.tasa, 2)} (${num(x.ic[0], 2)}-${num(x.ic[1], 2)})`;

function pintarVictimas() {
  const v = D.victimas, p = D.cruces.perfil;
  const total = c => v.por_anio.reduce((s, a) => s + a[c], 0);
  $('texto-victimas').textContent = `El registro de incidencias no dice si hubo heridos. El anuario oficial de la Dirección de Tráfico `
    + `del Gobierno Vasco sí: de ${v.anios[0]} a ${v.anios[1]} recoge ${num(total('accidentes_victimas'))} accidentes con víctimas en las `
    + `carreteras de Gipuzkoa, con ${num(total('fallecidas'))} personas fallecidas, ${num(total('heridas_graves'))} heridas graves y `
    + `${num(total('heridas_leves'))} leves. Incluye la AP-8, la GI-20, la A-15 y la GI-636, que el registro no cubre. `
    + `Es otra fuente y otro periodo: años completos y sin fecha ni hora.`;
  const graves = v.km.filter(k => k.fallecidas + k.graves > 0);
  const conPunto = graves.filter(k => k.lat !== null);
  const m = nuevoMapa('mapa-victimas'), grupo = L.featureGroup().addTo(m);
  const max = Math.max(...conPunto.map(k => k.fallecidas + k.graves));
  const escala = window.innerWidth < 640 ? .6 : 1;   // círculos más pequeños en pantallas estrechas
  for (const k of conPunto) {
    const n = k.fallecidas + k.graves;
    const caja = document.createElement('div'), titulo = document.createElement('strong');
    titulo.textContent = `${k.road} km ${k.km}`;
    caja.append(titulo, document.createElement('br'), `${num(k.fallecidas)} fallecidas, ${num(k.graves)} heridas graves, ${num(k.leves)} leves`,
      document.createElement('br'), `${num(k.victimas)} accidentes con víctimas`,
      document.createElement('br'), k.min === null ? 'Sin dato de minutos al hospital' : `${num(k.min)} min al hospital`);
    L.circleMarker([k.lat, k.lon], {radius: escala * (4 + 2.5 * Math.sqrt(n)), color: '#131211', weight: 1, fillColor: color(n / max), fillOpacity: .85})
      .bindPopup(caja).addTo(grupo);
  }
  m.fitBounds(grupo.getBounds(), {padding: [14, 14]});
  $('leyenda-victimas').textContent = `${num(conPunto.length)} kilómetros con alguna persona fallecida o herida grave. Cuanto mayor y más oscuro `
    + `el círculo, más personas. Otros ${num(graves.length - conPunto.length)} kilómetros no tienen punto kilométrico oficial (ramales de enlace `
    + `y carreteras menores) y solo aparecen en la tabla.`;
  const filaKm = k => fila(`${k.road} km ${k.km}`, celda(num(k.victimas), 'num'),
    celda(num(k.fallecidas), 'num destacada'), celda(num(k.graves), 'num destacada'), celda(num(k.leves), 'num'),
    celda(k.registrados === null ? 'no la cubre' : num(k.registrados), 'num'), celda(k.min === null ? 'sin dato' : num(k.min), 'num'));
  let todosKm = false;
  const pintarKm = () => {
    $('tabla-victimas-km').tBodies[0].replaceChildren(...(todosKm ? graves : graves.slice(0, FILAS)).map(filaKm));
    $('ver-victimas').textContent = todosKm ? `Ver solo los ${FILAS} primeros` : `Ver los ${num(graves.length)} kilómetros`;
  };
  $('ver-victimas').hidden = false;
  $('ver-victimas').addEventListener('click', () => { todosKm = !todosKm; pintarKm(); });
  pintarKm();

  const [doble, unica] = p.gravedad;
  $('texto-gravedad').textContent = `Al dividir las víctimas entre el tráfico que pasa, la diferencia entre tipos de vía es grande: `
    + `${num(unica.graves.tasa, 2)} personas fallecidas o heridas graves por cada 100 millones de vehículos-km en calzada única, frente a `
    + `${num(doble.graves.tasa, 2)} en autopistas y autovías. Cálculo sobre los ${num(p.km)} km con dato de tráfico (IMD 2024). `
    + `Además, cada accidente con víctimas es más grave: ${num(100 * unica.graves.casos / unica.con_victimas.casos, 1)} personas fallecidas o `
    + `heridas graves por cada 100 accidentes con víctimas en calzada única, frente a ${num(100 * doble.graves.casos / doble.con_victimas.casos, 1)}.`;
  const maxG = Math.max(...p.gravedad.map(g => g.graves.tasa));
  $('tabla-gravedad').tBodies[0].replaceChildren(...p.gravedad.map(g => fila(g.calzada, celda(num(g.km), 'num'),
    celda(tasaIC(g.con_victimas), 'num'), celda(tasaIC(g.graves), 'num destacada'), barra(g.graves.tasa, maxG))));
  const maxC = Math.max(...p.carreteras.map(c => c.tasa));
  const tipoVia = c => c.doble === c.km ? 'Doble calzada' : c.doble === 0 ? 'Calzada única' : `Calzada única (${num(c.doble)} de ${num(c.km)} km, doble)`;
  $('tabla-gravedad-carreteras').tBodies[0].replaceChildren(...p.carreteras.map(c => fila(c.road, celda(tipoVia(c)), celda(num(c.con_victimas), 'num'),
    celda(num(c.graves), 'num'), celda(tasaIC(c), 'num destacada'), barra(c.tasa, maxC))));

  $('texto-rasgos').textContent = `Cada kilómetro tiene una ficha: si pasa por un túnel, si tiene rotonda o enlace, cuántas curvas, `
    + `cuánta pendiente y si hay un radar fijo. La tabla compara la tasa de accidentes del registro dentro de cada tipo de vía, porque `
    + `autovías y carreteras de calzada única no son comparables entre sí.`;
  const rasgos = [...p.rasgos.doble.map(r => ({...r, via: 'Doble calzada'})), ...p.rasgos.unica.map(r => ({...r, via: 'Calzada única'}))];
  const maxR = Math.max(...rasgos.map(r => r.tasa));
  $('tabla-rasgos').tBodies[0].replaceChildren(...rasgos.map(r => fila(r.grupo, celda(r.via), celda(num(r.km), 'num'), celda(num(r.casos), 'num'),
    celda(tasaIC(r), 'num destacada'), barra(r.tasa, maxR))));

  const d = D.cruces.denso, estados = [...d.todas.map(e => ({...e, donde: 'Todas las estaciones'})), ...d['N-1'].map(e => ({...e, donde: 'Solo N-1'}))];
  const maxD = Math.max(...estados.map(e => e.tasa));
  $('texto-denso').textContent = 'Se mira cómo iba el tráfico en la media hora anterior a cada accidente, para no contar el atasco que '
    + 'provoca el propio accidente. La velocidad se compara con la habitual de cada estación cuando no hay tráfico.';
  $('tabla-denso').tBodies[0].replaceChildren(...estados.map(e => fila(e.estado, celda(e.donde), celda(num(e.acc), 'num'),
    celda(tasaIC(e), 'num destacada'), barra(e.tasa, maxD))));

  const n = D.cruces.nieve, a = n.frente_al_resto, b = n.frente_a_lluvia;
  $('texto-nieve').textContent = `De noviembre a marzo hubo ${num(n.dias)} días con nieve, hielo, cadenas o cierre en algún puerto de `
    + `Gipuzkoa. Esos días se registran ${num(a.razon, 2)} veces más accidentes que el resto de días de esos meses `
    + `(IC95 ${num(a.ic[0], 2)}-${num(a.ic[1], 2)}), pero frente a los días de lluvia de 5 mm o más la razón es ${num(b.razon, 2)} `
    + `(IC95 ${num(b.ic[0], 2)}-${num(b.ic[1], 2)}): no se distingue de un día de lluvia.`;

  const e = D.cruces.encadenados;
  $('texto-encadenados').textContent = `Un accidente también trae otros: ${num(e.encadenados)} accidentes ocurrieron entre 10 minutos y `
    + `2 horas después de otro en la misma carretera, a entre 1 y 3 km. Desplazando el primero una o dos semanas salen ${num(e.control_medio, 1)} `
    + `de media. El registro no dice si uno provocó el otro.`;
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
  mapa = L.map('mapa', {scrollWheelZoom: false, zoomControl: false, dragging: !tactil, zoomSnap: .25});
  if (tactil) $('ayuda-mapa').textContent = 'Para mover o ampliar el mapa, usa dos dedos. Todo lo que muestra está también en la tabla.';
  L.control.zoom({zoomInTitle: 'Acercar', zoomOutTitle: 'Alejar'}).addTo(mapa);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 17, attribution: '&copy; colaboradores de <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
  }).addTo(mapa);
  capa = L.featureGroup().addTo(mapa);
  mapa.on('focus', () => mapa.scrollWheelZoom.enable());
  mapa.on('blur', () => mapa.scrollWheelZoom.disable());
}

const CAMBIOS = {menos: 'Menos que antes', mas: 'Más que antes', igual: 'No se distingue'};
const veces2 = c => `${num(c.razon, 2)} (${num(c.ic[0], 2)}-${num(c.ic[1], 2)})`;
let mayoresTodos = false;

// Celda de cabecera de fila con un enlace a otra página de ATLAS
function celdaEnlace(texto, destino) {
  const th = celda('', '', 'th'), a = document.createElement('a');
  th.scope = 'row';
  a.href = destino;
  a.textContent = texto;
  th.append(a);
  return th;
}

function filasCambio(filas, nombre) {
  return filas.map(c => {
    const tr = document.createElement('tr');
    tr.append(celdaEnlace(nombre(c), `/carretera/${c.road}`), celda(num(c.antes), 'num'), celda(num(c.ahora), 'num'),
      celda(veces2(c), 'num destacada'), celda(CAMBIOS[c.sentido], c.sentido === 'igual' ? '' : 'clase-alta'));
    return tr;
  });
}

function pintarCambio() {
  const e = D.evolucion, anios = `${D.meta.periodos[0][0].slice(0, 4)}-${D.meta.periodos[0][1].slice(0, 4)}`;
  const desde = new Date(e.desde[1] + 'T12:00:00').toLocaleDateString('es-ES', {day: 'numeric', month: 'long', year: 'numeric'});
  $('texto-cambio').textContent = `En el conjunto de carreteras ${{menos: 'se registran menos accidentes que antes', mas: 'se registran más accidentes que antes',
    igual: 'no se distingue un cambio'}[e.total.sentido]}: desde el ${desde} hay ${num(e.total.razon, 2)} veces los accidentes por día de ${anios}, comparando los mismos meses `
    + `(IC95 ${num(e.total.ic[0], 2)}-${num(e.total.ic[1], 2)}).`;
  $('tabla-cambio').tBodies[0].replaceChildren(...filasCambio(ordenar('tabla-cambio', e.carreteras), c => c.road));
  $('tabla-cambio-km').tBodies[0].replaceChildren(...filasCambio(e.tramos, c => `${c.road} km ${c.km}`));
  const n = e.carreteras.length + e.tramos.length;
  $('nota-cambio').textContent = `Se comparan las carreteras y los kilómetros con ${e.minimo} accidentes o más: ${num(n)} en total. Con tantas comparaciones, `
    + `alrededor de ${Math.max(1, Math.round(n * .05))} saldrían distintas por puro azar. No dice por qué cambia: puede influir el tiempo, el tráfico, una obra o cómo se registran los accidentes.`;
}

function pintarPersonas() {
  const p = D.personas, de = (g, n) => p[g].find(x => x.grupo === n);
  const pct = x => `${num(x.pct_implicadas, 1)} % de las personas implicadas y el ${num(x.pct_graves, 1)} % de las fallecidas o heridas graves`;
  const h = de('sexo', 'Hombres'), m = de('sexo', 'Mujeres');
  $('texto-personas').textContent = `De ${p.anios[0]} a ${p.anios[1]}, quienes iban en vehículos de dos ruedas fueron el ${pct(de('vehiculo', 'Vehículos dos ruedas'))}. `
    + `Las personas de más de 64 años fueron el ${pct(de('edad', 'Más de 64 años'))}. Las mujeres fueron el ${pct(m)}; `
    + (h.ic[0] <= m.ic[1] && m.ic[0] <= h.ic[1] ? 'una vez implicadas, no se distingue diferencia de gravedad con los hombres.'
      : 'una vez implicadas, la gravedad es distinta a la de los hombres.');
  const max = Math.max(...['persona', 'vehiculo', 'edad', 'sexo'].flatMap(g => p[g].map(x => x.por_100)));
  $('tabla-personas').tBodies[0].replaceChildren(...['persona', 'vehiculo', 'edad', 'sexo'].flatMap(g => p[g].map((x, i) => {
    const tr = document.createElement('tr'), th = celda(NOMBRES_GRUPO[x.grupo] || x.grupo, '', 'th');
    th.scope = 'row';
    if (!i) tr.className = 'grupo';
    tr.append(th, celda(num(x.implicadas), 'num'), celda(num(x.fallecidas), 'num'), celda(num(x.graves), 'num'),
      celda(`${num(x.por_100, 1)} (${num(x.ic[0], 1)}-${num(x.ic[1], 1)})`, 'num destacada'), barra(x.por_100, max));
    return tr;
  })));
}
const NOMBRES_GRUPO = {Conductora: 'Personas conductoras', Ocupante: 'Ocupantes', Viandantes: 'Peatones', 'Vehículos dos ruedas': 'En dos ruedas',
  'Vehículos ligeros': 'En vehículos ligeros', 'Vehículos pesados': 'En vehículos pesados', 'Otros vehículos': 'En otros vehículos'};

function pintarMayores() {
  const m = D.municipios_ficha.filter(x => x.mayores_75 !== null);
  const mediana = k => { const v = m.map(x => x[k]).sort((a, b) => a - b), i = v.length >> 1; return v.length % 2 ? v[i] : (v[i - 1] + v[i]) / 2; };
  const [min, may] = [mediana('min'), mediana('mayores_75')], ambos = m.filter(x => x.min > min && x.mayores_75 > may);
  $('texto-mayores').textContent = `${num(ambos.length)} de los ${num(m.length)} municipios están por encima de la mediana en las dos cosas: más de ${num(min, 1)} minutos hasta el hospital `
    + `y más de un ${num(may, 1)} % de población de 75 años o más. Salen primero los que quedan más lejos.`;
  const filas = ordenar('tabla-mayores', [...m].sort((a, b) => b.min - a.min));
  $('tabla-mayores').tBodies[0].replaceChildren(...(mayoresTodos ? filas : filas.slice(0, FILAS)).map(x => {
    const tr = document.createElement('tr');
    tr.append(celdaEnlace(x.nombre, x.pagina), celda(num(x.min, 1), 'num destacada'), celda(num(x.mayores_75, 1) + ' %', 'num'),
      celda(num(x.mujeres_75, 1) + ' %', 'num'), celda(num(x.accidentes), 'num'));
    return tr;
  }));
  $('ver-mayores').textContent = mayoresTodos ? `Ver solo los ${FILAS} primeros` : `Ver los ${num(m.length)} municipios`;
}

async function iniciar() {
  D = await (await fetch('datos.json')).json();
  for (const c of D.carreteras) $('f-carretera').add(new Option(c, c));
  for (const c of D.causas) $('f-causa').add(new Option(c, c));

  const m = D.meta, total = D.lluvia.find(r => !r.carretera);
  const cifras = [
    [num(m.accidentes), `accidentes registrados de ${m.anios.replace('-', ' a ')}`],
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
  $('actualizado').textContent = `Datos actualizados el ${dia(m.actualizado)}, con accidentes hasta el ${dia(m.fin)}`;
  $('lluvia-hasta').textContent = dia(m.lluvia_hasta);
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

  const p = new URLSearchParams(location.search);
  aplicar({vista: p.get('vista') === 'prevenir' ? 'tasa' : '', carretera: p.get('carretera'), causa: p.get('causa'),
           anio: p.get('anio'), lluvia: p.has('lluvia') ? Number(p.get('lluvia')) : -1, min: p.get('min')});

  if (window.L) iniciarMapa();
  else {
    $('mapa').hidden = true;
    $('leyenda').textContent = 'El mapa no se ha podido cargar. La tabla recoge los mismos tramos.';
  }

  document.querySelectorAll('input[name=vista], #filtros select, #f-min')
    .forEach(e => e.addEventListener('change', () => {
      todos = false;
      pintar();
      history.replaceState(null, '', enlace());
    }));
  $('copiar-enlace').addEventListener('click', copiarEnlace);
  $('filtros').addEventListener('submit', e => e.preventDefault());
  $('ver-todos').addEventListener('click', () => { todos = !todos; pintar(); });
  $('ver-municipios').addEventListener('click', () => { municipiosTodos = !municipiosTodos; pintarUdalmap(); });
  $('indicador').addEventListener('change', cargarUdalmap);

  pintar();
  iniciarOrden({'tabla': pintar, 'tabla-lluvia': pintarLluvia, 'tabla-corredores': pintarCorredores, 'tabla-cambio': pintarCambio, 'tabla-mayores': pintarMayores, 'tabla-udalmap': pintarUdalmap});
  pintarLluvia();
  pintarLluviaDetalle();
  pintarHoras();
  pintarCorredores();
  pintarCruces();
  pintarVictimas();
  pintarCambio();
  pintarPersonas();
  pintarMayores();
  $('ver-mayores').addEventListener('click', () => { mayoresTodos = !mayoresTodos; pintarMayores(); });
  iniciarAhora(D, nuevoMapa);
  cargarUdalmap();
  iniciarChat(verMapa);
  // las tablas se acaban de rellenar: vuelve a la sección que pide el enlace
  if (/^#t-[a-z-]+$/.test(location.hash)) $(location.hash.slice(1))?.scrollIntoView();
}

iniciar().catch(e => {
  console.error(e);
  $('resumen').className = 'resumen error';
  $('resumen').textContent = 'No se han podido cargar los datos. Recarga la página.';
});

// Marca en el índice la sección que se está leyendo
function seguirIndice() {
  const barra = $('indice'), enlaces = [...barra.querySelectorAll('a')];
  let actual;
  const marcar = () => {
    const visibles = enlaces.filter(a => !a.parentElement.hidden);
    const fin = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 2;
    const nuevo = fin ? visibles.at(-1)
      : visibles.filter(a => document.querySelector(a.hash).getBoundingClientRect().top < window.innerHeight * .3).at(-1);
    if (nuevo === actual) return;
    actual?.removeAttribute('aria-current');
    actual = nuevo;
    actual?.setAttribute('aria-current', 'true');
    barra.scrollTo({left: actual ? actual.offsetLeft - (barra.clientWidth - actual.offsetWidth) / 2 : 0});
  };
  let pendiente = false;
  window.addEventListener('scroll', () => {
    if (pendiente) return;
    pendiente = true;
    requestAnimationFrame(() => { pendiente = false; marcar(); });
  }, {passive: true});
}
seguirIndice();
