// Chat con el asistente. Solo aparece si el servidor dice que está disponible.
// El texto del modelo nunca se inserta como HTML: se convierte en nodos con textContent.

const $ = id => document.getElementById(id);
const ENLACES = ['euskadi.eus', 'gipuzkoa.eus', 'gipuzkoairekia.eus', 'openstreetmap.org'];
let historial = [], maxTurnos = 2, ocupado = false;

function enlaceSeguro(url) {
  try {
    const u = new URL(url);
    return u.protocol === 'https:' && ENLACES.some(d => u.hostname === d || u.hostname.endsWith('.' + d)) ? u.href : null;
  } catch { return null; }
}

// Negrita, código y enlaces a las fuentes; todo lo demás queda como texto
function enLinea(texto, destino) {
  const patron = /\*\*([^*]+)\*\*|`([^`]+)`|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s<>()]+[^\s<>().,;:])/g;
  let ultimo = 0, m;
  while ((m = patron.exec(texto))) {
    destino.append(texto.slice(ultimo, m.index));
    ultimo = patron.lastIndex;
    if (m[1] !== undefined || m[2] !== undefined) {
      const e = document.createElement(m[1] !== undefined ? 'strong' : 'code');
      e.textContent = m[1] ?? m[2];
      destino.append(e);
    } else {
      const url = enlaceSeguro(m[4] ?? m[5]);
      if (!url) { destino.append(m[0]); continue; }
      const a = document.createElement('a');
      a.href = url; a.rel = 'noopener noreferrer'; a.target = '_blank';
      a.textContent = m[3] ?? m[5];
      destino.append(a);
    }
  }
  destino.append(texto.slice(ultimo));
}

export function pintarTexto(texto, destino) {
  const lineas = texto.replace(/\r/g, '').split('\n');
  const celdas = l => l.trim().replace(/^\||\|$/g, '').split('|').map(c => c.trim());
  for (let i = 0; i < lineas.length;) {
    const l = lineas[i].trim();
    if (!l) { i++; continue; }
    if (l.startsWith('|')) {
      const filas = [];
      while (i < lineas.length && lineas[i].trim().startsWith('|')) filas.push(celdas(lineas[i++]));
      const caja = document.createElement('div'), tabla = document.createElement('table');
      caja.className = 'tabla-caja'; caja.tabIndex = 0;
      filas.filter(f => !f.every(c => /^:?-{2,}:?$/.test(c))).forEach((f, n) => {
        const tr = document.createElement('tr');
        for (const c of f) {
          const celda = document.createElement(n ? 'td' : 'th');
          if (!n) celda.scope = 'col';
          enLinea(c, celda);
          tr.append(celda);
        }
        (n ? tabla.tBodies[0] || tabla.createTBody() : tabla.createTHead()).append(tr);
      });
      caja.append(tabla);
      destino.append(caja);
    } else if (/^([-*•]|\d+[.)])\s+/.test(l)) {
      const lista = document.createElement(/^\d/.test(l) ? 'ol' : 'ul');
      while (i < lineas.length && /^([-*•]|\d+[.)])\s+/.test(lineas[i].trim())) {
        const li = document.createElement('li');
        enLinea(lineas[i++].trim().replace(/^([-*•]|\d+[.)])\s+/, ''), li);
        lista.append(li);
      }
      destino.append(lista);
    } else {
      const titulo = /^#{1,6}\s+/.test(l);
      const p = document.createElement('p');
      if (titulo) p.className = 'chat-titulo';
      enLinea(l.replace(/^#{1,6}\s+/, ''), p);
      destino.append(p);
      i++;
    }
  }
}

function mensaje(clase, etiqueta) {
  const caja = document.createElement('div');
  caja.className = 'mensaje ' + clase;
  const quien = document.createElement('p');
  quien.className = 'mensaje-quien';
  quien.textContent = etiqueta;
  caja.append(quien);
  $('chat-mensajes').append(caja);
  return caja;
}

async function preguntar(pregunta, verMapa) {
  if (ocupado || !pregunta.trim()) return;
  ocupado = true;
  $('chat-enviar').disabled = true;
  document.querySelectorAll('#chat-ejemplos button').forEach(b => { b.disabled = true; });
  mensaje('mensaje-persona', 'Tu pregunta').append(Object.assign(document.createElement('p'), {textContent: pregunta}));
  $('chat-estado').textContent = 'Consultando los datos…';
  const caja = mensaje('mensaje-atlas', 'ATLAS');
  try {
    const resp = await fetch('/api/chat', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({pregunta, historial: historial.slice(-maxTurnos)}),
    });
    const datos = await resp.json();
    if (!resp.ok || datos.error) throw new Error(datos.mensaje || '');
    pintarTexto(datos.respuesta, caja);
    historial.push({pregunta, respuesta: datos.respuesta.slice(0, 6000)});
    if (datos.mapa) {
      const boton = Object.assign(document.createElement('button'), {type: 'button', className: 'boton', textContent: 'Ver este mapa'});
      boton.addEventListener('click', () => verMapa(datos.mapa));
      caja.append(boton);
    }
    $('chat-estado').textContent = 'Respuesta lista.';
    $('chat-pregunta').value = '';
  } catch (e) {
    caja.classList.add('error');
    caja.append(Object.assign(document.createElement('p'),
      {textContent: e.message || 'No he podido completar la respuesta. Inténtalo de nuevo en un momento.'}));
    $('chat-estado').textContent = 'No se ha podido responder.';
  }
  ocupado = false;
  $('chat-enviar').disabled = false;
  document.querySelectorAll('#chat-ejemplos button').forEach(b => { b.disabled = false; });
}

export async function iniciarChat(verMapa) {
  try {
    const estado = await (await fetch('/api/estado')).json();
    if (!estado.disponible) return;
    maxTurnos = estado.max_turnos;
    $('chat-pregunta').maxLength = estado.max_pregunta;
  } catch { return; }  // sin servidor de chat, la sección no se muestra
  $('chat').hidden = false;
  $('chat-formulario').addEventListener('submit', e => { e.preventDefault(); preguntar($('chat-pregunta').value, verMapa); });
  $('chat-pregunta').addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); $('chat-formulario').requestSubmit(); }
  });
  document.querySelectorAll('#chat-ejemplos button')
    .forEach(b => b.addEventListener('click', () => preguntar(b.textContent, verMapa)));
}
