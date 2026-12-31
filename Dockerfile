# Wisecow — "cow wisdom" web server
# Build: docker build -t ghcr.io/panyamhemanth/wisecow:<tag> .
# Run:   docker run -d --rm -p 4499:4499 --name wisecow ghcr.io/panyamhemanth/wisecow:<tag>
# Smoke: curl http://127.0.0.1:4499/   (expects HTTP 200 + <pre>cowsay ...</pre>)

FROM debian:bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive \
    SRVPORT=4499 \
    RSPFILE=response

# cowsay and fortune live in /usr/games on Debian; add to PATH for the app.
RUN apt-get update && apt-get install -y --no-install-recommends \
        fortune-mod \
        fortunes \
        cowsay \
        netcat-openbsd \
        curl \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

ENV PATH="/usr/games:${PATH}"

# Create non-root user matching the Docker image user (UID/GID 10001).
RUN groupadd -r -g 10001 wisecow \
    && useradd -r -u 10001 -g wisecow -s /sbin/nologin wisecow

COPY wisecow.sh /usr/local/bin/wisecow.sh
RUN chmod +x /usr/local/bin/wisecow.sh

WORKDIR /tmp

USER 10001:10001

EXPOSE 4499

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s \
    CMD curl -fsS http://127.0.0.1:${SRVPORT}/ >/dev/null || exit 1

CMD ["/usr/local/bin/wisecow.sh"]
