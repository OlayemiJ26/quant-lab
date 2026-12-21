# KDB-X Community Edition with the Quant Lab q scripts. Runs as the RDB or the HDB.
# The licence is passed at build time as a secret, never stored in a layer:
#   KDB_LICENSE_B64=... docker compose -f infra/compose.yaml --profile kdb build
# Community Edition terms: q may use at most 16 GB of RAM.
FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends curl unzip ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN --mount=type=secret,id=kdb_license \
    test -s /run/secrets/kdb_license || (echo "KDB_LICENSE_B64 is not set" && exit 1); \
    curl -sSLO --fail-with-body \
      https://portal.dl.kx.com/assets/raw/kdb-x/install_kdb/~latest~/install_kdb.sh \
    && TERM=dumb bash install_kdb.sh --b64lic "$(cat /run/secrets/kdb_license)" \
         --non-interactive < /dev/null \
    && rm install_kdb.sh
ENV PATH="/root/.kx/bin:${PATH}"
COPY q /opt/qlab
WORKDIR /opt/qlab
VOLUME /data
CMD ["bash", "-lc", "q rdb.q -p 5010"]
