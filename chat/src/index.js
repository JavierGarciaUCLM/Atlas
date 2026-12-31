// Puerta del chat de ATLAS. Solo recibe peticiones de la página (enlace de servicio de Cloudflare Pages):
// no tiene dirección pública. Antes de dejar pasar una pregunta al servidor comprueba, en este orden,
// el formato, la verificación antibots y los topes de uso.
import { DurableObject, WorkerEntrypoint } from "cloudflare:workers";
import { LIMITES, claveVisitante } from "./limites.js";

export { Limites } from "./limites.js";

const PUERTO = 8000;
const INACTIVIDAD = 5 * 60 * 1000;   // el contenedor se apaga tras 5 minutos sin preguntas
const MAX_CUERPO = 16000;            // bytes
const MAX_PREGUNTA = 500;            // caracteres; igual que servidor.py
const MAX_TURNOS = 2;
const SALIDAS = ["api.anthropic.com", "api.euskadi.eus"];
const MENSAJES = {
  peticion: "La petición no es válida.",
  verificacion: "No se ha podido verificar que la petición venga de una persona. Recarga la página e inténtalo de nuevo.",
  limite_minuto: "Has hecho varias preguntas seguidas. Espera un minuto.",
  limite_visitante: "Has llegado al límite de preguntas de hoy. Mañana puedes seguir; el resto de la página funciona igual.",
  limite_diario: "El asistente ha llegado a su límite de preguntas de hoy. El resto de la página funciona igual.",
  voto: "Esta respuesta ya está valorada o es de otro día.",
  no_disponible: "El asistente no está disponible ahora.",
  modelo: "No he podido completar la respuesta. Inténtalo de nuevo en un momento.",
};

const json = (cuerpo, estado = 200) => new Response(JSON.stringify(cuerpo), {
  status: estado,
  headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", "x-content-type-options": "nosniff" },
});
const error = (codigo, estado) => json({ error: codigo, mensaje: MENSAJES[codigo] }, estado);
const activo = env => env.CHAT_ACTIVO === "1" && !!env.TURNSTILE_SITEKEY && !!env.TURNSTILE_SECRET && !!env.ANTHROPIC_API_KEY;
const numero = (valor, defecto) => Number.isInteger(Number(valor)) && Number(valor) >= 0 && valor !== "" && valor != null ? Number(valor) : defecto;

async function huella(texto) {
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(texto));
  return [...new Uint8Array(bytes)].slice(0, 16).map(b => b.toString(16).padStart(2, "0")).join("");
}

async function verificarPersona(token, ip, env) {
  if (typeof token !== "string" || !token || token.length > 2048) return false;
  try {
    const r = await fetch("https://challenges.cloudflare.com/turnstile/v0/siteverify", {
      method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ secret: env.TURNSTILE_SECRET, response: token, remoteip: ip }),
      signal: AbortSignal.timeout(8000),
    });
    return (await r.json()).success === true;
  } catch {
    return false;  // si no se puede verificar, no pasa
  }
}

// Suma al recuento del día. Si falla, la pregunta sigue su curso.
async function apuntar(env, suma) {
  try { await env.LIMITES.getByName("uso").apuntar(suma); } catch (e) { console.error("fallo del recuento:", e.name); }
}

// «¿Te ha servido?»: solo cuenta con el código que se entregó con una respuesta, y una vez
async function opinion(request, env) {
  if (!(request.headers.get("content-type") || "").includes("application/json")) return error("peticion", 415);
  const texto = await request.text();
  let cuerpo;
  try { cuerpo = texto.length <= 200 ? JSON.parse(texto) : null; } catch { cuerpo = null; }
  if (typeof cuerpo?.voto !== "string" || !/^[0-9a-f-]{36}$/.test(cuerpo.voto) || typeof cuerpo.sirve !== "boolean") return error("peticion", 422);
  if (!await env.LIMITES.getByName("global").gastarVoto(cuerpo.voto)) return error("voto", 409);
  await apuntar(env, cuerpo.sirve ? { si: 1 } : { no: 1 });
  return json({ ok: true });
}

