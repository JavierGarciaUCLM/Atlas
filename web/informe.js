// Informe en PDF de una carretera o un municipio, hecho en el navegador con lo que hay en la página: mismas cifras y mismos avisos
import {Pdf, medir, ANCHO, ALTO} from './pdf.js';

const TINTA = '#131211', OXIDO = '#a8481f', GRIS = '#5c564c', PAPEL = '#f4efe4', RAYA = '#cfc8b8';
const M = 48, UTIL = ANCHO - 2 * M, FONDO = ALTO - 52;
const limpio = t => t.replace(/\s+/g, ' ').trim();

// Texto de un elemento en palabras, con su negrita, su enlace y si va pegada a la anterior
function palabras(el) {
  const lista = [];
  let espacio = true;
  const mirar = nodo => {
    for (const h of nodo.childNodes) {
      if (h.nodeType === 1) { mirar(h); continue; }
      const padre = h.parentElement, a = padre.closest('a');
      for (const t of h.textContent.split(/(\s+)/)) {
        if (!t) continue;
        if (!t.trim()) { espacio = true; continue; }
        lista.push({t, negrita: Boolean(padre.closest('strong')), destino: a?.href, pegada: !espacio});
        espacio = false;
      }
    }
  };
  mirar(el);
  return lista;
}

function partir(texto, ancho, cuerpo, negrita) {
  const lineas = [''];
  for (const p of limpio(texto).split(' ')) {
    const junta = lineas.at(-1) ? lineas.at(-1) + ' ' + p : p;
    if (lineas.at(-1) && medir(junta, cuerpo, negrita) > ancho) lineas.push(p);
    else lineas[lineas.length - 1] = junta;
  }
  return lineas;
}

// Mapa de fondo con los km de la tabla. Si no llegan las imágenes, el informe sale sin mapa.
async function mapa(filas, px, py) {
  const puntos = filas.map(({dataset: d}) => {
    const f = Number(d.lat) * Math.PI / 180;
    return {x: (Number(d.lon) + 180) / 360, y: (1 - Math.asinh(Math.tan(f)) / Math.PI) / 2, n: Number(d.n)};
  }).sort((a, b) => b.n - a.n);
  const [x0, x1, y0, y1] = [Math.min(...puntos.map(p => p.x)), Math.max(...puntos.map(p => p.x)), Math.min(...puntos.map(p => p.y)), Math.max(...puntos.map(p => p.y))];
  let z = 15;
  while (z > 8 && ((x1 - x0) * 256 * 2 ** z > px - 120 || (y1 - y0) * 256 * 2 ** z > py - 100)) z--;
  const lado = 256 * 2 ** z, izq = Math.round((x0 + x1) / 2 * lado - px / 2), arr = Math.round((y0 + y1) / 2 * lado - py / 2);
  const lienzo = document.createElement('canvas'), c = lienzo.getContext('2d');
  lienzo.width = px;
  lienzo.height = py;
  c.fillStyle = '#e6dfd0';
  c.fillRect(0, 0, px, py);
  const cargas = [];
  for (let i = Math.floor(izq / 256); i * 256 < izq + px; i++) {
    for (let j = Math.floor(arr / 256); j * 256 < arr + py; j++) {
      cargas.push(new Promise(listo => {
        const im = new Image();
        im.crossOrigin = 'anonymous';
        im.onload = () => { c.drawImage(im, i * 256 - izq, j * 256 - arr); listo(true); };
        im.onerror = () => listo(false);
        setTimeout(() => listo(false), 6000);
        im.src = `https://tile.openstreetmap.org/${z}/${i}/${j}.png`;
      }));
    }
  }
  if (!(await Promise.all(cargas)).some(Boolean)) return null;
  c.globalCompositeOperation = 'color';   // el mismo tono apagado que en la web
  c.fillStyle = '#e6dfd0';
  c.fillRect(0, 0, px, py);
  c.globalCompositeOperation = 'source-over';
  c.fillStyle = 'rgba(255,255,255,.3)';
  c.fillRect(0, 0, px, py);
  const talla = z < 13 ? .6 : 1;   // de lejos los kilómetros quedan muy juntos
  for (const p of puntos) {
    c.beginPath();
    c.arc(p.x * lado - izq, p.y * lado - arr, talla * (8 + 16 * Math.sqrt(p.n / puntos[0].n)), 0, 7);
    c.fillStyle = 'rgba(168,72,31,.82)';
    c.fill();
    c.lineWidth = 1.5;
    c.strokeStyle = TINTA;
    c.stroke();
  }
  const foto = await new Promise(r => lienzo.toBlob(r, 'image/jpeg', .85));
  return new Uint8Array(await foto.arrayBuffer());
}

