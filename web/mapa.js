// Mapa base que comparten la página principal, las incidencias de hoy y las fichas de carretera y municipio
export function nuevoMapa(id) {
  // En pantallas táctiles el mapa no se arrastra con un dedo, para poder deslizar la página por encima
  const tactil = window.matchMedia('(pointer: coarse)').matches;
  const m = L.map(id, {scrollWheelZoom: false, zoomControl: false, dragging: !tactil, zoomSnap: .25});
  L.control.zoom({zoomInTitle: 'Acercar', zoomOutTitle: 'Alejar'}).addTo(m);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 17, attribution: '&copy; colaboradores de <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
  }).addTo(m);
  m.on('focus', () => m.scrollWheelZoom.enable());
  m.on('blur', () => m.scrollWheelZoom.disable());
  return m;
}
