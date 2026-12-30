// Pasa /api/* de la página a la puerta del chat (enlace de servicio CHAT) junto con la IP del visitante.
export async function onRequest({ request, env }) {
  if (!env.CHAT) {
    return new Response(JSON.stringify({ disponible: false }), { status: 503, headers: { "content-type": "application/json" } });
  }
  const cabeceras = new Headers(request.headers);
  cabeceras.set("x-atlas-ip", request.headers.get("cf-connecting-ip") || "");
  return env.CHAT.fetch(new Request(request, { headers: cabeceras }));
}