async function chat(request, env, ctx) {
  if (!activo(env)) return error("no_disponible", 503);
  if (!(request.headers.get("content-type") || "").includes("application/json")) return error("peticion", 415);
  const texto = await request.text();
  if (new TextEncoder().encode(texto).length > MAX_CUERPO) return error("peticion", 413);
  let cuerpo;
  try { cuerpo = JSON.parse(texto); } catch { return error("peticion", 422); }
  if (!cuerpo || typeof cuerpo.pregunta !== "string" || !cuerpo.pregunta.trim() || cuerpo.pregunta.length > MAX_PREGUNTA
      || (cuerpo.historial !== undefined && !Array.isArray(cuerpo.historial))) return error("peticion", 422);

  const ip = request.headers.get("x-atlas-ip") || "";
  if (!ip) return error("peticion", 400);
  if (!await verificarPersona(cuerpo.verificacion, ip, env)) return error("verificacion", 403);

  const dia = new Date().toISOString().slice(0, 10);
  const visitante = await huella(`${claveVisitante(ip)}|${dia}|${env.TURNSTILE_SECRET}`);
  const limites = {
    visitanteDia: numero(env.LIMITE_VISITANTE_DIA, LIMITES.visitanteDia),
    visitanteMinuto: numero(env.LIMITE_VISITANTE_MINUTO, LIMITES.visitanteMinuto),
    totalDia: numero(env.LIMITE_TOTAL_DIA, LIMITES.totalDia),
  };
  const uso = await env.LIMITES.getByName("global").consumir(visitante, limites);
  if (!uso.ok) return error(uso.motivo, 429);
  ctx.waitUntil(apuntar(env, { preguntas: 1, visitantes: uso.nuevo ? 1 : 0 }));

  // Al servidor solo llegan la pregunta y el historial recortado
  const limpio = JSON.stringify({ pregunta: cuerpo.pregunta, historial: (cuerpo.historial || []).slice(-MAX_TURNOS) });
  let respuesta;
  try {
    // Cada versión publicada usa su propio contenedor: así una pregunta nunca llega a uno encendido con la versión
    // anterior, que se apaga solo por inactividad.
    // SERVIDOR_LOCAL solo existe en pruebas locales (.dev.vars), donde no hay contenedor
    const servidor = env.SERVIDOR_LOCAL ? { fetch: (url, opciones) => fetch(url.replace("http://servidor", env.SERVIDOR_LOCAL), opciones) }
      : env.SERVIDOR.getByName(env.VERSION?.id || "principal");
    respuesta = await servidor.fetch("http://servidor/api/chat", {
      method: "POST", headers: { "content-type": "application/json" }, body: limpio, signal: AbortSignal.timeout(120000),
    });
  } catch (e) {
    console.error("fallo al llamar al servidor:", e.name);
    return error("modelo", 502);
  }
  let datos;
  try { datos = await respuesta.json(); } catch { return error("modelo", 502); }
  if (datos.uso) console.log(JSON.stringify({ evento: "pregunta", estado: respuesta.status, ...datos.uso }));
  delete datos.uso;
  if (respuesta.ok) {
    ctx.waitUntil(apuntar(env, { respondidas: 1 }));
    try {
      const voto = crypto.randomUUID();
      await env.LIMITES.getByName("global").abrirVoto(voto);
      datos.voto = voto;
    } catch (e) { console.error("fallo del voto:", e.name); }   // sin código, la página no pregunta
  }
  return json({ ...datos, restantes: uso.restantes }, respuesta.status);
}

export default {
  async fetch(request, env, ctx) {
    const { pathname } = new URL(request.url);
    if (pathname === "/api/estado" && request.method === "GET") {
      return json(activo(env)
        ? { disponible: true, max_pregunta: MAX_PREGUNTA, max_turnos: MAX_TURNOS, verificacion: env.TURNSTILE_SITEKEY }
        : { disponible: false });
    }
    if (pathname === "/api/chat" && request.method === "POST") return chat(request, env, ctx);
    if (pathname === "/api/opinion" && request.method === "POST") return opinion(request, env);
    if (pathname === "/api/uso" && request.method === "GET") return json(await env.LIMITES.getByName("uso").resumen());
    return json({ error: "no_encontrado" }, 404);
  },
};

// Todo lo que sale del contenedor pasa por aquí: solo dos destinos, y la clave de Anthropic se añade
// en este punto, de modo que el contenedor nunca la tiene.
export class Salida extends WorkerEntrypoint {
  async fetch(request) {
    const destino = new URL(request.url).hostname;
    if (!SALIDAS.includes(destino)) return new Response("destino no permitido", { status: 403 });
    if (destino !== "api.anthropic.com") return fetch(request, { redirect: "manual" });
    const conClave = new Request(request);
    conClave.headers.set("x-api-key", this.env.ANTHROPIC_API_KEY);
    return fetch(conClave, { redirect: "manual" });
  }
}

// Contenedor con servidor.py. Sin acceso a internet salvo los dos destinos de Salida.
export class Servidor extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.listo = null;
    this.arrancando = false;
    if (ctx.container?.running) ctx.blockConcurrencyWhile(() => ctx.container.setInactivityTimeout(INACTIVIDAD));
  }

  async arrancar() {
    const c = this.ctx.container;
    // Un despliegue no reemplaza el contenedor que ya está encendido: si su imagen no es la actual, se para aquí
    if (c.running && await this.ctx.storage.get("imagen") !== c.images.base) {
      await c.destroy();
      for (let i = 0; c.running && i < 40; i++) await scheduler.wait(250);
      if (c.running) throw new Error("el contenedor anterior no se para");
    }
    if (!c.running) {
      for (const destino of SALIDAS) {
        await c.interceptOutboundHttp(destino, this.ctx.exports.Salida);
        await c.interceptOutboundHttps(destino, this.ctx.exports.Salida);
      }
      await c.start({
        image: c.images.base, instance: "basic", enableInternet: false,
        env: { ATLAS_MODELO: this.env.ATLAS_MODELO, ANTHROPIC_API_KEY: "la-pone-el-worker" },
      });
      await this.ctx.storage.put("imagen", c.images.base);
      this.ctx.waitUntil(c.monitor().catch(e => console.error("el contenedor ha terminado con error:", e.exitCode)));
      await c.setInactivityTimeout(INACTIVIDAD);
    }
    for (let i = 0; i < 200; i++) {
      try {
        const r = await c.getTcpPort(PUERTO).fetch("http://servidor/api/estado", { signal: AbortSignal.timeout(1000) });
        if (r.ok) return;
      } catch { /* todavía arrancando */ }
      await scheduler.wait(250);
    }
    throw new Error("el contenedor no arranca");
  }

  async fetch(request) {
    // Mientras arranca, las preguntas que lleguen esperan al mismo arranque
    if (!this.arrancando && !this.ctx.container.running) this.listo = null;
    if (!this.listo) {
      this.arrancando = true;
      this.listo = this.arrancar().catch(e => { this.listo = null; throw e; }).finally(() => { this.arrancando = false; });
    }
    await this.listo;
    return this.ctx.container.getTcpPort(PUERTO).fetch(request);
  }
}
