"""ATLAS · web pública. Ejecutar en local: streamlit run app.py"""
import os

import streamlit as st

from tools import NOMBRES, _accidentes, generar_mapa

MAX_PREGUNTAS = 10  # por sesión, para acotar el gasto del modelo

st.set_page_config(page_title="ATLAS · Accidentes en Gipuzkoa", layout="wide")
st.title("ATLAS")
st.caption("Accident Trends and Location Analysis System · Accidentes registrados en las carreteras de Gipuzkoa, 2023-2024")
tab_mapa, tab_chat = st.tabs(["Mapa", "Pregunta a ATLAS"])

with tab_mapa:
    a = _accidentes()
    c = st.columns(5)
    color = c[0].selectbox("Color", list(NOMBRES), format_func=NOMBRES.get)
    road = c[1].selectbox("Carretera", ["Todas"] + a["road"].value_counts().index.tolist())
    causa = c[2].selectbox("Causa", ["Todas"] + sorted(a["cause"].dropna().unique()))
    anio = c[3].selectbox("Año", ["Ambos", 2023, 2024])
    minimo = c[4].number_input("Mínimo de accidentes", 1, 50, 5)
    texto, pagina = generar_mapa(int(minimo), "" if road == "Todas" else road, "" if causa == "Todas" else causa,
                                 0 if anio == "Ambos" else anio, -1, color)
    if pagina:
        st.iframe(pagina, height=620)
    else:
        st.info(texto)

with tab_chat:
    if not os.environ.get("ATLAS_MODELO"):
        st.info("El asistente no está configurado: faltan ATLAS_MODELO y la clave del proveedor. El mapa sí funciona.")
        st.stop()
    from agente import crear_agente

    agente = st.cache_resource(crear_agente)()
    chat = st.session_state.setdefault("chat", [])       # lo que se pinta
    memoria = st.session_state.setdefault("memoria", [])  # mensajes de LangChain
    for i, m in enumerate(chat):
        with st.chat_message(m["rol"]):
            st.markdown(m["texto"])
            for h in m.get("mapas", []):
                st.iframe(h, height=520)
    usadas = sum(m["rol"] == "user" for m in chat)
    p = st.chat_input("¿Hay más accidentes cuando llueve en la N-1?", max_chars=500, disabled=usadas >= MAX_PREGUNTAS)
    if usadas >= MAX_PREGUNTAS:
        st.info("Has llegado al límite de preguntas de esta sesión.")
    if p:
        with st.chat_message("user"):
            st.markdown(p)
        previos = len(memoria)
        try:
            with st.spinner("Consultando los datos…"):
                r = agente.invoke({"messages": memoria + [("user", p)]}, {"recursion_limit": 25})
        except Exception as e:
            print("ERROR del agente:", repr(e))
            st.error("No he podido completar la respuesta. Inténtalo de nuevo en un momento.")
            st.stop()
        nuevos = r["messages"][previos:]
        st.session_state.memoria = r["messages"]
        mapas = [m.artifact for m in nuevos if getattr(m, "artifact", None)]
        chat += [{"rol": "user", "texto": p}, {"rol": "assistant", "texto": r["messages"][-1].text, "mapas": mapas}]
        st.rerun()
