// Comprueba el filtro de las incidencias de hoy (web/ahora.js) con datos preparados. No usa red. Uso: node pruebas_ahora.mjs
globalThis.document = {getElementById: () => null};
const {filtrar, puertosCerrados} = await import('./web/ahora.js');
let fallos = 0;
const ok = (n, bien) => { console.log(bien ? 'OK   ' : 'FALLA', n); if (!bien) fallos++; };
const base = {sourceId: '1', province: 'GIPUZKOA', incidenceType: 'Accidente', cause: 'Alcance', road: 'N-1 ', pkStart: '447.0',
  direction: 'IRÚN', startDate: '2026-12-30T10:00:00', latitude: '43.2', longitude: '-2.0', cityTown: 'Andoain'};
const f = filtrar([base, {...base, startDate: '2026-12-30T10:20:00'}, {...base, startDate: '2026-12-30T12:00:00', cause: 'Otros'},
  {...base, province: 'BIZKAIA'}, {...base, sourceId: '7', incidenceType: 'EVEN'}, {...base, incidenceType: 'Puertos de montaña'},
  {...base, incidenceType: 'Obras', pkStart: undefined, latitude: '0.0', direction: undefined}]);
ok('Solo Gipuzkoa, carretera y sin repetidas', f.length === 3);
ok('La más reciente primero', f[0].inicio.includes('12:00') && f[0].causa === '');
ok('Carretera y km limpios', f[0].road === 'N-1' && f[0].km === 447);
ok('Sin km ni coordenadas no falla', f.some(i => i.tipo === 'Obras' && i.km === null && i.lat === null && i.sentido === ''));
const p = {...base, incidenceType: 'Puertos de montaña', road: 'GI-2630'};
ok('Puerto cerrado y luego abierto: no sale', puertosCerrados([{...p, incidenceLevel: 'T: Abierto C: Cerrado A: Abierto'},
  {...p, startDate: '2026-12-30T11:00:00', incidenceLevel: 'T: Abierto C: Abierto A: Abierto'}]).length === 0);
ok('Puerto con cadenas: sale una vez', puertosCerrados([{...p, incidenceLevel: 'T: Cadenas C: Cerrado A: Cerrado'}, {...p, direction: 'OTRO', incidenceLevel: 'T: Cadenas'}]).join() === 'GI-2630');
ok('Día sin incidencias', filtrar([]).length === 0);
console.log(fallos ? `FALLAN ${fallos}` : 'TODO OK: 0 fallos'); process.exit(fallos ? 1 : 0);
