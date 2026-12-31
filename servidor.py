"""Servidor del chat de ATLAS. En local también sirve la página de web/.
Uso: python -m uvicorn servidor:app --port 8000   (necesita ATLAS_MODELO y la clave del proveedor)

Cada pregunta tiene el coste acotado: longitud de la pregunta, historial recortado y sin respuestas de
herramientas, número de llamadas al modelo, tokens de salida (agente.py) y tiempo total.
Los límites por visitante y por día no están aquí: van en la capa que recibe las peticiones de internet.
"""
import asyncio
import logging
import os
from pathlib import Path
from typing import Annotated

from langgraph.errors import GraphRecursionError
from pydantic import BaseModel, ConfigDict, StringConstraints, ValidationError
from starlette.applications import Starlette
from starlette.responses import JSONResponse, RedirectResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

MAX_PREGUNTA = 500          # caracteres
MAX_TURNOS = 2              # intercambios anteriores que se reenvían al modelo
MAX_RESPUESTA_PREVIA = 1500  # caracteres de cada respuesta anterior que se reenvían
MAX_CUERPO = 16_000         # bytes de la petición
MAX_LLAMADAS = 5            # llamadas al modelo por pregunta
SEGUNDOS = 75               # tiempo total por pregunta
SIMULTANEAS = 4             # preguntas en curso a la vez

registro = logging.getLogger("atlas")
semaforo = asyncio.Semaphore(SIMULTANEAS)
_agente = None


class Turno(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pregunta: Annotated[str, StringConstraints(min_length=1, max_length=MAX_PREGUNTA)]
    respuesta: Annotated[str, StringConstraints(min_length=1, max_length=20_000)]


class Peticion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pregunta: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_PREGUNTA)]
    historial: list[Turno] = []


def agente():
    global _agente
    if _agente is None:
        from agente import crear_agente
        _agente = crear_agente()
    return _agente


def disponible():
    return _agente is not None or bool(os.environ.get("ATLAS_MODELO"))


def filtros_mapa(mensajes):
    """Filtros del último mapa que el agente ha generado en esta pregunta, para que la página lo dibuje."""
    con_mapa = {m.tool_call_id for m in mensajes if getattr(m, "artifact", None)}
    for m in reversed(mensajes):
        for llamada in getattr(m, "tool_calls", None) or []:
            if llamada["name"] == "mapa_puntos_calientes" and llamada["id"] in con_mapa:
                a = llamada["args"]
                try:
                    return {"vista": "tasa" if a.get("color_por") == "tasa" else "accidentes",
                            "carretera": str(a.get("carretera", ""))[:20], "causa": str(a.get("causa", ""))[:40],
                            "anio": int(a.get("anio", 0)), "lluvia": float(a.get("lluvia_min_mm", -1)),
                            "min": max(1, min(50, int(a.get("min_accidentes", 5))))}
                except (TypeError, ValueError):
                    return None
    return None


def error(codigo, mensaje, estado):
    return JSONResponse({"error": codigo, "mensaje": mensaje}, status_code=estado)


async def estado(request):
    return JSONResponse({"disponible": disponible(), "max_pregunta": MAX_PREGUNTA, "max_turnos": MAX_TURNOS})


async def chat(request):
    if not disponible():
        return error("no_disponible", "El asistente no está configurado.", 503)
    if "application/json" not in request.headers.get("content-type", ""):
        return error("peticion", "La petición no es válida.", 415)
    cuerpo = b""
    async for trozo in request.stream():
        cuerpo += trozo
        if len(cuerpo) > MAX_CUERPO:
            return error("peticion", "La petición es demasiado grande.", 413)
    try:
        p = Peticion.model_validate_json(cuerpo)
    except ValidationError:
        return error("peticion", f"La pregunta no es válida (máximo {MAX_PREGUNTA} caracteres).", 422)

    # Solo viaja el texto de los últimos turnos: ni mensajes de sistema ni respuestas de herramientas
    mensajes = []
    for t in p.historial[-MAX_TURNOS:]:
        mensajes += [("user", t.pregunta), ("assistant", t.respuesta[:MAX_RESPUESTA_PREVIA])]
    mensajes.append(("user", p.pregunta))
    previos = len(mensajes)

    if semaforo.locked():
        return error("ocupado", "Hay muchas preguntas a la vez. Inténtalo en un momento.", 503)
    async with semaforo:
        try:
            r = await asyncio.wait_for(
                agente().ainvoke({"messages": mensajes}, {"recursion_limit": 2 * MAX_LLAMADAS}), SEGUNDOS)
        except GraphRecursionError:
            return error("demasiado_amplia", "La pregunta necesita demasiados pasos. Prueba a concretarla.", 422)
        except asyncio.TimeoutError:
            return error("tiempo", "La respuesta ha tardado demasiado. Inténtalo de nuevo.", 504)
        except Exception as e:
            registro.error("fallo del agente: %s", type(e).__name__)  # sin el detalle: puede llevar datos de la petición
            return error("modelo", "No he podido completar la respuesta. Inténtalo de nuevo en un momento.", 502)

    nuevos = r["messages"][previos:]
    uso = [m.usage_metadata for m in nuevos if getattr(m, "usage_metadata", None)]
    return JSONResponse({
        "respuesta": str(nuevos[-1].text) if nuevos else "",
        "mapa": filtros_mapa(nuevos),
        "uso": {"llamadas": sum(1 for m in nuevos if m.type == "ai"),
                "entrada": sum(u.get("input_tokens", 0) for u in uso),
                "salida": sum(u.get("output_tokens", 0) for u in uso)},
    })


class Web(StaticFiles):
    """Como Cloudflare Pages: /carreteras sirve carreteras.html."""
    def lookup_path(self, path):
        r = super().lookup_path(path)
        return r if r[1] else super().lookup_path(path + ".html")


rutas = [Route("/api/estado", estado, methods=["GET"]), Route("/api/chat", chat, methods=["POST"])]
WEB = Path(__file__).parent / "web"
if WEB.is_dir():  # en local se sirve también la página; en el contenedor solo existe la API
    rutas += [Route(a, lambda r, b=b: RedirectResponse(b, 301)) for a, b in (x.split()[:2] for x in (WEB / "_redirects").read_text().splitlines())]
    rutas.append(Mount("/", Web(directory=WEB, html=True)))
app = Starlette(routes=rutas)
