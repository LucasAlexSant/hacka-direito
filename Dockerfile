# syntax=docker/dockerfile:1
# Imagem da API com a interface compilada. A API serve o frontend em `/` e o Swagger em `/docs`.
# Um processo só: as tarefas em segundo plano são threads do processo (ver backend/app/jobs.py).

FROM node:22-alpine AS web
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS api
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    LEXGRAPH_DB=/app/state/lexgraph.sqlite
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/ backend/
COPY data/fixtures/ data/fixtures/
COPY --from=web /src/frontend/dist frontend/dist
# O Swagger local é servido do pacote swagger-ui-dist, que fica em node_modules.
COPY --from=web /src/frontend/node_modules/swagger-ui-dist frontend/node_modules/swagger-ui-dist
RUN groupadd --system lexgraph \
    && useradd --system --gid lexgraph --home /app lexgraph \
    && mkdir -p /app/state /app/.duckdb \
    && chown -R lexgraph:lexgraph /app/state /app/.duckdb
USER lexgraph
# Extensão de busca BM25 do DuckDB baixada no build, para o acervo (montado só leitura) não depender da rede ao abrir.
ENV HOME=/app
RUN python -c "import duckdb; duckdb.sql('INSTALL fts')"
VOLUME ["/app/state"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"
CMD ["python", "-m", "uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
