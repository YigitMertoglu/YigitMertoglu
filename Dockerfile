# GÖKVATAN merkezi sunucusu
#
#   docker compose up -d                     (sunucu + PostgreSQL; bkz. docker-compose.yml)
#   docker build -t gokvatan-sunucu .        (yalnızca sunucu imajı)
#
# İmaj, istemcilerle aynı program dosyalarını içerir: böylece sunucunun program özeti istemcilerinkiyle
# aynıdır ve istemci denetimi (GOKVATAN_CLIENT_CHECK) bu sürümü kendiliğinden onaylar.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    GOKVATAN_HOME=/data \
    GOKVATAN_HOST=0.0.0.0 \
    GOKVATAN_PORT=8790

WORKDIR /opt/gokvatan

COPY requirements-server.txt .
# Kurum ağında TLS denetimi yapan bir vekil sunucu varsa, onun kök sertifikası derlemeye gizli olarak verilir
# (imaja yazılmaz):  docker build --secret id=kurum_ca,src=kurum-kok.crt -t gokvatan-sunucu .
RUN --mount=type=secret,id=kurum_ca \
    if [ -s /run/secrets/kurum_ca ]; then \
        cat /etc/ssl/certs/ca-certificates.crt /run/secrets/kurum_ca > /tmp/ca.pem; \
        export PIP_CERT=/tmp/ca.pem; \
    fi; \
    pip install -r requirements-server.txt; \
    status=$?; rm -f /tmp/ca.pem; exit $status

COPY main.py admin_app.py cockpit_bridge.py gokvatan_server.py requirements.txt ./
COPY gokvatan ./gokvatan
COPY cockpit_ai ./cockpit_ai
COPY avionics ./avionics

# Program dosyaları root'a ait ve salt okunur; sunucu ayrı, yetkisiz bir kullanıcıyla çalışır.
RUN useradd --system --uid 10001 --home-dir /data --shell /usr/sbin/nologin gokvatan \
    && mkdir -p /data \
    && chown gokvatan:gokvatan /data \
    && chmod -R a-w /opt/gokvatan

USER gokvatan
VOLUME ["/data"]
EXPOSE 8790

HEALTHCHECK --interval=30s --timeout=8s --start-period=20s --retries=3 \
    CMD ["python", "gokvatan_server.py", "--healthcheck"]

ENTRYPOINT ["python", "gokvatan_server.py"]
