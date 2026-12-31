// Páginas de carretera y de municipio: mapa con los km de la tabla y botón para imprimir. Sin JavaScript queda la tabla.
import {nuevoMapa} from './mapa.js';

const imprimir = document.getElementById('imprimir');
imprimir.hidden = false;
let ajustar = async () => {};
imprimir.addEventListener('click', async () => { await ajustar(true); window.print(); });
window.addEventListener('afterprint', () => ajustar(false));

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
  const encuadrar = () => mapa.fitBounds(capa.getBounds(), {padding: [18, 18], maxZoom: 14, animate: false});
  encuadrar();
  // Antes de imprimir, el mapa toma el ancho del papel y espera a sus imágenes (como mucho dos segundos)
  ajustar = async papel => {
    const caja = mapa.getContainer();
    caja.style.width = papel ? '17cm' : '';
    caja.style.height = papel ? '9cm' : '';
    mapa.invalidateSize({animate: false});
    encuadrar();
    if (papel) await new Promise(r => setTimeout(r, 2000));
  };
}
