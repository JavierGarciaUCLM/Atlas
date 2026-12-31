// Topes de uso del chat y recuento diario. Lógica pura (se prueba con Node) y el Durable Object que la guarda.
import { DurableObject } from "cloudflare:workers";

const VACIO = { visitantes: 0, preguntas: 0, respondidas: 0, si: 0, no: 0 };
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
    const previo = kv.get("v:" + clave);
    const r = decidir(previo, kv.get("total"), Date.now(), limites);
    if (r.ok) { kv.put("v:" + clave, r.visitante); kv.put("total", r.total); }
    return { ok: r.ok, motivo: r.motivo, restantes: r.restantes, nuevo: r.ok && previo?.dia !== dia };
  }

  // Código de un solo uso para valorar una respuesta. Se borra al usarlo o al cambiar de día.
  abrirVoto(codigo) { this.ctx.storage.kv.put("r:" + codigo, 1); }

  gastarVoto(codigo) { return this.ctx.storage.kv.delete("r:" + codigo); }

  // Recuento por día, en un objeto aparte («uso») que no se borra. Solo totales: ni preguntas ni visitantes.
  apuntar(suma) {
    const kv = this.ctx.storage.kv, clave = "d:" + new Date().toISOString().slice(0, 10);
    const d = kv.get(clave) || { ...VACIO };
    for (const k of Object.keys(VACIO)) d[k] += suma[k] || 0;
    kv.put(clave, d);
  }

  resumen() {
    const dias = [...this.ctx.storage.kv.list({ prefix: "d:" })].map(([k, d]) => ({ dia: k.slice(2), ...d }));
    const total = { ...VACIO };
    for (const d of dias) for (const k of Object.keys(VACIO)) total[k] += d[k];
    return { total, dias };
  }

  consultar() {
    const total = this.ctx.storage.kv.get("total");
    const dia = new Date().toISOString().slice(0, 10);
    return { dia, preguntas: total && total.dia === dia ? total.n : 0 };
  }
}
