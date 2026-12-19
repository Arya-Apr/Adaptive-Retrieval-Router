FROM python:3.12-slim
WORKDIR /app
# CPU-only PyTorch first: the default PyPI wheel drags in ~2 GB of CUDA libraries the retriever never uses.
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir . --extra-index-url https://download.pytorch.org/whl/cpu
# The embedding and reranking models download on first start (about 150 MB); compose keeps them in a volume.
ENV HF_HOME=/cache/hf
# Run as a non-root user. /app holds the SQLite index the API builds at startup; /cache/hf holds the downloaded models. Creating and
# chown-ing the cache here also makes a fresh compose volume mounted there writable (an old root-owned volume needs `docker compose down -v`).
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin atlas && mkdir -p /cache/hf /app/.arr && chown -R atlas /app /cache
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=180s --retries=6 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"
CMD ["uvicorn", "adaptive_router.main:app", "--host", "0.0.0.0", "--port", "8000"]
