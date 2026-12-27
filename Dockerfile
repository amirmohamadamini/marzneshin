FROM alpine:3.25@sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e AS dependencies

# Use the same interpreter for wheel installation and the runtime.
RUN apk add --no-cache python3 py3-pip \
    && python3 -m venv --without-pip /opt/venv
COPY requirements.txt /requirements.txt
RUN pip --python /opt/venv install --no-cache-dir --only-binary=:all: -r /requirements.txt

# Only install the runtime dependencies. Keep the apk inventory for scanning.
# Alpine 3.25 arm64 still supplies sqlite-libs 3.54.1-r0. Limit the
# supplemental repository to the fixed, musl-only SQLite package.
RUN echo '@sqlite https://dl-cdn.alpinelinux.org/alpine/edge/main' >> /etc/apk/repositories \
    && apk --root /runtime --initdb --no-cache --keys-dir /etc/apk/keys \
        --repositories-file /etc/apk/repositories add \
        alpine-release alpine-baselayout-data ca-certificates-bundle python3 tzdata sqlite-libs@sqlite=3.55.0-r0 \
    && mkdir -p /runtime/tmp && chmod 1777 /runtime/tmp

# CPython b234a2b rejects control characters in POP3 commands. The file
# differs from Alpine 3.14.11 only by that two-line upstream fix.
ADD --chmod=0644 --checksum=sha256:a6ffff188814b56d95b043c31d9e0dfee51ac6d6e92afe74ab070cb6136b076f https://raw.githubusercontent.com/python/cpython/v3.15.3/Lib/poplib.py /runtime/usr/lib/python3.14/poplib.py
# CPython 3.14 fix for conflicting Content-Length values.
ADD --chmod=0644 --checksum=sha256:3b84db73b3554288c19dde9d73df2fb92803e68af6b4357e99c70ed4097aa44a https://raw.githubusercontent.com/python/cpython/03cc8bb1ea4d62d069124cebba437e2c7145021c/Lib/http/client.py /runtime/usr/lib/python3.14/http/client.py
COPY marzneshin-cli.py /cli.py
RUN sed -i '1c#!/opt/venv/bin/python' /cli.py

FROM scratch AS run-backend
COPY --from=dependencies /runtime/ /
COPY --from=dependencies /opt/venv /opt/venv
ENV PYTHONUNBUFFERED=1 PATH="/opt/venv/bin:/usr/bin:/bin"
WORKDIR /app
COPY . /app
COPY --from=dependencies --chmod=0755 /cli.py /app/marzneshin-cli.py

# The SQLite file holds keys and password hashes, so no other user may read it.
CMD ["python", "-c", "import os, subprocess; os.umask(0o077); subprocess.run(['alembic', 'upgrade', 'head'], check=True); os.execlp('python3', 'python3', 'main.py')"]
