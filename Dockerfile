FROM python:3.15-alpine3.25@sha256:13776e2caf0d34b5e76aedb7cec8682d4912b694e2cfda15ec7391124c1d211b

ENV PYTHONUNBUFFERED=1

RUN apk upgrade --no-cache \
    && apk add --no-cache tzdata sqlite-libs \
    && python3.15 -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --only-binary=:all: -r /app/requirements.txt

COPY . /app

CMD ["sh", "-c", "alembic upgrade head && python3 main.py"]
