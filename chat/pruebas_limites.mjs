// Comprueba la lógica de los topes (chat/src/limites.js) sin Cloudflare. Uso: node chat/pruebas_limites.mjs
import { readFileSync, writeFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

// limites.js importa "cloudflare:workers", que no existe en Node: se sustituye por una clase vacía
const origen = readFileSync(new URL("./src/limites.js", import.meta.url), "utf8")
  .replace('import { DurableObject } from "cloudflare:workers";', "class DurableObject {}");
const copia = join(mkdtempSync(join(tmpdir(), "atlas-")), "limites.mjs");
writeFileSync(copia, origen);
const { decidir, claveVisitante, LIMITES, Limites } = await import(pathToFileURL(copia));

let fallos = 0;
const ok = (nombre, condicion, detalle = "") => { if (!condicion) fallos++; console.log(condicion ? "OK   " : "FALLA", nombre, condicion ? "" : detalle); };
const t0 = Date.UTC(2027, 0, 15, 10, 0, 0);
const simular = (n, pasoMs, limites = LIMITES, v, t, inicio = t0) => {
  const res = [];
  for (let i = 0; i < n; i++) { const r = decidir(v, t, inicio + i * pasoMs, limites); v = r.visitante; t = r.total; res.push(r); }
  return { res, v, t };
};

ok("Valores por defecto: 30 al día, 5 por minuto, 2.000 en total", LIMITES.visitanteDia === 30 && LIMITES.visitanteMinuto === 5 && LIMITES.totalDia === 2000);
let s = simular(7, 1000);
ok("Por minuto: pasan 5 y la 6.ª se rechaza", s.res.filter(r => r.ok).length === 5 && s.res[5].motivo === "limite_minuto");
ok("Una pregunta rechazada no cuenta", s.v.n === 5 && s.t.n === 5);
ok("Al minuto siguiente vuelve a pasar", decidir(s.v, s.t, t0 + 61000).ok);
s = simular(40, 20000);
ok("Por día: pasan 30 y la 31.ª se rechaza", s.res.filter(r => r.ok).length === 30 && s.res[30].motivo === "limite_visitante", s.res.filter(r => r.ok).length);
ok("Quedan 0 al llegar al tope", s.res[29].restantes === 0 && s.res[0].restantes === 29);
ok("Al día siguiente el contador empieza de cero", decidir(s.v, s.t, t0 + 86400000).ok && decidir(s.v, s.t, t0 + 86400000).total.n === 1);
const lleno = { dia: "2027-01-15", n: 2000 };
ok("Tope diario global: otro visitante tampoco pasa", decidir(undefined, lleno, t0).motivo === "limite_diario");
ok("El tope global manda sobre el del visitante en 'restantes'", decidir(undefined, { dia: "2027-01-15", n: 1998 }, t0).restantes === 1);
ok("Límites configurables", simular(3, 1000, { visitanteDia: 2, visitanteMinuto: 5, totalDia: 10 }).res[2].motivo === "limite_visitante");
ok("Tope 0 cierra el chat", decidir(undefined, undefined, t0, { visitanteDia: 30, visitanteMinuto: 5, totalDia: 0 }).motivo === "limite_diario");
ok("IPv6: mismo prefijo /64, mismo visitante", claveVisitante("2A02:9130:85a1:1f00:aaaa:bbbb:cccc:dddd") === claveVisitante("2a02:9130:85a1:1f00:1:2:3:4"));
ok("IPv6: prefijos distintos, visitantes distintos", claveVisitante("2a02:9130:85a1:1f00::1") !== claveVisitante("2a02:9130:85a1:1f01::1"));
ok("IPv4 completa", claveVisitante(" 80.26.245.197 ") === "80.26.245.197");
// Recuento y votos, con un almacén en memoria como el de Cloudflare
const almacen = () => {
  const m = new Map();
  const kv = { get: k => structuredClone(m.get(k)), put: (k, v) => { m.set(k, structuredClone(v)); }, delete: k => m.delete(k),
               list: ({ prefix }) => [...m].filter(([k]) => k.startsWith(prefix)).sort() };
  return { m, ctx: { storage: { kv, deleteAll: () => m.clear() } } };
};
const nuevo = () => { const a = almacen(), l = new Limites(); l.ctx = a.ctx; l.m = a.m; return l; };
const global = nuevo(), uso = nuevo();
ok("Visitante nuevo solo la primera vez del día", global.consumir("a", LIMITES).nuevo && !global.consumir("a", LIMITES).nuevo && global.consumir("b", LIMITES).nuevo);
global.abrirVoto("x");
ok("Cada código de voto vale una vez", global.gastarVoto("x") === true && global.gastarVoto("x") === false && global.gastarVoto("inventado") === false);
global.abrirVoto("y"); global.m.set("total", { dia: "2020-01-01", n: 5 }); global.consumir("a", LIMITES);
ok("Al cambiar de día caducan los votos y vuelve a contar el visitante", global.gastarVoto("y") === false);
uso.apuntar({ preguntas: 1, visitantes: 1 }); uso.apuntar({ respondidas: 1 }); uso.apuntar({ si: 1 }); uso.m.set("d:2027-01-01", { visitantes: 2, preguntas: 3, respondidas: 3, si: 0, no: 1 });
const r = uso.resumen();
ok("El recuento suma por días", r.dias.length === 2 && JSON.stringify(r.total) === JSON.stringify({ visitantes: 3, preguntas: 4, respondidas: 4, si: 1, no: 1 }), JSON.stringify(r));
ok("El recuento solo guarda totales", [...uso.m].every(([k, v]) => /^d:\d{4}-\d\d-\d\d$/.test(k) && Object.values(v).every(Number.isInteger)));
console.log(`\n${fallos ? "FALLAN " + fallos : "TODO OK"}: ${fallos} fallos`);
process.exit(fallos ? 1 : 0);
