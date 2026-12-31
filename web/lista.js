// Buscador de las listas de municipios y carreteras: deja solo las filas que coinciden, sin distinguir tildes ni guiones
const limpiar = t => t.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '');
const campo = document.getElementById('buscar'), aviso = document.getElementById('encontrados');
const filas = [...document.querySelectorAll('tbody tr')].map(f => [f, limpiar(f.cells[0].textContent)]);

document.getElementById('buscador').hidden = false;
campo.addEventListener('input', () => {
  const texto = limpiar(campo.value);
  let n = 0;
  for (const [f, nombre] of filas) {
    f.hidden = !nombre.includes(texto);
    n += !f.hidden;
  }
  aviso.textContent = !texto ? '' : n ? `${n} ${n === 1 ? 'resultado' : 'resultados'}. Pulsa Intro para abrir el primero.` : 'No hay ninguno con ese nombre en los datos.';
});
campo.addEventListener('keydown', e => {
  const primera = limpiar(campo.value) && filas.find(([f]) => !f.hidden);
  if (e.key === 'Enter' && primera) location.href = primera[0].querySelector('a').href;
});