export async function crearInforme() {
  const doc = new Pdf(), titulo = limpio(document.querySelector('h1').textContent), direccion = location.origin + location.pathname;
  let y = 0, pendiente = '';
  const pagina = () => {
    doc.nuevaPagina();
    doc.texto('ATLAS', M, 36, {negrita: true, cuerpo: 9});
    doc.texto(titulo, ANCHO - M, 36, {cuerpo: 8, color: GRIS, a: 'derecha'});
    doc.linea(M, 43, ANCHO - M, 43, TINTA, 1);
    y = 66;
  };
  // Deja sitio para un bloque. El título del apartado se escribe aquí, para que nunca se quede solo al final de una página.
  const cabe = alto => {
    if (y + alto + (pendiente ? 39 : 0) > FONDO) pagina();
    if (!pendiente) return;
    y += y > 66 ? 12 : 0;
    doc.texto(pendiente, M, y + 11, {cuerpo: 13, negrita: true});
    doc.linea(M, y + 18, ANCHO - M, y + 18, TINTA, 1);
    y += 27;
    pendiente = '';
  };

  const parrafo = (el, {cuerpo = 9.5, color = TINTA} = {}) => {
    const alto = cuerpo * 1.45, hueco = medir(' ', cuerpo), lineas = [[]];
    let x = 0;
    for (const p of palabras(el)) {
      const ancho = medir(p.t, cuerpo, p.negrita), antes = p.pegada || !lineas.at(-1).length ? 0 : hueco;
      if (x + antes + ancho > UTIL && !p.pegada) { lineas.push([]); x = 0; }
      const en = lineas.at(-1).length ? x + antes : 0;
      lineas.at(-1).push({...p, x: M + en, ancho});
      x = en + ancho;
    }
    cabe(Math.min(lineas.length, 3) * alto);
    for (const l of lineas) {
      cabe(alto);
      for (const p of l) {
        doc.texto(p.t, p.x, y + cuerpo, {cuerpo, negrita: p.negrita, color: p.destino ? OXIDO : color});
        if (p.destino) doc.enlace(p.x, y, p.ancho + hueco, alto, p.destino);
      }
      y += alto;
    }
    y += 5;
  };

  const tabla = el => {
    const C = 8.2, S = 7, P = 6, num = [...el.tHead.rows[0].cells].map(c => c.classList.contains('num'));
    const leer = c => {
      const chico = c.querySelector('small')?.textContent || '', todo = c.textContent;
      return {grande: limpio(chico ? todo.slice(0, todo.length - chico.length) : todo), chico: limpio(chico), negrita: c.tagName === 'TH'};
    };
    const cab = [...el.tHead.rows[0].cells].map(c => limpio(c.textContent)), filas = [...el.tBodies[0].rows].map(f => [...f.cells].map(leer));
    const palabra = (t, cuerpo, b) => Math.max(0, ...t.split(' ').map(p => medir(p, cuerpo, b)));
    const minimo = cab.map((t, i) => 2 * P + 1 + Math.max(palabra(t, S, true), ...filas.map(f => Math.max(i ? palabra(f[i].grande, C, f[i].negrita) : Math.min(110, medir(f[i].grande, C, true)), palabra(f[i].chico, S)))));
    const comodo = cab.map((t, i) => Math.max(minimo[i], 2 * P + 1 + Math.max(Math.min(110, medir(t, S, true) / 2 + 8), ...filas.map(f => Math.max(Math.min(100, medir(f[i].grande, C, f[i].negrita)), Math.min(150, medir(f[i].chico, S)))))));
    const suma = v => v.reduce((a, b) => a + b, 0), total = Math.min(UTIL, Math.max(suma(comodo), cab.length * 125));
    // Reparte el ancho: primero lo mínimo de cada columna y el resto según lo que pide cada una
    const pide = comodo.map((c, i) => c - minimo[i]), sobra = total - suma(minimo), q = Math.min(1, sobra / (suma(pide) || 1));
    const extra = (sobra - q * suma(pide)) / cab.length, ancho = minimo.map((m, i) => m + q * pide[i] + extra);
    const x = ancho.map((_, i) => M + suma(ancho.slice(0, i)));
    const lineasCab = cab.map((t, i) => partir(t, ancho[i] - 2 * P, S, true)), altoCab = Math.max(...lineasCab.map(l => l.length)) * 9 + 9;
    const cuerpo = filas.map(f => {
      const celdas = f.map((c, i) => ({...c, g: partir(c.grande, ancho[i] - 2 * P, C, c.negrita), p: c.chico ? partir(c.chico, ancho[i] - 2 * P, S) : []}));
      return {celdas, alto: Math.max(...celdas.map(c => c.g.length * 11 + c.p.length * 9)) + 7};
    });
    const poner = (t, i, yy, op) => doc.texto(t, num[i] ? x[i] + ancho[i] - P : x[i] + P, yy, {...op, a: num[i] ? 'derecha' : 'izquierda'});
    const cabecera = () => {
      doc.caja(M, y, total, altoCab, TINTA);
      lineasCab.forEach((l, i) => l.forEach((t, k) => poner(t, i, y + 12 + k * 9, {cuerpo: S, negrita: true, color: PAPEL})));
      y += altoCab;
    };
    const entera = altoCab + suma(cuerpo.map(f => f.alto));
    cabe(entera < 260 ? entera : altoCab + 60);
    cabecera();
    cuerpo.forEach(({celdas, alto}, k) => {
      if (y + alto > FONDO) { pagina(); cabecera(); }
      if (k % 2) doc.caja(M, y, total, alto, PAPEL);
      celdas.forEach((c, i) => {
        c.g.forEach((t, j) => poner(t, i, y + 11.5 + j * 11, {cuerpo: C, negrita: c.negrita}));
        c.p.forEach((t, j) => poner(t, i, y + 10.5 + c.g.length * 11 + j * 9, {cuerpo: S, color: GRIS}));
      });
      y += alto;
      doc.linea(M, y, M + total, y, RAYA);
    });
    y += 10;
  };

  const grafico = svg => {
    const {width, height} = svg.viewBox.baseVal, e = UTIL / width, v = (el, a) => Number(el.getAttribute(a)) * e, alto = Math.max(height * e, 90), ey = alto / height;
    cabe(alto + 8);
    for (const el of svg.children) {
      const vy = a => y + Number(el.getAttribute(a)) * ey;
      if (el.tagName === 'line') doc.linea(M + v(el, 'x1'), vy('y1'), M + v(el, 'x2'), vy('y2'), RAYA);
      if (el.tagName === 'rect') doc.caja(M + v(el, 'x'), vy('y'), v(el, 'width'), Number(el.getAttribute('height')) * ey, OXIDO);
      if (el.tagName === 'text') doc.texto(el.textContent, M + v(el, 'x'), vy('y'), {cuerpo: 7, color: GRIS, a: el.getAttribute('text-anchor') === 'end' ? 'derecha' : 'centro'});
    }
    y += alto + 6;
  };

  // Portada: banda con el título, cifras principales y mapa
  doc.nuevaPagina();
  const lineas = partir(titulo, UTIL, 25, true), banda = 118 + lineas.length * 29;
  doc.caja(0, 0, ANCHO, banda, TINTA);
  doc.texto('ATLAS', M, 48, {cuerpo: 15, negrita: true, color: PAPEL});
  doc.texto('Accident Trends and Location Analysis System', M, 61, {cuerpo: 7.5, color: '#e08a55'});
  doc.texto('Informe', ANCHO - M, 48, {cuerpo: 9, color: PAPEL, a: 'derecha'});
  lineas.forEach((t, i) => doc.texto(t, M, 98 + i * 29, {cuerpo: 25, negrita: true, color: PAPEL}));
  const [datos, ...licencia] = document.querySelectorAll('.pie p');
  doc.texto(limpio(datos.textContent).split('. Fuentes')[0] + '.', M, banda - 18, {cuerpo: 9, color: PAPEL});
  y = banda + 22;
  const cifras = JSON.parse(document.getElementById('descargar').dataset.cifras), hueco = UTIL / cifras.length;
  const pies = cifras.map(([, t]) => partir(t, hueco - 12, 8));
  cifras.forEach(([v], i) => {
    doc.texto(v, M + i * hueco, y + 18, {cuerpo: medir(v, 21, true) > hueco - 12 ? 15 : 21, negrita: true, color: OXIDO});
    pies[i].forEach((t, k) => doc.texto(t, M + i * hueco, y + 31 + k * 10, {cuerpo: 8, color: GRIS}));
  });
  y += 36 + Math.max(...pies.map(p => p.length)) * 10;
  const filas = [...document.querySelectorAll('tr[data-lat]')], foto = await mapa(filas, 1100, 560);
  if (foto) {
    const alto = UTIL * 560 / 1100;
    doc.foto(foto, 1100, 560, M, y, UTIL, alto);
    y += alto + 11;
    doc.texto('Cada círculo es un kilómetro; cuanto más grande, más accidentes registrados.', M, y, {cuerpo: 7.5, color: GRIS});
    doc.texto('Mapa: © colaboradores de OpenStreetMap', ANCHO - M, y, {cuerpo: 7.5, color: GRIS, a: 'derecha'});
    y += 6;
  }

  for (const el of document.getElementById('contenido').children) {
    if (el.tagName === 'H2') pendiente = el.textContent;
    else if (el.tagName === 'P' && !el.matches('.acciones')) parrafo(el, el.matches('.nota') ? {cuerpo: 8, color: GRIS} : {});
    else if (el.querySelector('table')) tabla(el.querySelector('table'));
    else if (el.matches('.barras')) grafico(el.querySelector('svg'));
  }
  pendiente = 'Fuentes y licencia';
  for (const p of [datos, ...licencia]) parrafo(p, {cuerpo: 8, color: GRIS});

  doc.paginas.forEach((pagina, i) => {
    doc.linea(M, ALTO - 42, ANCHO - M, ALTO - 42, RAYA, .5, pagina);
    doc.texto(direccion.replace('https://', ''), M, ALTO - 29, {cuerpo: 7.5, color: GRIS, pagina});
    doc.texto(`Página ${i + 1} de ${doc.paginas.length}`, ANCHO - M, ALTO - 29, {cuerpo: 7.5, color: GRIS, a: 'derecha', pagina});
  });
  return new Blob([doc.cerrar({titulo: `${titulo} · ATLAS`, autor: 'GIE Labs', asunto: limpio(document.querySelector('.entrada').textContent)})], {type: 'application/pdf'});
}
