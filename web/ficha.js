// Páginas de carretera y de municipio: mapa con los km de la tabla y botón para descargar el informe en PDF. Sin JavaScript queda la tabla.
import {nuevoMapa} from './mapa.js';

const boton = document.getElementById('descargar'), rotulo = boton.textContent;
boton.hidden = false;
boton.addEventListener('click', async () => {
  boton.disabled = true;
  boton.textContent = 'Preparando el PDF…';
  try {
    const {crearInforme} = await import('./informe.js');
    const a = document.createElement('a');
    a.href = URL.createObjectURL(await crearInforme());
    a.download = `atlas-${location.pathname.split('/').pop().replace('.html', '')}.pdf`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 60000);
    boton.textContent = rotulo;
  } catch (e) {
    console.error(e);
    boton.textContent = 'No se ha podido crear. Reintentar';
  }
  boton.disabled = false;
});

const filas = [...document.querySelectorAll('tr[data-lat]')];
if (window.L && filas.length) {
  document.getElementById('mapa-ficha').hidden = false;
  const mapa = nuevoMapa('mapa-ficha'), capa = L.featureGroup().addTo(mapa);
  const max = Math.max(...filas.map(f => Number(f.dataset.n)));
  for (const {dataset: d} of filas.sort((a, b) => b.dataset.n - a.dataset.n)) {
    const caja = document.createElement('div'), titulo = document.createElement('strong');
    titulo.textContent = d.nombre;
    caja.append(titulo, document.createElement('br'), `${d.n} ${d.n === '1' ? 'accidente' : 'accidentes'}`);
    L.circleMarker([Number(d.lat), Number(d.lon)], {radius: 5 + 11 * Math.sqrt(d.n / max), color: '#131211', weight: 1,
      fillColor: '#a8481f', fillOpacity: .8}).bindPopup(caja).addTo(capa);
  }
  mapa.fitBounds(capa.getBounds(), {padding: [18, 18], maxZoom: 14});
}
