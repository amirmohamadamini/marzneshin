FROM cgr.dev/chainguard/wolfi-base@sha256:bfabb3bc945076de490603cd5bd0592c5cc1ae32b5f98450816754a08bd0ab3b

ENV PYTHONUNBUFFERED=1

RUN apk upgrade --no-cache \
    && apk add --no-cache 'python-3.15>=3.15.3_git20261211-r0' py3.15-pip tzdata sqlite-libs \
    && python3.15 -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --only-binary=:all: -r /app/requirements.txt

COPY . /app

CMD ["sh", "-c", "alembic upgrade head && python3 main.py"]
