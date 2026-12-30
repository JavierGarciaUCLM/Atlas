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
- `web/`: página estática (mapa, tablas, metodología y descargas). No necesita servidor propio ni LLM;
  consulta Udalmap en vivo desde el navegador. Para verla en local:
  `python -m http.server 8766 --directory web` y abre http://127.0.0.1:8766
- `3_generar_web.py`: genera `web/datos.json` y copia los CSV descargables a `web/datos/`. Ejecútalo si cambia `datos/`.
- `pruebas_web.mjs`: lo usa `pruebas.py` (con Node) para comprobar que la página calcula lo mismo que `tools.py`.
- `pruebas.py`: compara los resultados con las cifras validadas en el hackathon y termina con código 1 si algo falla.

## Fuentes

- Incidencias de tráfico: https://api.euskadi.eus/traffic/v1.0/incidences
- Udalmap: https://api.euskadi.eus/udalmap/indicators
- Lecturas de estaciones de Euskalmet 2023 y 2024 (Open Data Euskadi)
- Aforos de carreteras 2024, Diputación Foral de Gipuzkoa
- Tiempos por carretera: OSRM sobre OpenStreetMap (© colaboradores de OpenStreetMap)

## Licencia

- Código: licencia MIT (archivo `LICENSE`), © 2026 GIE Labs.
- Textos de la página y datos elaborados de `datos/` y `web/datos/`: Creative Commons Atribución 4.0
  (CC BY 4.0, https://creativecommons.org/licenses/by/4.0/deed.es), © 2026 GIE Labs.
- `web/leaflet/`: copia de Leaflet 1.9.4, con su propia licencia BSD de dos cláusulas (`web/leaflet/LICENSE`).
- Los datos de origen conservan la licencia de cada fuente; al reutilizarlos hay que citarlas (ver «Fuentes»).

## Límites

Son accidentes registrados en la gestión de tráfico, no el total; 2024 termina el 11 de diciembre. La relación con la
lluvia es una asociación, no una causa. Los tiempos al hospital son de turismo sin tráfico, no de ambulancia.
La tasa por vehículo-km solo se calcula en tramos con 5 o más accidentes, va con su IC95 y no se calcula con
filtro de lluvia, porque la IMD es una media anual.
