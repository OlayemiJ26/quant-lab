# KDB-X Community Edition. Draft: the install flow is verified in milestone 4.
# Needs a free licence from the KX Developer Center, passed as a build secret:
#   KDB_LICENSE_B64=... docker compose -f infra/compose.yaml --profile kdb build kdb
# Community Edition terms: q may use at most 16 GB of RAM.
FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends curl unzip ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN --mount=type=secret,id=kdb_license \
    test -s /run/secrets/kdb_license || (echo "KDB_LICENSE_B64 is not set" && exit 1); \
    curl -sLO https://portal.dl.kx.com/assets/raw/kdb-x/install_kdb/~latest~/install_kdb.sh \
    && bash install_kdb.sh --b64lic "$(cat /run/secrets/kdb_license)" \
    && rm install_kdb.sh
WORKDIR /data
EXPOSE 5010
CMD ["bash", "-lc", "q -p 5010"]
