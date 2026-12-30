# ATLAS

Accident Trends and Location Analysis System. Agente de datos y mapa sobre los accidentes registrados en las
carreteras de Gipuzkoa (2023-2024). Nació en el Gipuzkoa AI Hackathon 2026 (equipo GIE Labs).

## Ponerlo en marcha

Necesitas Python 3.12 o superior y una clave de API de OpenAI (solo para el chat; el mapa funciona sin ella).

    python -m venv .venv
    source .venv/bin/activate          # Windows: .venv\Scripts\activate
    pip install -r requirements.txt
    python pruebas.py                  # las 18 comprobaciones deben salir OK

Variables de entorno (Linux/macOS; en PowerShell, `$env:NOMBRE="valor"`):

    export ATLAS_MODELO="openai:gpt-5.6-luna"
    export OPENAI_API_KEY="tu_clave"
    streamlit run app.py

Para usar otro proveedor, instala su paquete de LangChain y cambia ATLAS_MODELO.

## Publicarlo

1. Sube esta carpeta a un repositorio de GitHub. Nunca subas la clave.
2. En Streamlit Community Cloud, crea una app con `app.py` como archivo principal.
3. En Secrets, añade ATLAS_MODELO y OPENAI_API_KEY como claves de primer nivel (formato TOML).
4. Pon un límite de gasto a la clave. La web limita a 10 preguntas por sesión, pero no por persona.

## Archivos

- `app.py`: la web (mapa y chat).
- `agente.py`: prompt y modelo.
- `tools.py`: las siete herramientas.
- `datos/`: los tres CSV que usa la app, ya generados.
- `1_descargar_accidentes.py` y `2_preparar_datos.py`: regeneran `datos/` desde las fuentes, sin claves.
- `pruebas.py`: compara los resultados con las cifras validadas en el hackathon.

## Fuentes

- Incidencias de tráfico: https://api.euskadi.eus/traffic/v1.0/incidences
- Udalmap: https://api.euskadi.eus/udalmap/indicators
- Lecturas de estaciones de Euskalmet 2023 y 2024 (Open Data Euskadi)
- Aforos de carreteras 2024, Diputación Foral de Gipuzkoa
- Tiempos por carretera: OSRM sobre OpenStreetMap (© colaboradores de OpenStreetMap)

## Límites

Son accidentes registrados en la gestión de tráfico, no el total; 2024 termina el 11 de diciembre. La relación con la
lluvia es una asociación, no una causa. Los tiempos al hospital son de turismo sin tráfico, no de ambulancia.
