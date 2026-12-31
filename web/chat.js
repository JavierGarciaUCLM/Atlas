// Chat con el asistente. Solo aparece si el servidor dice que está disponible.
// El texto del modelo nunca se inserta como HTML: se convierte en nodos con textContent.

const $ = id => document.getElementById(id);
const ENLACES = ['euskadi.eus', 'gipuzkoa.eus', 'gipuzkoairekia.eus', 'openstreetmap.org'];
let historial = [], maxTurnos = 2, ocupado = false;

// Verificación antibots (Cloudflare Turnstile). Cada pregunta gasta una ficha de un solo uso.
const persona = {activa: false, widget: null, ficha: null, avisar: null};

function activarVerificacion(clave) {
  persona.activa = true;
  const guion = document.createElement('script');
  guion.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
  guion.addEventListener('load', () => {
    persona.widget = window.turnstile.render('#chat-verificacion', {
      sitekey: clave, appearance: 'interaction-only', language: document.documentElement.lang || 'es',
      callback: ficha => { persona.ficha = ficha; persona.avisar?.(); },
      'expired-callback': () => { persona.ficha = null; },
      'error-callback': () => { persona.ficha = null; return true; },
    });
  });
  document.head.append(guion);
}

async function fichaPersona() {
  if (!persona.activa) return undefined;
  if (!persona.ficha) {
    await new Promise(listo => { persona.avisar = listo; setTimeout(listo, 20000); });
    persona.avisar = null;
  }
  const ficha = persona.ficha;
  persona.ficha = null;
  if (!ficha) throw new Error('No se ha podido verificar que la petición venga de una persona. Recarga la página e inténtalo de nuevo.');
  return ficha;
}

function renovarFicha() {
  if (persona.widget !== null && window.turnstile) { persona.ficha = null; window.turnstile.reset(persona.widget); }
}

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

// Cada pregunta y su respuesta van juntas en un turno; el turno más reciente se coloca arriba
let turno;
function mensaje(clase, etiqueta) {
  const caja = document.createElement('div');
  caja.className = 'mensaje ' + clase;
  const quien = document.createElement('p');
  quien.className = 'mensaje-quien';
  quien.textContent = etiqueta;
  caja.append(quien);
  turno.append(caja);
  return caja;
}

// Indicador de espera con los segundos transcurridos. Devuelve la función que lo retira.
function pintarEspera(caja) {
  const fila = document.createElement('div');
  fila.className = 'espera';
  fila.setAttribute('aria-hidden', 'true');  // el estado ya se anuncia en #chat-estado
  const puas = document.createElement('span');
  puas.className = 'espera-puas';
  puas.setAttribute('aria-hidden', 'true');
  puas.append(document.createElement('i'), document.createElement('i'), document.createElement('i'));
  const texto = document.createElement('span'), detalle = document.createElement('small');
  texto.append('Consultando los datos y redactando la respuesta…', detalle);
  fila.append(puas, texto);
  caja.append(fila);
  const inicio = Date.now();
  const reloj = setInterval(() => {
    const s = Math.round((Date.now() - inicio) / 1000);
    detalle.textContent = s < 12 ? `${s} s. Suele tardar entre 5 y 10 segundos.`
      : `${s} s. Si el asistente llevaba un rato sin uso, la primera respuesta tarda más.`;
  }, 1000);
  return () => { clearInterval(reloj); fila.remove(); };
}

