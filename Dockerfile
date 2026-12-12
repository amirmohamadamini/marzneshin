FROM python:3.12-alpine3.25

ENV PYTHONUNBUFFERED=1

RUN apk upgrade --no-cache

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --only-binary=:all: -r /app/requirements.txt

COPY . /app

CMD ["sh", "-c", "alembic upgrade head && python3 main.py"]
