# visualizAIR in one container. From the root of the repository:
#
#   docker build -f docker/Dockerfile -t visualizair .
#
# With Podman add `--format docker`, otherwise it leaves out the health check.

# --- The page -------------------------------------------------------------------------------------------------------
# The result is the same for every processor, so it is never built in emulation.
FROM --platform=$BUILDPLATFORM docker.io/library/node:26-trixie-slim AS page
WORKDIR /src
COPY package.json package-lock.json ./
COPY web/tracks/package.json web/tracks/
COPY web/sdk/package.json web/sdk/
COPY web/app/package.json web/app/
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY tsconfig.json ./
COPY assets assets
COPY web web
# The page names the licences of the map.
COPY packages/visualizair-server/src/visualizair_server/basemap packages/visualizair-server/src/visualizair_server/basemap
RUN npm run build

# --- The Python packages --------------------------------------------------------------------------------------------
FROM docker.io/library/python:3.13-slim-trixie AS python
COPY --from=ghcr.io/astral-sh/uv:0.13.14 /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/visualizair UV_PYTHON=/usr/local/bin/python UV_COMPILE_BYTECODE=1 UV_NO_CACHE=1 UV_LINK_MODE=copy
WORKDIR /src
# First what others wrote, exactly as in the lock file. It changes rarely, so this step is usually there already.
# The three other packages need nothing that the server does not need too; `uv pip check` below makes sure of it.
COPY packages/visualizair-server/pyproject.toml packages/visualizair-server/uv.lock packages/visualizair-server/
# Arrow's clients for cloud storage and network, which nothing here uses, are a sixth of the image: it works without.
RUN uv sync --project packages/visualizair-server --frozen --no-dev --no-install-project --no-install-package visualizair \
    && cd /opt/visualizair/lib/python3.13/site-packages/pyarrow \
    && rm -r tests include _flight.* _s3fs.* _gcsfs.* _azurefs.* \
        libarrow_flight.* libarrow_python_flight.* libarrow_s3.* libarrow_gcs.* libarrow_azure.*
COPY packages packages
COPY --from=page /src/packages/visualizair-server/src/visualizair_server/static packages/visualizair-server/src/visualizair_server/static
RUN for package in visualizair visualizair-server visualizair-testdata visualizair-downloads; do \
        uv build --wheel --out-dir /wheels packages/$package || exit 1; \
    done \
    && uv pip install --python /opt/visualizair --no-deps /wheels/*.whl \
    && uv pip check --python /opt/visualizair
COPY scripts/check_wheels.py /src/
RUN python check_wheels.py /wheels
COPY docker/notices.py /src/
COPY docker/licences /src/licences
RUN /opt/visualizair/bin/python notices.py > /opt/visualizair/THIRD-PARTY-NOTICES.txt

# --- What runs ------------------------------------------------------------------------------------------------------
FROM docker.io/library/python:3.13-slim-trixie
LABEL org.opencontainers.image.title="visualizAIR" \
      org.opencontainers.image.description="Viewer and analysis framework for recorded air traffic" \
      org.opencontainers.image.licenses="Apache-2.0"
COPY --from=python /opt/visualizair /opt/visualizair
COPY LICENSE /opt/visualizair/LICENSE
COPY docker/entrypoint.sh docker/health.py /opt/visualizair/bin/
# tini ends what a cancelled import or a plugin leaves behind; nobody else does that in a container.
RUN apt-get update && apt-get install -y --no-install-recommends tini && rm -rf /var/lib/apt/lists/* /var/log/*.log /var/log/apt
# A new volume takes over the owner of /data. 1000 is also the first user of most Linux computers, so that folders of
# the computer usually fit without further options.
# There is no /labels: only if the user mounts a folder there, labels go into it, and else to /data.
# The configuration folder leads to where users can put their files: plugins into /plugins, a style into /data.
RUN useradd --uid 1000 --home-dir /data --no-create-home --shell /usr/sbin/nologin visualizair \
    && install -d -o visualizair -g visualizair /data /plugins \
    && install -d /import /config/visualizair \
    && ln -s /plugins /config/visualizair/plugins \
    && ln -s /data/style.toml /config/visualizair/style.toml \
    && ln -s /opt/visualizair/LICENSE /opt/visualizair/THIRD-PARTY-NOTICES.txt /
ENV PATH=/opt/visualizair/bin:$PATH \
    HOME=/data \
    XDG_CONFIG_HOME=/config \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    VISUALIZAIR_CONTAINER=1 \
    VISUALIZAIR_LABELS=/labels
USER visualizair
WORKDIR /data
VOLUME /data
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD ["python", "/opt/visualizair/bin/health.py"]
ENTRYPOINT ["tini", "--", "/opt/visualizair/bin/entrypoint.sh"]
CMD ["serve"]
