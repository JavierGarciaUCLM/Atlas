// Comprueba, con un contenedor simulado, que un despliegue nuevo reemplaza el contenedor encendido.
// Uso: node chat/pruebas_contenedor.mjs
import { register } from "node:module";

const falso = "export class DurableObject { constructor(ctx, env) { this.ctx = ctx; this.env = env; } } export class WorkerEntrypoint {}";
register("data:text/javascript," + encodeURIComponent(`export async function resolve(n, c, sig) {
  return n === "cloudflare:workers" ? { url: ${JSON.stringify("data:text/javascript," + encodeURIComponent(falso))}, shortCircuit: true } : sig(n, c); }`));
globalThis.scheduler = { wait: async () => {} };
const { Servidor } = await import("./src/index.js");

let fallos = 0;
const ok = (nombre, bien) => { console.log(bien ? "OK   " : "FALLA", nombre); if (!bien) fallos++; };

function mundo(encendido, guardada, actual) {
  const m = { eventos: [], datos: new Map(guardada ? [["imagen", guardada]] : []) };
  const c = {
    running: encendido, images: { base: actual },
    async destroy() { m.eventos.push("parar"); c.running = false; },
    async start({ image }) { m.eventos.push("arrancar " + image); c.running = true; },
    async interceptOutboundHttp() {}, async interceptOutboundHttps() {}, async setInactivityTimeout() {},
    monitor: () => new Promise(() => {}), getTcpPort: () => ({ fetch: async () => new Response("bien") }),
  };
  m.ctx = { container: c, exports: {}, waitUntil() {}, blockConcurrencyWhile: f => f(),
    storage: { get: async k => m.datos.get(k), put: async (k, v) => { m.datos.set(k, v); } } };
  return m;
}
async function caso(nombre, m, esperado) {
  const s = new Servidor(m.ctx, {});
  const r = await Promise.all([1, 2, 3].map(() => s.fetch(new Request("http://servidor/api/chat"))));   // tres a la vez
  ok(nombre, JSON.stringify(m.eventos) === JSON.stringify(esperado) && r.every(x => x.ok));
}
await caso("Apagado: arranca una sola vez", mundo(false, null, "B"), ["arrancar B"]);
await caso("Encendido con la imagen actual: no se toca", mundo(true, "B", "B"), []);
await caso("Encendido con la imagen anterior: se reemplaza", mundo(true, "A", "B"), ["parar", "arrancar B"]);
await caso("Encendido antes de guardar la imagen: se reemplaza", mundo(true, null, "B"), ["parar", "arrancar B"]);
const m = mundo(false, null, "B");
await caso("Guarda la imagen al arrancar", m, ["arrancar B"]);
ok("Imagen guardada", m.datos.get("imagen") === "B");
{
  const f = mundo(false, null, "B"), s = new Servidor(f.ctx, {}), pide = () => s.fetch(new Request("http://servidor/"));
  await pide(); f.ctx.container.running = false; await pide();
  ok("Se apaga por inactividad: vuelve a arrancar", f.eventos.length === 2);
  const g = mundo(false, null, "B"), bueno = g.ctx.container.start, t = new Servidor(g.ctx, {});
  g.ctx.container.start = async () => { throw new Error("fallo"); };
  const primero = await t.fetch(new Request("http://servidor/")).catch(() => "error");
  g.ctx.container.start = bueno;
  ok("Si un arranque falla, el siguiente lo reintenta", primero === "error" && (await t.fetch(new Request("http://servidor/"))).ok);
}
console.log(fallos ? `FALLAN ${fallos}` : "TODO OK: 0 fallos");
process.exit(fallos ? 1 : 0);
