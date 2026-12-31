# Servidor del chat de ATLAS (servidor.py) para el contenedor de Cloudflare. No incluye la página ni ninguna clave.
FROM python:3.14-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --system --no-create-home atlas
COPY agente.py analisis.py servidor.py tools.py ./
COPY datos ./datos
USER atlas
EXPOSE 8000
# Cloudflare inspecciona el tráfico de salida con su propio certificado: se añade a los de confianza al arrancar.
CMD ["sh", "-c", "CA=/etc/cloudflare/certs/cloudflare-containers-ca.crt; if [ -f $CA ]; then cat $(python -c 'import certifi; print(certifi.where())') $CA > /tmp/ca.pem && export SSL_CERT_FILE=/tmp/ca.pem REQUESTS_CA_BUNDLE=/tmp/ca.pem; fi; exec python -m uvicorn servidor:app --host 0.0.0.0 --port 8000 --no-access-log"]
