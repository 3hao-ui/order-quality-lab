FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    ORDERLAB_DB_PATH=/tmp/orderlab.sqlite3 \
    ORDERLAB_ENV=public-demo \
    ORDERLAB_DEMO_ALLOW_PROXY=1 \
    ORDERLAB_ENABLE_DEMO_LOGIN=1 \
    ORDERLAB_LOG_LEVEL=INFO

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir \
    -i https://mirrors.aliyun.com/pypi/simple/ \
    --trusted-host mirrors.aliyun.com \
    -r requirements.txt

COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./alembic.ini

EXPOSE 7860

CMD ["sh", "-c", "python -m app.db init && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860} --no-access-log"]
