# HardForge web service / worker image: KiCad 10 + Freerouting 1.9 + HardForge.
#
#   docker build -t hardforge .                                  # with KiCad 3D models (~3.3 GB more)
#   docker build -t hardforge --build-arg WITH_3D=0 .            # without: STEP has no part bodies
#   docker run -p 8080:8080 -v hf-data:/data -e OPENROUTER_API_KEY=... hardforge
#
# Behind a TLS-intercepting proxy, put its CA certificate(s) as docker/ca/*.crt and pass
# --network host --build-arg HTTPS_PROXY=... (see docker/README.md).
ARG BASE=ubuntu:24.04
FROM ${BASE} AS app

ARG WITH_3D=1
ARG HTTPS_PROXY
ARG HTTP_PROXY
ENV DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 PYTHONUNBUFFERED=1 \
    PIP_CERT=/etc/ssl/certs/ca-certificates.crt REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt

COPY docker/ca/ /usr/local/share/ca-certificates/extra/
# Packages are GPG-signed, so plain-HTTP mirrors are the default. Behind an HTTPS proxy, apt goes
# through it over HTTPS and trusts only the CA given in docker/ca/ (never verification off).
RUN find /usr/local/share/ca-certificates/extra -type f ! -name '*.crt' -delete \
 && if [ -n "$HTTPS_PROXY" ]; then \
      cat /usr/local/share/ca-certificates/extra/*.crt > /tmp/proxy-ca.pem; \
      printf 'Acquire::https::Proxy "%s";\nAcquire::https::CaInfo "/tmp/proxy-ca.pem";\n' "$HTTPS_PROXY" > /etc/apt/apt.conf.d/90proxy; \
      sed -i 's|http://|https://|g' /etc/apt/sources.list.d/ubuntu.sources; \
    fi \
 && apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates software-properties-common gpg-agent \
 && update-ca-certificates \
 && add-apt-repository -y ppa:kicad/kicad-10.0-releases \
 && apt-get update \
 && apt-get install -y --no-install-recommends kicad kicad-symbols kicad-footprints librsvg2-bin \
        openjdk-21-jre xvfb xauth python3 python3-pip python3-venv \
 && if [ "$WITH_3D" = "1" ]; then apt-get install -y --no-install-recommends kicad-packages3d; fi \
 && rm -rf /var/lib/apt/lists/* /etc/apt/apt.conf.d/90proxy /tmp/proxy-ca.pem

RUN useradd -m -u 10001 hf && mkdir -p /data && chown hf /data
USER hf
WORKDIR /home/hf/app
COPY --chown=hf pyproject.toml README.md ./
COPY --chown=hf hardforge ./hardforge
COPY --chown=hf examples ./examples
COPY --chown=hf evals ./evals
# --system-site-packages: KiCad's pcbnew module lives in the system Python
RUN python3 -m venv --system-site-packages /home/hf/venv \
 && /home/hf/venv/bin/pip install --no-cache-dir ".[server,ai]" \
 && mkdir -p /home/hf/.config/kicad/10.0 \
 && cp /usr/share/kicad/template/sym-lib-table /usr/share/kicad/template/fp-lib-table /home/hf/.config/kicad/10.0/ \
 && /home/hf/venv/bin/hardforge route-install

ENV PATH=/home/hf/venv/bin:$PATH HTTPS_PROXY= HTTP_PROXY=
# The TLS proxy (Caddy/nginx) reaches the container from the Docker bridge, not from 127.0.0.1: trust its
# X-Forwarded-Proto, or the session cookie is not marked Secure. The client address is not used for access control.
ENV FORWARDED_ALLOW_IPS=*
EXPOSE 8080
VOLUME /data
HEALTHCHECK CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health')" || exit 1
CMD ["hardforge", "serve", "--root", "/data", "--host", "0.0.0.0", "--port", "8080"]

# CI: the same image plus the test suite (docker build --target test …; see .github/workflows/ci.yml)
FROM app AS test
COPY --chown=hf tests ./tests
COPY --chown=hf tools ./tools
COPY --chown=hf deploy ./deploy
RUN /home/hf/venv/bin/pip install --no-cache-dir "pytest>=8" "httpx>=0.27"
CMD ["python3", "-m", "pytest", "-q", "-m", "not slow"]

# default target: the service image
FROM app AS release