// «¿Te ha servido?»: envía solo sí o no, con el código de un solo uso de esa respuesta
function pintarOpinion(caja, voto) {
  const fila = document.createElement('p'), texto = Object.assign(document.createElement('span'), {textContent: '¿Te ha servido?'});
  fila.className = 'opinion';
  fila.setAttribute('role', 'group');
  fila.setAttribute('aria-label', '¿Te ha servido esta respuesta?');
  const botones = [['Sí', true], ['No', false]].map(([rotulo, sirve]) => {
    const b = Object.assign(document.createElement('button'), {type: 'button', className: 'boton', textContent: rotulo});
    b.addEventListener('click', async () => {
      botones.forEach(x => { x.disabled = true; });
      let mensaje = 'Gracias por decirlo.';
      try {
        const r = await fetch('/api/opinion', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({voto, sirve})});
        if (!r.ok) mensaje = (await r.json()).mensaje;
      } catch { mensaje = 'No se ha podido enviar.'; }
      fila.replaceChildren(mensaje);
      $('chat-estado').textContent = mensaje;
    });
    return b;
  });
  fila.append(texto, ...botones);
  caja.append(fila);
}

async function preguntar(pregunta, verMapa) {
  if (ocupado || !pregunta.trim()) return;
  ocupado = true;
  $('chat-enviar').disabled = true;
  document.querySelectorAll('#chat-ejemplos button').forEach(b => { b.disabled = true; });
  turno = document.createElement('div');
  turno.className = 'turno';
  $('chat-mensajes').prepend(turno);
  mensaje('mensaje-persona', 'Tu pregunta').append(Object.assign(document.createElement('p'), {textContent: pregunta}));
  $('chat-estado').textContent = 'Consultando los datos…';
  const caja = mensaje('mensaje-atlas', 'ATLAS');
  const espera = pintarEspera(caja);
  caja.scrollIntoView({block: 'nearest'});
  try {
    const verificacion = await fichaPersona();
    const resp = await fetch('/api/chat', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({pregunta, historial: historial.slice(-maxTurnos), verificacion}),
    });
    const datos = await resp.json();
    espera();
    if (!resp.ok || datos.error) throw new Error(datos.mensaje || '');
    if (Number.isInteger(datos.restantes)) {
      $('chat-restantes').textContent = datos.restantes === 1 ? 'Te queda 1 pregunta hoy.' : `Te quedan ${datos.restantes} preguntas hoy.`;
    }
    pintarTexto(datos.respuesta, caja);
    historial.push({pregunta, respuesta: datos.respuesta.slice(0, 6000)});
    if (datos.mapa) {
      const boton = Object.assign(document.createElement('button'), {type: 'button', className: 'boton', textContent: 'Ver este mapa'});
      boton.addEventListener('click', () => verMapa(datos.mapa));
      caja.append(boton);
    }
    if (datos.voto) pintarOpinion(caja, datos.voto);
    $('chat-estado').textContent = 'Respuesta lista.';
    $('chat-pregunta').value = '';
  } catch (e) {
    espera();
    caja.classList.add('error');
    caja.append(Object.assign(document.createElement('p'),
      {textContent: e.message || 'No he podido completar la respuesta. Inténtalo de nuevo en un momento.'}));
    $('chat-estado').textContent = 'No se ha podido responder.';
  }
  renovarFicha();
  ocupado = false;
  $('chat-enviar').disabled = false;
  document.querySelectorAll('#chat-ejemplos button').forEach(b => { b.disabled = false; });
}

export async function iniciarChat(verMapa) {
  let verificacion;
  try {
    const estado = await (await fetch('/api/estado')).json();
    if (!estado.disponible) return;
    verificacion = estado.verificacion;
    maxTurnos = estado.max_turnos;
    $('chat-pregunta').maxLength = estado.max_pregunta;
  } catch { return; }  // sin servidor de chat, la sección no se muestra
  $('chat').hidden = false;
  $('indice-chat').hidden = false;
  if (verificacion) activarVerificacion(verificacion);
  $('chat-formulario').addEventListener('submit', e => { e.preventDefault(); preguntar($('chat-pregunta').value, verMapa); });
  $('chat-pregunta').addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); $('chat-formulario').requestSubmit(); }
  });
  document.querySelectorAll('#chat-ejemplos button')
    .forEach(b => b.addEventListener('click', () => preguntar(b.textContent, verMapa)));
}
