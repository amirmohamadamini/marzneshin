FROM alpine:3.25@sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e AS dependencies

# Use the same interpreter for wheel installation and the runtime.
RUN apk add --no-cache python3 py3-pip \
    && python3 -m venv --without-pip /opt/venv
COPY requirements.txt /requirements.txt
RUN pip --python /opt/venv install --no-cache-dir --only-binary=:all: -r /requirements.txt

# Only install the runtime dependencies. Keep the apk inventory for scanning.
RUN apk --root /runtime --initdb --no-cache --keys-dir /etc/apk/keys \
        --repositories-file /etc/apk/repositories add \
        alpine-release alpine-baselayout-data ca-certificates-bundle coreutils-env python3 tzdata \
    && mkdir -p /runtime/tmp && chmod 1777 /runtime/tmp

FROM scratch AS run-backend
COPY --from=dependencies /runtime/ /
COPY --from=dependencies /opt/venv /opt/venv
ENV PYTHONUNBUFFERED=1 PATH="/opt/venv/bin:/usr/bin:/bin"
WORKDIR /app
COPY . /app

CMD ["python", "-c", "import os, subprocess; subprocess.run(['alembic', 'upgrade', 'head'], check=True); os.execlp('python3', 'python3', 'main.py')"]
