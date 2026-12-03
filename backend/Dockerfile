FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
# data/ is a volume: job index, caches and the AI matching model survive restarts.
RUN useradd --create-home appuser && mkdir data && chown appuser data
USER appuser
ENV FASTEMBED_CACHE_PATH=/app/data/models PYTHONUNBUFFERED=1
# Only the web container can reach this port, so its forwarded visitor IP is trusted.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
