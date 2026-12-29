# API de medición (api.py). La app de Streamlit no va aquí.
FROM python:3.13-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements-api.txt ./
RUN pip install --no-cache-dir -r requirements-api.txt
COPY api.py calculo.py ./
RUN useradd --no-create-home api
USER api
# Con esto la API no arranca si falta API_CLAVE
ENV API_PUBLICADA=1 PORT=8080
CMD ["sh", "-c", "exec uvicorn api:app --host 0.0.0.0 --port $PORT --no-server-header"]
