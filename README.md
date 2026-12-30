# ATLAS

Accident Trends and Location Analysis System. Agente de datos y mapa sobre los accidentes registrados en las
carreteras de Gipuzkoa (2023-2026). Nació en el Gipuzkoa AI Hackathon 2026 (equipo GIE Labs).

## Ponerlo en marcha

Necesitas Python 3.12 o superior (probado con 3.14) y una clave de API de Anthropic. La clave solo hace falta
para el chat: el mapa y las pruebas funcionan sin ella.

En Windows (PowerShell):

    python -m venv .venv
    .\.venv\Scripts\python -m pip install -r requirements.txt
    .\.venv\Scripts\python pruebas.py            # todas las comprobaciones deben salir OK; no usa ningún LLM
    .\.venv\Scripts\python pruebas_servidor.py   # el chat con un modelo simulado; tampoco usa ningún LLM
    $env:ATLAS_MODELO = "anthropic:claude-haiku-5-5"
    $env:ANTHROPIC_API_KEY = "tu_clave"
    .\.venv\Scripts\python -m uvicorn servidor:app --port 8000

Abre http://127.0.0.1:8000: es la misma página, con la sección «Pregunta a ATLAS». Sin las dos variables, la página
funciona igual pero sin esa sección.

En Linux o macOS:

    python -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    python pruebas.py && python pruebas_servidor.py
    export ATLAS_MODELO="anthropic:claude-haiku-5-5"
    export ANTHROPIC_API_KEY="tu_clave"
    python -m uvicorn servidor:app --port 8000

Para usar otro proveedor, instala su paquete de LangChain y cambia ATLAS_MODELO.

## Publicarlo

La página de `web/` se publica como archivos estáticos en Cloudflare Pages (`wrangler.jsonc`). Hace falta Node.js.

    npx wrangler login
    npx wrangler pages project create atlas --production-branch main
    npx wrangler pages deploy

El primer comando de `pages` solo hace falta la primera vez. La página queda en la dirección `pages.dev` que imprime
el despliegue. Para usar un subdominio propio con el DNS en otro proveedor: primero se añade en el panel de
Cloudflare (proyecto → Custom domains) y después se crea en el proveedor de DNS un registro CNAME que apunte a la
dirección `pages.dev`. `web/_headers` fija las cabeceras de seguridad.

Nunca subas la clave y ponle un límite de gasto en la consola del proveedor.

### El chat

El chat se publica aparte, en la carpeta `chat/`, y no tiene dirección pública: solo se llega a él desde la página
(`functions/api/`). Antes de pasar una pregunta al servidor comprueba el formato, una verificación antibots (Cloudflare
Turnstile) y los topes de uso: 30 preguntas por visitante y día, 5 por minuto y 2.000 al día en total (se cambian en
`chat/wrangler.jsonc`). `servidor.py` corre en un contenedor sin acceso a internet salvo a la API de Anthropic y a
Udalmap; la clave de Anthropic se añade fuera del contenedor. Con `CHAT_ACTIVO` a `"0"` el chat se apaga y el resto de la
página sigue igual. Hace falta el plan Workers Paid y Docker en marcha.

    cd chat
    npx wrangler deploy
    npx wrangler secret put ANTHROPIC_API_KEY
    npx wrangler secret put TURNSTILE_SECRET
    cd ..
    npx wrangler pages deploy

    node chat/pruebas_limites.mjs    # comprueba la lógica de los topes

## Archivos

- `servidor.py`: servidor del chat (`/api/chat`); en local sirve también `web/`. Acota el coste de cada pregunta.
- `pruebas_servidor.py`: comprueba el servidor con un modelo simulado.
- `chat/`: puerta del chat en Cloudflare (topes, verificación antibots y contenedor) y `Dockerfile` del servidor.
- `functions/api/`: pasa `/api/*` de la página a la puerta del chat.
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
- Lecturas de estaciones de Euskalmet 2023 a 2026 (Open Data Euskadi)
- Aforos de carreteras 2024, Diputación Foral de Gipuzkoa
- Tiempos por carretera: OSRM sobre OpenStreetMap (© colaboradores de OpenStreetMap)

## Licencia

- Código: licencia MIT (archivo `LICENSE`), © 2026 GIE Labs.
- Textos de la página y datos elaborados de `datos/` y `web/datos/`: Creative Commons Atribución 4.0
  (CC BY 4.0, https://creativecommons.org/licenses/by/4.0/deed.es), © 2026 GIE Labs.
- `web/leaflet/`: copia de Leaflet 1.9.4, con su propia licencia BSD de dos cláusulas (`web/leaflet/LICENSE`).
- `web/fonts/`: tipografía Archivo (Omnibus-Type), con licencia SIL Open Font License 1.1.
- Minutos al hospital (columnas `hospital`, `min_hospital`, `km_hospital` y `min_hospital_donostia` de
  `datos/tramos_indicadores.csv`, y `web/datos/tramos_minutos_hospital.csv`): se calculan con OSRM sobre OpenStreetMap
  (`2_preparar_datos.py`) y van con licencia ODbL 1.0, © colaboradores de OpenStreetMap.
- Los datos de origen conservan la licencia de cada fuente; al reutilizarlos hay que citarlas (ver «Fuentes»).

## Límites

Son accidentes registrados en la gestión de tráfico, no el total. El registro tiene dos partes: del 1 de enero de
2023 al 11 de diciembre de 2024 y del 29 de agosto de 2025 al 29 de diciembre de 2026 (`PERIODOS` en `tools.py`); entre
una y otra la fuente no tiene incidencias de ningún tipo. Dentro de esos periodos tampoco registró nada del 11 al 23 de
octubre de 2023, del 4 al 20 de junio de 2024 ni del 17 al 20 de enero de 2026 (`HUECOS`). Esos días no cuentan: el
periodo son 1.165 días observados. El tráfico (IMD) es el de 2024 para todo el periodo. En el registro no figura ninguna incidencia de
la AP-8, la GI-20, la A-15 ni la GI-11. No hay datos de víctimas ni de gravedad; `incidenceLevel` es el estado del
tráfico. Se retiran nueve registros repetidos (mismo instante, lugar, tipo y sentido). La relación con la
lluvia es una asociación, no una causa. La comparación de cada tramo con las «vías con tráfico parecido» usa como
referencia la tasa conjunta de los tramos del mismo tercil de IMD, calculada solo con kilómetros que tienen algún
accidente; con más de cien tramos, algunos salen por encima o por debajo por azar. Los tiempos al hospital son de turismo sin tráfico, no de ambulancia.
La tasa por vehículo-km solo se calcula en tramos con 5 o más accidentes, va con su IC95 y no se calcula con
filtro de lluvia, porque la IMD es una media anual.
