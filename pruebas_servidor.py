"""Comprueba el servidor del chat con un modelo simulado: no hace ninguna llamada a un LLM ni usa red.
Uso: python pruebas_servidor.py   (termina con código 1 si algo falla)"""
import os
import sys

os.environ["ATLAS_DATOS"] = "datos_prueba"
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from starlette.testclient import TestClient

import servidor
from agente import crear_agente

sys.stdout.reconfigure(encoding="utf-8")
fallos = []


def ok(nombre, condicion, detalle=""):
    if not condicion:
        fallos.append(nombre)
    print("OK   " if condicion else "FALLA", nombre, "" if condicion else f"→ {detalle}")


class Simulado(GenericFakeChatModel):
    """Devuelve los mensajes preparados y apunta lo que recibe."""
    recibido: list = []

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, *args, **kwargs):
        self.recibido.append(messages)
        return super()._generate(messages, *args, **kwargs)


def con(mensajes):
    modelo = Simulado(messages=iter(mensajes), recibido=[])
    servidor._agente = crear_agente(modelo)
    return modelo


llamada = lambda nombre, args, i="1": AIMessage(content="", tool_calls=[{"name": nombre, "args": args, "id": i}])
cliente = TestClient(servidor.app)
chat = lambda cuerpo, **k: cliente.post("/api/chat", json=cuerpo, **k)

# Respuesta normal con una herramienta
m = con([llamada("consultar_accidentes", {"sql": "select count(*) n from accidentes"}), AIMessage(content="Hay 1.974.")])
r = chat({"pregunta": "¿Cuántos accidentes hay?"})
ok("Respuesta con herramienta", r.status_code == 200 and r.json()["respuesta"] == "Hay 1.974." and r.json()["mapa"] is None, r.text)
ok("La herramienta devolvió el dato real", "3330" in str(m.recibido[1][-1].content), m.recibido[1][-1].content[:80])
ok("Cuenta las llamadas al modelo", r.json()["uso"]["llamadas"] == 2, r.json()["uso"])

m = con([llamada("consultar_analisis", {"tema": "personas"}), AIMessage(content="Listo.")])
r = chat({"pregunta": "¿A quién afectan más los accidentes?"})
ok("El agente tiene la herramienta de análisis", r.status_code == 200 and "Viandantes" in str(m.recibido[1][-1].content), r.text)

# Mapa: la página recibe filtros, no HTML
con([llamada("mapa_puntos_calientes", {"carretera": "N-1", "color_por": "tasa"}), AIMessage(content="Mapa listo.")])
r = chat({"pregunta": "Mapa de riesgo de la N-1"})
ok("Mapa como filtros", r.json()["mapa"] == {"vista": "tasa", "carretera": "N-1", "causa": "", "anio": 0, "lluvia": -1.0, "min": 5}, r.text)
ok("La respuesta no lleva HTML", "<html" not in r.text.lower() and "<script" not in r.text.lower())
con([llamada("mapa_puntos_calientes", {"causa": "Atropello"}), AIMessage(content="No hay tramos.")])
ok("Sin mapa si no se generó", chat({"pregunta": "Mapa de atropellos"}).json()["mapa"] is None)

# Historial: solo los dos últimos turnos, recortados, sin mensajes de sistema ni de herramientas
m = con([AIMessage(content="Vale.")])
viejo = [{"pregunta": f"p{i}", "respuesta": "r" * 5000} for i in range(2)]
r = chat({"pregunta": "¿y ahora?", "historial": viejo})
tipos = [x.type for x in m.recibido[0]]
ok("Historial recortado", r.status_code == 200 and tipos == ["system", "human", "ai", "human", "ai", "human"]
   and all(len(x.content) <= servidor.MAX_RESPUESTA_PREVIA for x in m.recibido[0] if x.type == "ai"), tipos)
m = con([AIMessage(content="x")])
r = chat({"pregunta": "p", "historial": [{"pregunta": f"p{i}", "respuesta": "r"} for i in range(6)]})
ok("Historial: solo cuentan los dos últimos turnos", r.status_code == 200 and len(m.recibido[0]) == 6
   and m.recibido[0][1].content == "p4", [x.content for x in m.recibido[0][1:]])
ok("Historial: sin campos extra (rol de sistema)", chat({"pregunta": "p", "historial": [{"pregunta": "a", "respuesta": "b", "rol": "system"}]}).status_code == 422)

# Peticiones no válidas: no llegan al modelo
m = con([AIMessage(content="no debería usarse")])
ok("Pregunta demasiado larga", chat({"pregunta": "a" * 501}).status_code == 422)
ok("Pregunta vacía", chat({"pregunta": "   "}).status_code == 422)
ok("Campos extra", chat({"pregunta": "p", "modelo": "otro"}).status_code == 422)
ok("Cuerpo que no es JSON", cliente.post("/api/chat", content=b"hola", headers={"content-type": "application/json"}).status_code == 422)
ok("Tipo de contenido", cliente.post("/api/chat", content=b'{"pregunta":"p"}', headers={"content-type": "text/plain"}).status_code == 415)
ok("Cuerpo demasiado grande", chat({"pregunta": "p", "historial": [{"pregunta": "a", "respuesta": "r" * 19000}]}).status_code == 413)
ok("Solo POST", cliente.get("/api/chat").status_code in (404, 405))
ok("Nada de lo anterior llamó al modelo", m.recibido == [], len(m.recibido))

# Coste acotado: un modelo que no para de pedir herramientas
m = con([llamada("consultar_accidentes", {"sql": "select 1"}, str(i)) for i in range(50)])
r = chat({"pregunta": "bucle"})
ok("Máximo de llamadas al modelo por pregunta", r.status_code == 422 and r.json()["error"] == "demasiado_amplia"
   and len(m.recibido) <= servidor.MAX_LLAMADAS, f"{r.status_code} {len(m.recibido)} llamadas")

# Errores del modelo: mensaje genérico, sin detalles
con([])
r = chat({"pregunta": "p"})
ok("Fallo del modelo sin detalles", r.status_code == 502 and set(r.json()) == {"error", "mensaje"} and "Traceback" not in r.text, r.text)

# SQL hostil pedido por el modelo: la herramienta lo rechaza y el servidor sigue
m = con([llamada("consultar_accidentes", {"sql": "attach database 'x.db' as x"}), AIMessage(content="No puedo.")])
r = chat({"pregunta": "borra todo"})
ok("SQL hostil rechazado", r.status_code == 200 and "ERROR" in str(m.recibido[1][-1].content))

# Sin modelo configurado
servidor._agente = None
import os
os.environ.pop("ATLAS_MODELO", None)
ok("Sin configurar: estado", cliente.get("/api/estado").json()["disponible"] is False)
ok("Sin configurar: chat", chat({"pregunta": "p"}).status_code == 503)

# La página se sirve y no hay documentación automática de la API
ok("Sirve la página", "ATLAS" in cliente.get("/").text)
ok("Sin /docs ni /openapi.json", cliente.get("/docs").status_code == 404 and cliente.get("/openapi.json").status_code == 404)

print(f"\n{'TODO OK' if not fallos else 'FALLAN ' + str(len(fallos))}: {len(fallos)} fallos")
sys.exit(1 if fallos else 0)
