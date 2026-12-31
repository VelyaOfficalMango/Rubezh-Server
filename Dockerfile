# Rubezh.io Online Server — production image
# Python 3.12 + FastAPI + uvicorn (websockets)
# Вся структура плоская: все файлы проекта в одной папке.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    RUBEZH_HOST=0.0.0.0 \
    RUBEZH_PORT=8000

WORKDIR /app

# зависимости отдельным слоем — кэшируется
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

# код сервера, клиент и конфиг игры
COPY *.py game_config.json index.html /app/

# непривилегированный пользователь
RUN useradd -r -u 10001 rubezh \
    && chown -R rubezh:rubezh /app
USER rubezh

ENV RUBEZH_CLIENT_DIR=/app/index.html

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3).status == 200 else 1)"

CMD ["python", "run.py"]
