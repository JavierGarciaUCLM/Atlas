// Botón «Probar» de cada dirección de la API. Sin JavaScript queda el enlace «Abrir la respuesta».
const LINEAS = 80;

for (const op of document.querySelectorAll('.operacion')) {
  const select = op.querySelector('.parametro'), boton = op.querySelector('.probar'), caja = op.querySelector('.respuesta');
  const estado = op.querySelector('.respuesta-estado'), pre = caja.querySelector('pre'), cuadro = caja.querySelector('.codigo');
  const ruta = () => select ? op.dataset.ruta.replace(`{${select.name}}`, encodeURIComponent(select.value)) : op.dataset.ruta;

  select?.addEventListener('change', () => {
    for (const u of op.querySelectorAll('.url')) u.textContent = 'https://atlas.javiergarciatercero.es' + ruta();
    op.querySelector('.abrir').href = ruta();
    caja.hidden = true;
  });

  for (const copiar of op.querySelectorAll('.copiar')) {
    copiar.hidden = false;
    copiar.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(copiar.closest('.codigo').querySelector('pre').textContent);
        copiar.textContent = 'Copiado';
      } catch {
        copiar.textContent = 'No se ha podido copiar';
      }
      setTimeout(() => { copiar.textContent = 'Copiar'; }, 2500);
    });
  }

  boton.hidden = false;
  boton.addEventListener('click', async () => {
    boton.disabled = true;
    caja.hidden = false;
    cuadro.hidden = true;
    estado.textContent = 'Consultando…';
    try {
      const inicio = performance.now();
      const r = await fetch(ruta(), {signal: AbortSignal.timeout(15000)});
      const texto = await r.text(), ms = Math.round(performance.now() - inicio);
      if (!r.ok) throw new Error(`error ${r.status}`);
      const lineas = JSON.stringify(JSON.parse(texto), null, 2).split('\n');
      pre.textContent = lineas.slice(0, LINEAS).join('\n') + (lineas.length > LINEAS ? '\n…' : '');
      cuadro.hidden = false;
      pre.scrollTop = 0;
      const kb = Math.max(1, Math.round(new Blob([texto]).size / 1024));
      estado.textContent = `Respuesta ${r.status} en ${ms} ms, ${kb} KB.`
        + (lineas.length > LINEAS ? ` Se ven las primeras ${LINEAS} líneas; «Abrir la respuesta» la muestra entera.` : '');
    } catch (e) {
      estado.textContent = `No se ha podido consultar (${e.name === 'TimeoutError' ? 'tarda demasiado' : e.message}).`;
    }
    boton.disabled = false;
  });
}
