# ATLAS

Accident Trends and Location Analysis System. Agente de datos y mapa sobre los accidentes registrados en las
carreteras de Gipuzkoa (2023-2024). Nació en el Gipuzkoa AI Hackathon 2026 (equipo GIE Labs).

## Ponerlo en marcha

Necesitas Python 3.12 o superior (probado con 3.14) y una clave de API de Anthropic. La clave solo hace falta
para el chat: el mapa y las pruebas funcionan sin ella.

En Windows (PowerShell):

    python -m venv .venv
    .\.venv\Scripts\python -m pip install -r requirements.txt
    .\.venv\Scripts\python pruebas.py          # todas las comprobaciones deben salir OK; no usa ningún LLM
    $env:ATLAS_MODELO = "anthropic:claude-haiku-5-5"
    $env:ANTHROPIC_API_KEY = "tu_clave"
    .\.venv\Scripts\python -m streamlit run app.py

En Linux o macOS:

    python -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    python pruebas.py
    export ATLAS_MODELO="anthropic:claude-haiku-5-5"
    export ANTHROPIC_API_KEY="tu_clave"
    streamlit run app.py

Para usar otro proveedor, instala su paquete de LangChain y cambia ATLAS_MODELO.

## Publicarlo

1. Sube esta carpeta a un repositorio de GitHub. Nunca subas la clave.
2. En Streamlit Community Cloud, crea una app con `app.py` como archivo principal.
3. En Secrets, añade ATLAS_MODELO y ANTHROPIC_API_KEY como claves de primer nivel (formato TOML).
4. Pon un límite de gasto a la clave. La web limita a 10 preguntas por sesión, pero no por persona.

## Archivos

- `app.py`: la web (mapa y chat).
- `agente.py`: prompt y modelo.
- `tools.py`: las siete herramientas.
- `datos/`: los tres CSV que usa la app, ya generados.
- `1_descargar_accidentes.py` y `2_preparar_datos.py`: regeneran `datos/` desde las fuentes, sin claves.
- `pruebas.py`: compara los resultados con las cifras validadas en el hackathon y termina con código 1 si algo falla.

## Fuentes

- Incidencias de tráfico: https://api.euskadi.eus/traffic/v1.0/incidences
- Udalmap: https://api.euskadi.eus/udalmap/indicators
- Lecturas de estaciones de Euskalmet 2023 y 2024 (Open Data Euskadi)
- Aforos de carreteras 2024, Diputación Foral de Gipuzkoa
- Tiempos por carretera: OSRM sobre OpenStreetMap (© colaboradores de OpenStreetMap)

## Límites

Son accidentes registrados en la gestión de tráfico, no el total; 2024 termina el 11 de diciembre. La relación con la
lluvia es una asociación, no una causa. Los tiempos al hospital son de turismo sin tráfico, no de ambulancia.
La tasa por vehículo-km solo se calcula en tramos con 5 o más accidentes, va con su IC95 y no se calcula con
filtro de lluvia, porque la IMD es una media anual.
