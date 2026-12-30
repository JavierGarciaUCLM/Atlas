// Topes de uso del chat. Lógica pura (se prueba con Node) y el Durable Object que la guarda.
import { DurableObject } from "cloudflare:workers";

export const LIMITES = { visitanteDia: 30, visitanteMinuto: 5, totalDia: 2000 };

// visitante: {dia, n, minuto, enMinuto} o undefined; total: {dia, n} o undefined; ahora: milisegundos
export function decidir(visitante, total, ahora, limites = LIMITES) {
  const dia = new Date(ahora).toISOString().slice(0, 10);
  const minuto = Math.floor(ahora / 60000);
  const v = visitante && visitante.dia === dia ? { ...visitante } : { dia, n: 0, minuto, enMinuto: 0 };
  const t = total && total.dia === dia ? { ...total } : { dia, n: 0 };
  if (v.minuto !== minuto) { v.minuto = minuto; v.enMinuto = 0; }
  let motivo = null;
  if (t.n >= limites.totalDia) motivo = "limite_diario";
  else if (v.n >= limites.visitanteDia) motivo = "limite_visitante";
  else if (v.enMinuto >= limites.visitanteMinuto) motivo = "limite_minuto";
  if (!motivo) { v.n++; v.enMinuto++; t.n++; }
  return { ok: !motivo, motivo, visitante: v, total: t,
           restantes: Math.max(0, Math.min(limites.visitanteDia - v.n, limites.totalDia - t.n)) };
}

// Un visitante es una IP; en IPv6 se usa el prefijo /64 para que rotar direcciones no salte el tope
export function claveVisitante(ip) {
  const limpia = String(ip || "").trim().toLowerCase();
  return limpia.includes(":") ? limpia.split(":").slice(0, 4).join(":") : limpia;
}

export class Limites extends DurableObject {
  // clave: huella del visitante (nunca la IP en claro). Devuelve {ok, motivo, restantes}
  consumir(clave, limites) {
    const kv = this.ctx.storage.kv;
    const total = kv.get("total");
    const dia = new Date().toISOString().slice(0, 10);
    if (total && total.dia !== dia) this.ctx.storage.deleteAll();  // día nuevo: se borra todo lo anterior
    const r = decidir(kv.get("v:" + clave), kv.get("total"), Date.now(), limites);
    if (r.ok) { kv.put("v:" + clave, r.visitante); kv.put("total", r.total); }
    return { ok: r.ok, motivo: r.motivo, restantes: r.restantes };
  }

  consultar() {
    const total = this.ctx.storage.kv.get("total");
    const dia = new Date().toISOString().slice(0, 10);
    return { dia, preguntas: total && total.dia === dia ? total.n : 0 };
  }
}
